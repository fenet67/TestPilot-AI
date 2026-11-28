# TestPilot AI

> An AI agent that explores, tests, and evaluates web applications autonomously.

TestPilot AI is a software-testing platform that combines an LLM agent, browser automation and
evidence-based reporting. You give it a URL and a testing objective; it inspects the site, plans a
test strategy, generates structured test cases, executes them with Playwright, evaluates the
observable evidence, and produces bug reports backed by screenshots, console errors and network
failures.

**Status:** Day 3 of a 21-day build — foundation, the testing-session API and the Playwright browser
engine. Nothing below is claimed to work until it is implemented, tested and recorded in the daily
report.

---

## Stack

| Layer | Technology | Introduced |
| --- | --- | --- |
| Frontend | React 19, TypeScript, Vite, Tailwind + shadcn/ui (Day 5), Recharts (Day 17) | Day 1 |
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
│   │   │   └── engine.py        # Chromium lifecycle + navigation + evidence
│   │   ├── core/
│   │   │   ├── config.py        # validated settings from env
│   │   │   ├── exceptions.py    # expected domain errors
│   │   │   └── url_policy.py    # target-URL checks (SSRF, incl. per-request guard)
│   │   ├── schemas/
│   │   │   ├── health.py        # API contract for health
│   │   │   ├── observation.py   # what the browser reported for one page
│   │   │   └── session.py       # API contract for sessions
│   │   └── services/
│   │       └── sessions.py      # session logic + in-memory store (DB on Day 6)
│   ├── tests/
│   │   ├── conftest.py
│   │   ├── test_browser_engine.py
│   │   ├── test_health.py
│   │   ├── test_navigation_policy.py
│   │   └── test_sessions.py
│   ├── requirements.txt         # runtime deps
│   ├── requirements-dev.txt     # test/lint deps
│   ├── pyproject.toml           # pytest + ruff config
│   └── .env.example
├── frontend/                    # React + TypeScript (Vite)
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
refused target, `404` for a missing session, `502`/`504` for a target the browser could not load.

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

Every list is capped, so the payload is safe to feed to an LLM or store in a database row. The engine
is observation-only: it does not click, type or assert yet (Day 4).

Design choices worth knowing:

- Chromium launches on the first observation, not at startup, and is closed by the app lifespan hook.
- Each observation gets a fresh browser context — no cookies or storage carry over between targets.
- Every request the page makes is re-checked by the URL policy, which is how redirects into a private
  network are refused. Service workers are blocked because their requests bypass that check.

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
hostnames before navigating and re-checks every request (so redirects are covered), plus browser
isolation (fresh context, blocked service workers, no downloads). Still to come, per
`docs/architecture.md`: per-session timeouts and action caps, tool-argument validation, and no
arbitrary shell or Python execution by the model.

---

## Roadmap

| Week | Focus |
| --- | --- |
| 1 | Foundation: FastAPI + React, browser automation, PostgreSQL persistence |
| 2 | AI: LLM integration, Structured Outputs, planner, function calling, agent loop, execution |
| 3 | Intelligence: failure analysis, bug reports, dashboard, RAG, evaluation, Docker, deploy |

Daily progress reports are recorded in the chat as the project proceeds.
