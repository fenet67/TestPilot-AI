# TestPilot AI

> An AI agent that explores, tests, and evaluates web applications autonomously.

TestPilot AI is a software-testing platform that combines an LLM agent, browser automation and
evidence-based reporting. You give it a URL and a testing objective; it inspects the site, plans a
test strategy, generates structured test cases, executes them with Playwright, evaluates the
observable evidence, and produces bug reports backed by screenshots, console errors and network
failures.

**Status:** Day 5 of a 21-day build — foundation, the testing-session API, the Playwright browser
engine with its validated actions, and the dashboard that reads them. Nothing below is claimed to work
until it is implemented, tested and recorded in the daily report.

---

## Stack

| Layer | Technology | Introduced |
| --- | --- | --- |
| Frontend | React 19, TypeScript, Vite, Tailwind CSS v4 + shadcn-style UI (Day 5), Recharts (Day 17) | Day 1 |
| Backend | Python 3.13, FastAPI, Pydantic v2, pydantic-settings | Day 1 |
| Browser automation | Playwright (Chromium) | Day 3 |
| Database | PostgreSQL + SQLAlchemy + Alembic | Day 6 |
| AI | OpenAI Responses API, function calling, Structured Outputs | Day 8–12 |
| Jobs | Redis + Celery | Day 20 (if needed) |
| Deployment | Docker Compose | Day 20 |

Dependencies are added on the day they are needed, not up front.

---

## Repository layout

```
TestPilot-AI/
├── backend/
│   ├── app/
│   │   ├── main.py              # app factory: middleware, routers, lifespan
│   │   ├── api/
│   │   │   ├── router.py        # aggregates versioned routers
│   │   │   ├── errors.py        # domain error → HTTP response mapping
│   │   │   └── routes/
│   │   │       ├── health.py    # GET /api/v1/health
│   │   │       └── sessions.py  # POST/GET /api/v1/sessions
│   │   ├── browser/
│   │   │   ├── dom.py           # in-page script: compact DOM summary
│   │   │   ├── engine.py        # Chromium lifecycle, observation, actions
│   │   │   └── locators.py      # validated target → Playwright locator
│   │   ├── core/
│   │   │   ├── config.py        # validated settings from env
│   │   │   ├── exceptions.py    # expected domain errors
│   │   │   ├── keyboard.py      # allowed key names for the press action
│   │   │   ├── targets.py       # target grammar for browser actions
│   │   │   └── url_policy.py    # target-URL checks (SSRF, incl. per-request guard)
│   │   ├── schemas/
│   │   │   ├── actions.py       # the three validated browser actions
│   │   │   ├── health.py        # API contract for health
│   │   │   ├── observation.py   # what the browser reported for one page
│   │   │   └── session.py       # API contract for sessions
│   │   └── services/
│   │       └── sessions.py      # session logic + in-memory store (DB on Day 6)
│   ├── tests/
│   │   ├── conftest.py
│   │   ├── test_action_specs.py
│   │   ├── test_browser_actions.py
│   │   ├── test_browser_engine.py
│   │   ├── test_health.py
│   │   ├── test_navigation_policy.py
│   │   └── test_sessions.py
│   ├── requirements.txt         # runtime deps
│   ├── requirements-dev.txt     # test/lint deps
│   ├── pyproject.toml           # pytest + ruff config
│   └── .env.example
├── frontend/
│   ├── src/
│   │   ├── App.tsx              # dashboard: stats, session table, system card
│   │   ├── components/
│   │   │   ├── ui/              # shadcn-style primitives (button, card, dialog, table…)
│   │   │   ├── sessions-panel.tsx       # table + loading/empty/error states
│   │   │   ├── new-session-dialog.tsx   # create form, wired to POST /sessions
│   │   │   ├── session-detail-dialog.tsx
│   │   │   ├── sidebar.tsx  topbar.tsx  stat-card.tsx
│   │   │   └── status-badge.tsx  system-card.tsx  health-pill.tsx
│   │   ├── hooks/               # use-health (polling), use-sessions (list + refresh)
│   │   ├── lib/                 # api.ts (typed client), format.ts, utils.ts
│   │   └── index.css            # design tokens + Tailwind theme
│   └── vite.config.ts           # React + Tailwind plugins, @/ alias
├── docs/
│   └── architecture.md
├── logs/  artifacts/            # git-ignored runtime output
└── README.md
```

As the project grows, `backend/app/` gains `agent/` (the execution loop), `browser/` (Playwright
tools), `db/` (models, migrations) and `workers/` (background jobs).

### API surface

| Method | Path | Purpose |
| --- | --- | --- |
| GET | `/api/v1/health` | Liveness: status, version, environment |
| POST | `/api/v1/sessions` | Create a testing session (validates the target URL) |
| GET | `/api/v1/sessions` | List sessions, newest first |
| GET | `/api/v1/sessions/{id}` | Read one session |

Sessions are stored in memory until Day 6 adds PostgreSQL, so they are lost on restart. Error
bodies use FastAPI's standard `{"detail": ...}` shape: `422` for a malformed body, `400` for a
refused target or an action that could not be performed, `404` for a missing session, `502`/`504` for
a target the browser could not load or an element that never became actionable.

---

## Browser engine (Day 3)

`app/browser/engine.py` owns a headless Chromium and turns one URL into a `PageObservation`:

| Field | Meaning |
| --- | --- |
| `requested_url` / `final_url` | Where we asked to go, and where the browser ended up after redirects |
| `status` | HTTP status of the main document |
| `duration_ms` | Wall-clock load time |
| `dom` | Title, headings, buttons, links, form fields and a truncated text excerpt |
| `console_errors` | `console.error` output and uncaught page exceptions |
| `failed_requests` | Network-level failures plus 4xx/5xx responses, with status and error text |

Every list is capped, so the payload is safe to feed to an LLM or store in a database row. `observe`
changes nothing; actions (Day 4, below) are the only thing that does.

Design choices worth knowing:

- Chromium launches on the first observation, not at startup, and is closed by the app lifespan hook.
- Each observation gets a fresh browser context — no cookies or storage carry over between targets.
- Every request the page makes is re-checked by the URL policy, which is how redirects into a private
  network are refused. Service workers are blocked because their requests bypass that check.

---

## Browser actions (Day 4)

`BrowserEngine.perform(url, action)` opens the page, performs **one** validated action and returns the
page as it is afterwards (`ActionResult.observation`), so comparing it with a prior `observe` shows
exactly what the action changed.

| Action | Fields | What it does |
| --- | --- | --- |
| `ClickAction` | `target`, `timeout_ms` | One click on one element |
| `FillAction` | `target`, `value`, `timeout_ms` | Replaces one field's value |
| `PressAction` | `key`, optional `target`, `timeout_ms` | One key or chord, on an element or the page |

`target` is not a free-form selector. It is a small grammar, validated before a browser is launched:

| Kind | Example | Matches |
| --- | --- | --- |
| `text` | `text=Add to cart` | Element by visible text |
| `css` | `css=#submit` | A raw CSS selector |
| `label` | `label=Email address` | Form control by its label |
| `placeholder` | `placeholder=Search products` | Input by placeholder |

`key` is checked against a fixed vocabulary (named keys plus `Control`/`Shift`/`Alt`/`Meta`) rather
than passed through. Each action's `timeout_ms` defaults to 5 s and is bounded to 250 ms–15 s, so a
missing element fails one action in seconds instead of stalling a run. Duplicate matches resolve to the
first one, deterministically; the post-action observation is what shows whether the intended element
was the one that changed.

`ActionResult` records the action, its target and — for a fill — the number of characters typed, never
the text, because filling a password field is normal and evidence is stored and sent to a model.

---

## Dashboard (Day 5)

The React dashboard replaces the Day 1 placeholder and shows only what the API actually reports:

| Area | Source |
| --- | --- |
| Session table | `GET /api/v1/sessions`, newest first, with status, limits and relative creation time |
| Stat cards | Derived in the browser from that same list — total, active, completed, needs attention |
| New session dialog | `POST /api/v1/sessions`, with the server's `400`/`422` message shown verbatim |
| Backend card | `GET /api/v1/health`, polled every 30 s, plus the API base URL in use |

There are no charts yet: Recharts arrives on Day 17, when runs produce a series worth plotting. Until
then a chart would have to invent its data, which is exactly what this project is trying not to do.

Layering follows the backend's: `App.tsx` composes the layout, `hooks/` own fetching and polling,
`lib/api.ts` is the only module that knows the HTTP contract, and `components/ui/` holds the
shadcn-style primitives. Components receive data as props and never call `fetch` themselves.

States are explicit rather than optimistic. The table renders a skeleton on first load, a retry panel
when the API is unreachable, an empty state that opens the create form, and a warning strip when a
refresh fails but the previous rows are still on screen. The create form validates shape and limits
locally for fast feedback; the server still decides whether a target is allowed.

---

## Getting started

Requirements: Python 3.13+, Node 20+, Git.

### Backend

```bash
cd backend
python -m venv .venv
cp .env.example .env            # PowerShell: Copy-Item .env.example .env
.venv/Scripts/python -m pip install -r requirements-dev.txt   # macOS/Linux: .venv/bin/python
.venv/Scripts/python -m playwright install chromium            # one-time, ~200 MB download
.venv/Scripts/python -m uvicorn app.main:app --reload --host 127.0.0.1 --port 8000
```

- API: http://127.0.0.1:8000/api/v1/health
- Swagger UI: http://127.0.0.1:8000/docs

### Frontend

```bash
cd frontend
cp .env.example .env.local      # PowerShell: Copy-Item .env.example .env.local
npm install
npm run dev                     # http://127.0.0.1:5173
```

If port 5173 is already taken, run `npm run dev -- --port 5174` and add that origin to `CORS_ORIGINS`
in `backend/.env`. The dashboard is dark by default and follows `prefers-color-scheme` for the light
variant.

### Tests and lint

```bash
cd backend
.venv/Scripts/python -m pytest
.venv/Scripts/python -m ruff check .
```

---

## Configuration and secrets

- Settings live in `backend/.env` (git-ignored); the shape is documented in `backend/.env.example`.
- The browser only receives `VITE_*` variables. **Never put a secret in a `VITE_*` variable** — those
  are compiled into the public bundle.
- LLM and database credentials are read server-side only, and are never returned by an API response
  or written to a log.

---

## Security posture

TestPilot AI will only test sites the operator owns or is authorised to test. Controls implemented so
far: SSRF protection that checks the URL's shape, blocks private/loopback/link-local literals, resolves
hostnames before navigating and re-checks every request (so redirects are covered); a closed action set
(click, fill, press — nothing else) whose targets and key names are validated against fixed grammars
before Playwright sees them, each with its own bounded timeout; and browser isolation (fresh context,
blocked service workers, no downloads). Still to come, per `docs/architecture.md`: per-session timeouts
and action caps, and no arbitrary shell or Python execution by the model.

---

## Roadmap

| Week | Focus |
| --- | --- |
| 1 | Foundation: FastAPI + React, browser automation, PostgreSQL persistence |
| 2 | AI: LLM integration, Structured Outputs, planner, function calling, agent loop, execution |
| 3 | Intelligence: failure analysis, bug reports, dashboard, RAG, evaluation, Docker, deploy |

Daily progress reports are recorded in the chat as the project proceeds.
