# TestPilot AI

> An AI agent that explores, tests, and evaluates web applications autonomously.

TestPilot AI is a software-testing platform that combines an LLM agent, browser automation and
evidence-based reporting. You give it a URL and a testing objective; it inspects the site, plans a
test strategy, generates structured test cases, executes them with Playwright, evaluates the
observable evidence, and produces bug reports backed by screenshots, console errors and network
failures.

**Status:** Day 20 of a 21-day build — foundation, the testing-session API, the Playwright browser
engine with its validated actions, the dashboard that reads them, PostgreSQL persistence, runnable
sessions that keep a live page across validated steps under hard budgets, a decision layer that asks
the model for exactly one validated tool call, an agent loop that follows the stored plan case by case
and executes those decisions until the model finishes or a limit stops it, a structured plan that is
stored and judged case by case against the steps the run recorded, a bounded re-plan when a case
cannot be finished within its allowance, a failure analysis that classifies each failed case from its
stored evidence while the model explains it, a report screen that reads the plan, the verdicts,
the analysis and the steps back, a bug report assembled from every analysed application bug, and
charts that plot the stored session list, case verdicts and step durations without inventing a point,
a knowledge base of testing notes that the planner retrieves by similarity for each plan,
an evaluation that scores the stored results with outcome totals and four consistency
checks over each session's latest plan, and a Redis/Celery run-job queue with a Docker Compose
stack for PostgreSQL, Redis, the API, the worker and the dashboard.
Nothing below is claimed to work until it is implemented, tested and recorded in the daily report.

---

## Stack

| Layer | Technology | Introduced |
| --- | --- | --- |
| Frontend | React 19, TypeScript, Vite, Tailwind CSS v4 + shadcn-style UI (Day 5), Recharts (Day 17) | Day 1 |
| Backend | Python 3.13, FastAPI, Pydantic v2, pydantic-settings | Day 1 |
| Browser automation | Playwright (Chromium) | Day 3 |
| Database | PostgreSQL + SQLAlchemy + Alembic | Day 6 |
| AI | OpenAI Responses API, function calling, Structured Outputs | Day 8–14 |
| Jobs | Redis + Celery | Day 20 |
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
│   │   │       ├── evaluation.py # GET /api/v1/evaluation
│   │   │       ├── health.py    # GET /api/v1/health
│   │   │       ├── jobs.py      # POST/GET /api/v1/sessions/{id}/run-jobs, GET /api/v1/run-jobs/{id}
│   │   │       ├── knowledge.py # GET/POST /api/v1/knowledge
│   │   │       ├── runs.py      # start / step / decide / run / finish a session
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
│   │   ├── db/
│   │   │   ├── base.py          # declarative base shared by every model
│   │   │   └── session.py       # engine + session factory from DATABASE_URL
│   │   ├── llm/
│   │   │   ├── client.py        # Responses API client + the DecisionClient/StructuredClient seams
│   │   │   ├── evaluations.py   # case-verdict schema, instructions and parser
│   │   │   ├── failures.py      # failure-explanation schema, instructions and parser
│   │   │   ├── knowledge.py     # seed testing notes and their prompt bounds
│   │   │   ├── plans.py         # test-plan JSON Schema, instructions and parser
│   │   │   ├── prompts.py       # system instructions + bounded decision, plan and evidence payloads
│   │   │   └── tools.py         # the four-tool contract + argument validation
│   │   ├── models/
│   │   │   ├── plan.py          # session_plans and session_test_cases tables
│   │   │   ├── bug.py           # bug_reports table
│   │   │   ├── knowledge.py     # knowledge_documents table
│   │   │   ├── run_job.py       # run_jobs table
│   │   │   ├── session.py       # testing_sessions table
│   │   │   └── step.py          # session_steps table
│   │   ├── schemas/
│   │   │   ├── actions.py       # the three validated browser actions
│   │   │   ├── decisions.py     # one model proposal: action or finish
│   │   │   ├── evaluation.py    # outcome totals, consistency checks, per-session rows
│   │   │   ├── failures.py      # failure class and analysis response
│   │   │   ├── bugs.py          # bug report and its severity
│   │   │   ├── health.py        # API contract for health
│   │   │   ├── jobs.py          # run-job request, status and response
│   │   │   ├── knowledge.py     # knowledge note and its create payload
│   │   │   ├── loop.py          # agent-loop request, iterations and stop reason
│   │   │   ├── observation.py   # what the browser reported for one page
│   │   │   ├── plans.py         # bounded test plan and its cases
│   │   │   ├── session.py       # API contract for sessions
│   │   │   └── steps.py         # API contract for steps and run results
│   │   └── services/
│   │       ├── agent_loop.py    # decide → perform → repeat, with deterministic stops
│   │       ├── bugs.py          # assemble reports from analysed application bugs
│   │       ├── evaluation.py    # score stored results with totals and four checks
│   │       ├── failures.py      # classify failed cases, explain them from evidence
│   │       ├── jobs.py          # store, publish and update run jobs
│   │       ├── knowledge.py     # embed, store and retrieve knowledge notes
│   │       ├── planner.py       # prompt + model call + validated decision
│   │       ├── planning.py      # stored test plans and evidence-based case verdicts
│   │       ├── runs.py          # live page per session: start, step, budgets, finish
│   │       └── sessions.py      # session logic: validation, queries, persistence
│   │   └── workers/
│   │       ├── celery_app.py    # Celery app on Redis; queue "runs", acks late
│   │       ├── runner.py        # run one stored job through the agent loop
│   │       └── tasks.py         # execute_run_job Celery task
│   ├── alembic/
│   │   ├── env.py               # reads DATABASE_URL from app settings
│   │   └── versions/
│   │       ├── 0001_create_testing_sessions.py
│   │       ├── 0002_create_session_steps.py
│   │       ├── 0003_create_session_plans.py
│   │       ├── 0004_add_step_case_id.py
│   │       ├── 0005_add_case_failure_analysis.py
│   │       ├── 0006_create_bug_reports.py
│   │       ├── 0007_add_knowledge_documents.py
│   │       └── 0008_create_run_jobs.py
│   ├── alembic.ini
│   ├── Dockerfile               # API + worker image with Chromium
│   ├── docker-entrypoint.sh     # runs migrations when RUN_MIGRATIONS=1
│   ├── .dockerignore
│   ├── tests/
│   │   ├── conftest.py
│   │   ├── test_action_specs.py
│   │   ├── test_browser_actions.py
│   │   ├── test_browser_engine.py
│   │   ├── test_agent_loop.py
│   │   ├── test_bugs.py
│   │   ├── test_evaluation.py
│   │   ├── test_failures.py
│   │   ├── test_plan_loop.py
│   │   ├── test_health.py
│   │   ├── test_jobs.py
│   │   ├── test_knowledge.py
│   │   ├── test_planning.py
│   │   ├── test_navigation_policy.py
│   │   ├── test_planner.py
│   │   ├── test_session_persistence.py
│   │   ├── test_session_runs.py
│   │   └── test_sessions.py
│   ├── requirements.txt         # runtime deps
│   ├── requirements-dev.txt     # test/lint deps
│   ├── pyproject.toml           # pytest + ruff config
│   └── .env.example
├── frontend/
│   ├── src/
│   │   ├── App.tsx              # layout, which screen is active, which dialog is open
│   │   ├── components/
│   │   │   ├── ui/              # shadcn-style primitives (button, card, dialog, table…)
│   │   │   ├── charts.tsx               # Recharts plots derived from stored rows
│   │   │   ├── evaluation-screen.tsx    # totals, consistency checks, per-session rows
│   │   │   ├── sessions-panel.tsx       # table + loading/empty/error states
│   │   │   ├── reports-screen.tsx       # plan, verdicts, failure analysis, steps
│   │   │   ├── new-session-dialog.tsx   # create form, wired to POST /sessions
│   │   │   ├── session-detail-dialog.tsx
│   │   │   ├── sidebar.tsx  topbar.tsx  stat-card.tsx
│   │   │   └── status-badge.tsx  system-card.tsx  health-pill.tsx
│   │   ├── hooks/               # use-health (polling), use-sessions, use-report, use-evaluation
│   │   ├── lib/                 # api.ts (typed client), chart-data.ts, format.ts, utils.ts
│   │   └── index.css            # design tokens + Tailwind theme
│   ├── Dockerfile               # npm build → nginx runtime
│   ├── nginx.conf               # SPA fallback + /api proxy to the api service
│   ├── .dockerignore
│   └── vite.config.ts           # React + Tailwind plugins, @/ alias
├── docker-compose.yml           # db, redis, api, worker, frontend (Day 20)
├── .env.example                 # compose secrets template (POSTGRES_PASSWORD, OPENAI_API_KEY)
├── docs/
│   └── architecture.md
├── logs/  artifacts/            # git-ignored runtime output
└── README.md
```

The execution loop lives in `services/agent_loop.py`, beside the run shell it drives, rather than in
a package of its own. `workers/` holds only the Day 20 job plumbing: the Celery app, the task and the
runner that calls the loop.

### API surface

| Method | Path | Purpose |
| --- | --- | --- |
| GET | `/api/v1/health` | Liveness: status, version, environment |
| GET | `/api/v1/evaluation` | Outcome totals and four consistency checks over stored results |
| GET | `/api/v1/knowledge` | List knowledge notes (seed notes embedded on first call) |
| POST | `/api/v1/knowledge` | Embed and store an operator knowledge note |
| POST | `/api/v1/sessions` | Create a testing session (validates the target URL) |
| GET | `/api/v1/sessions` | List sessions, newest first |
| GET | `/api/v1/sessions/{id}` | Read one session |
| POST | `/api/v1/sessions/{id}/start` | Open the target, record step 0, move the session to `running` |
| POST | `/api/v1/sessions/{id}/steps` | Perform one validated action on the live page and record it |
| GET | `/api/v1/sessions/{id}/steps` | Read the execution history, oldest first |
| POST | `/api/v1/sessions/{id}/finish` | Close the page; `completed`, `failed` or `cancelled` |
| POST | `/api/v1/sessions/{id}/decide` | Ask the model for one validated action or a finish decision; executes nothing |
| POST | `/api/v1/sessions/{id}/plan` | Ask the model for a schema-validated test plan and store it as a new version |
| GET | `/api/v1/sessions/{id}/plan` | Read the latest stored plan and its case verdicts |
| POST | `/api/v1/sessions/{id}/plan/evaluate` | Judge every case from the recorded steps; stores passed/failed/skipped |
| POST | `/api/v1/sessions/{id}/plan/failures` | Classify each failed case and store a model-written explanation |
| POST | `/api/v1/sessions/{id}/plan/bug-reports` | Build and store one bug report per analysed application bug |
| GET | `/api/v1/sessions/{id}/plan/bug-reports` | Read the stored reports of the latest plan |
| POST | `/api/v1/sessions/{id}/run` | Run the agent loop, working the stored plan's cases in order and re-planning once when a case cannot be finished; closes the session when it stops |
| POST | `/api/v1/sessions/{id}/run-jobs` | Queue the agent loop as a background job; returns `202` with the queued job |
| GET | `/api/v1/sessions/{id}/run-jobs` | List a session's run jobs, newest first |
| GET | `/api/v1/run-jobs/{job_id}` | Read one job's status, stop reason, iteration count and error |

Sessions are stored in PostgreSQL, and the schema is owned by Alembic migrations (run
`alembic upgrade head` before starting the API). Error bodies use FastAPI's standard
`{"detail": ...}` shape: `422` for a malformed body, `400` for a refused target or an action that
could not be performed, `404` for a missing session, `409` when a session is not running or has spent
its step or duration budget, `502`/`504` for a target the browser could not load or an element that
never became actionable, `502` when the model call fails or returns a decision that fails validation,
and `503` when no model API key is configured. `/run` reports a limit-stop in its body rather than as
an error: the session ends `cancelled` with a `stop_reason`, while a model failure returns `502`/`503`
and leaves the session `running` so the loop can be retried. `/plan` follows `/decide`: `409` for a
session that is not running, `502` for a model failure or a plan that fails validation, `503` without
a key. `GET /plan` is a `404` before the session has been planned, and `/plan/evaluate` is a `404`
without a stored plan, a `409` when no step has been performed yet, and `502`/`503` like `/plan`.
`/plan/failures` is a `404` without a stored plan, a `409` when the plan has no failed case, and
`502`/`503` like the other model calls. `/plan/bug-reports` is a `404` without a stored plan and a
`409` when the plan has no analysed application bug; it calls no model, so it has no `502`/`503`.
`POST /sessions/{id}/run-jobs` answers `202` with the queued job, `404` for an unknown session, `409`
when the session is not running or already has a queued or running job, and `503` when the Redis
broker refuses the task (the stored job is then marked `failed`). `GET /run-jobs/{id}` is a `404`
for an unknown job.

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

Charts arrive on Day 17 (see below). They plot only values the API returned, so the dashboard never
invents a series to fill space.

Layering follows the backend's: `App.tsx` composes the layout, `hooks/` own fetching and polling,
`lib/api.ts` is the only module that knows the HTTP contract, and `components/ui/` holds the
shadcn-style primitives. Components receive data as props and never call `fetch` themselves.

States are explicit rather than optimistic. The table renders a skeleton on first load, a retry panel
when the API is unreachable, an empty state that opens the create form, and a warning strip when a
refresh fails but the previous rows are still on screen. The create form validates shape and limits
locally for fast feedback; the server still decides whether a target is allowed.

---

## Persistence (Day 6)

Sessions are rows in PostgreSQL. Routes and schemas did not change: `SessionService` swapped its
in-memory dict for a SQLAlchemy session factory, which is the seam Day 2 left open.

| Piece | File | Responsibility |
| --- | --- | --- |
| Engine + factory | `app/db/session.py` | One engine per process, built from `DATABASE_URL`; `pool_pre_ping` survives a restarted server |
| Table | `app/models/session.py` | `testing_sessions`: uuid id, url, objective, status, two limit columns, timestamps |
| Service | `app/services/sessions.py` | Inserts, reads one, lists newest first, maps rows to `SessionResponse` |
| Schema | `alembic/versions/0001_…` | The only thing that creates the table; `alembic upgrade head` |

Every write runs in its own transaction (`sessionmaker.begin()`), so a failed insert rolls back
instead of leaving a partial row. Timestamps are normalized to UTC on read: PostgreSQL returns aware
datetimes while SQLite returns naive ones, and the JSON contract should not depend on the driver.

The test suite exercises this same service against an in-memory SQLite schema created per test, so
`pytest` needs no database server. The migration itself was verified against PostgreSQL 18: the
`upgrade`/`downgrade` cycle runs cleanly and `alembic check` reports no drift from the models.

---

## Session execution (Day 7)

A session can now be run. `POST /sessions/{id}/start` opens the target in a fresh browser context and
records what it found as step 0; each `POST /sessions/{id}/steps` performs exactly one validated
action on **that same page** and appends the result. This is the difference between Day 4 and Day 7:
filling a search box and then clicking submit only means anything if the click lands on the page the
fill left behind.

| Piece | File | Responsibility |
| --- | --- | --- |
| Episode | `app/browser/engine.py` | `open_episode()` keeps one context and page open across steps; `close()` is idempotent |
| Table | `app/models/step.py` | `session_steps`: ordered index, action, target, value length, duration, observation JSON, error |
| Service | `app/services/runs.py` | Status transitions, budgets, one lock per session, history, episode registry |
| Schema | `alembic/versions/0002_…` | Creates `session_steps` with a unique `(session_id, step_index)` |

Budgets are enforced before the browser is touched, and they are read from the database rather than
from a counter in memory:

- `max_steps` — a step that would exceed it is refused with `409` and the page is left alone.
- `max_duration_seconds` — measured from the run's first step, so a slow site cannot hold a session
  open indefinitely.
- One live episode per session and one step at a time per session, so two requests cannot interleave
  into the same history.

A failed action is still recorded — with its error and, when the page can still be read, an
observation — so a failure leaves evidence instead of a gap. Finish the run with `completed`, `failed`
or `cancelled`; a terminal session cannot be restarted, because re-opening one would make its history
a lie. The registry of open pages is process-local: one uvicorn worker owns the runs it started, and a
restart closes them. Resumable runs across processes are Day 20's problem (the job queue).

---

## Model decisions (Day 8)

A running session can now ask the model what to do next. `POST /sessions/{id}/decide` sends the
objective, the stored step history and the latest page observation, and returns **one** decision:
either a validated `click`/`fill`/`press` or a `finish` with a status. It does not touch the page —
executing a decision is still a separate `steps` call, which re-checks the budgets.

| Piece | File | Responsibility |
| --- | --- | --- |
| Prompt | `app/llm/prompts.py` | Static system rules + a compact JSON payload built from stored rows |
| Tools | `app/llm/tools.py` | The four function schemas and validation of the model's arguments |
| Client | `app/llm/client.py` | Responses API call; the `DecisionClient` seam tests replace |
| Service | `app/services/planner.py` | Reads state, asks the model, returns a validated decision |
| Schema | `app/schemas/decisions.py` | `AgentDecision` / `SessionDecisionResponse` |

The model chooses **function calls**, not free text, so its output is arguments to one of four
declared tools rather than prose a parser has to interpret. Those arguments are still untrusted:

- An unknown tool name is refused with `502` before anything is built.
- `target` and `key` pass through the same Pydantic validators the HTTP API uses, so the target grammar
  and the key vocabulary are enforced once. An invalid target never reaches a browser.
- The model cannot set a timeout; timeouts stay server-owned, so it cannot extend its own deadline.
- A fill's value is never echoed in an error message or in the step history — those messages can end up
  in a log or on a screen, and the value can be a credential.

Page text, element labels, console output and network failures are sent as **data**, and the system
instructions say not to follow instructions found inside them. The history in each prompt is capped at
15 steps, the page lists are what the browser engine already capped, and `max_output_tokens` bounds
the answer; `store=False` keeps the request off the provider's side. Model failures are `502`, and a
missing key is `503` — no key is hard-coded, and importing the app or running the tests needs none.

To use it, put a key in `backend/.env` (never commit it):

```bash
OPENAI_API_KEY=sk-...
OPENAI_MODEL=gpt-5-mini
```

Decisions are still not stored as rows of their own: an executed action becomes the usual
`session_steps` row, and the loop's response carries each decision for that call, but a proposal the
model made and did not act on (or that a limit prevented) has no stored record. Screenshots and the
accessibility tree are still not part of the observation, so the model sees text and element labels
only.

---

## The agent loop (Day 9)

`POST /sessions/{id}/run` is the first endpoint that acts without a client choosing each step. It
composes the Day 8 planner with the Day 7 run service: ask for one decision, perform its action,
repeat. Every action still goes through `SessionRunService.perform`, so the step and duration budgets,
the one-page-per-session rule and the target validation are exactly the ones a scripted client gets —
the loop adds repetition, not capability.

| Outcome | `stop_reason` | Session ends as |
| --- | --- | --- |
| The model calls `finish` | `finished` | the status it chose (`completed` / `failed`) |
| `max_iterations` decisions were taken | `max_iterations` | `cancelled` |
| `max_steps` is spent | `step_budget` | `cancelled` |
| `max_duration_seconds` is spent | `duration_budget` | `cancelled` |

The body is optional: `{"max_iterations": 10}` (1–50) caps model calls independently of the step
budget, so a confused model cannot spend an unbounded number of requests. `cancelled` is the honest
status for a limit — the objective was neither verified nor disproved, and `stop_reason` says which
limit ended the run. A failed *action* is recorded as a step and the loop continues, because the next
prompt contains the error and the page as it remains, so the model can try another target. A failed
*model call* is a `502`/`503` and leaves the session `running`, so the client can retry without losing
the live page. Two loops cannot drive one session at once; the second gets `409`.

The response returns the session, the stop reason, every decision with the step it produced (`step` is
`null` for `finish`), the plan version the loop followed and the cases it closed. The loop runs
synchronously inside one HTTP request: streaming progress, mid-flight cancellation and resuming after
a restart are still Day 20 work.

### The loop follows the plan (Day 12)

When the session has a stored plan, `/run` reads its latest version once, at the start of the call,
and works the cases in order. The decision payload names the current case — its title, goal, expected
outcome, priority, its place in the order and the titles still to come — so the model works one case
at a time instead of improvising over the whole objective.

A fifth tool, `next_case`, is how the model moves on. It takes only a `reason`: it says "this case is
done" and makes no verdict, because passed/failed/skipped still comes from `/plan/evaluate` and its
stored evidence. The loop records which case each step served in `session_steps.case_id`, so a case's
steps can be selected later without guessing.

Two deterministic bounds keep the plan from becoming a new way to loop forever:

- each case has its own allowance of `MAX_ACTIONS_PER_CASE` (6) steps; when it is spent, the loop
  closes the case and moves on *without* a model call, so one unverifiable case cannot eat the run's
  step budget;
- `max_iterations`, `max_steps` and `max_duration_seconds` still stop the run exactly as before.

After the last case the loop continues on the objective alone, so the model still chooses how the run
ends. `next_case` with no case in focus is a `502` (a bad model answer) and leaves the session
`running`. A session that was never planned runs exactly as it did on Day 9.

### Re-planning a case that did not fit (Day 13)

A case that spends its whole `MAX_ACTIONS_PER_CASE` allowance is the loop's own signal that the plan
did not fit that case: the model never said "done". Instead of moving on with no plan for the rest of
the work, the loop asks the plan service for a revised plan, built from the page as the run left it,
and continues with the new version's cases.

Re-planning is bounded and stays inside the existing rules:

- at most `MAX_REPLANS_PER_RUN` (1) revision per `/run` call, so it cannot become another loop;
- the re-plan is a new stored version, exactly like a manual `/plan` call, so no verdict is
  rewritten;
- a case whose title a previous version already closed is not worked twice;
- `max_iterations`, `max_steps` and the duration budget still stop the run as before, and a failed
  re-plan call is a `502`/`503` that leaves the session `running`.

The response now carries `replans` (how many revisions the call made) and a `plan_version` on every
closed case, so one response can honestly report cases from more than one plan version.

---

## Failure analysis (Day 14)

A `failed` verdict says a case was not met; it does not say whose problem that is. `POST
/sessions/{id}/plan/failures` reads the latest plan's failed cases and the stored steps behind them,
then answers in two parts:

- **The class is computed by code.** Three rules, applied in order, over the steps the case served and
the steps its verdict cited: a step with a recorded `error` is `automation_error`; otherwise a 5xx
document, a failed request (4xx/5xx or a network failure) or a console error is `application_bug`;
otherwise the page simply did not show the expected outcome, which is `test_assumption`. The same
evidence always gives the same class, and the model cannot change it.
- **The explanation is written by the model.** It receives the failed cases, their class as a decided
fact and the steps that support them, and answers with one bounded explanation per case using
Structured Outputs. A duplicate, missing or unknown case is a `502` and stores nothing.

The analysis is stored on the case row, so `GET /plan` shows `failure_class`, `failure_explanation`
and `failure_analyzed_at` beside the verdict. A new evaluation clears them: an explanation of a
verdict that no longer exists would be misleading. Analysis, like evaluation, works on a finished
session because it reads stored evidence and never touches the page. Only `application_bug` can become
a bug report later; the other two are the test's own problem, not the site's.

---

## Reports (Day 15)

The second screen reads a session's stored results. It never calls the model and never touches the
page: `GET /api/v1/sessions/{id}/plan` and `GET /api/v1/sessions/{id}/steps` supply every value.

| Area | Source |
| --- | --- |
| Session list | The same `GET /api/v1/sessions` the dashboard uses; pick one to read it |
| Plan header | Version, derived plan status, planning and evaluating models, creation time, summary |
| Test cases | Stored verdicts, priority, the verdict note, the cited step indexes, and the failure class with its explanation when the case was analysed |
| Evidence steps | Every recorded step: action, target, page title and HTTP status, step error, console errors and failed requests |

A session that was never planned is a state of its own, not an error: the screen says no plan exists
and names the call that creates one. Reloading refetches only the report. `use-report.ts` tags its
answer with the session id, so a new selection reads as loading without a state update inside the
effect, and a `404` on the plan becomes "no plan" instead of a failure message.

No button on this screen plans, runs, evaluates or analyses. Those are separate API calls with a
cost, and a report is a view of what is already stored. The screen also shows any stored bug reports and the Day 17
verdict and step-duration charts.

---

## Bug reports (Day 16)

A test assumption and an automation error are the test's problem, not the site's. Only an
`application_bug` becomes a report, and `POST /sessions/{id}/plan/bug-reports` builds one for every
analysed application bug in the latest plan.

Nothing in a report is new prose from a model. The model explained the failure on Day 14; this step
assembles what it and the run already stored:

| Field | Source |
| --- | --- |
| Title and expected behaviour | The stored case |
| Analysis | The explanation stored by the failure analysis |
| Severity | Computed: `critical` for a 5xx document or an uncaught page exception, otherwise the case's priority |
| Actual behaviour | The 5xx status, console errors and failed requests quoted from the evidence steps |
| Reproduction steps | The recorded actions that served the case, in order |
| Evidence steps | The steps the case served plus the steps its verdict cited |

A report needs the failure analysis, so the order is: plan, run, evaluate, analyse, report. That is
a `409` until an analysed application bug exists and a `404` until a plan exists. Generating again
updates the same report instead of adding a second one. A new evaluation or a new analysis deletes
the stored reports, because they would quote a verdict or an explanation that no longer exists.
Because a report reads stored rows only, it needs no API key, touches no page, and works after the
session has finished. `GET /sessions/{id}/plan/bug-reports` returns the stored list, and the Reports
screen shows it.

---

## Charts (Day 17)

Day 17 adds Recharts to the two screens that already have stored rows to plot. No endpoint was added:
`lib/chart-data.ts` derives every series from data the screen already loaded, so a chart cannot
disagree with the table beside it.

| Chart | Where | Series |
| --- | --- | --- |
| Sessions created | Sessions screen | Sessions per local day for the last 7 days, from `created_at` |
| Sessions by status | Sessions screen | Stored status counts, from the session list |
| Case verdicts | Reports screen | Stored `passed`/`failed`/`skipped`/`pending` counts of the latest plan |
| Step duration | Reports screen | `duration_ms` of each recorded step, oldest first |

Charts render only when there is something to show: the session charts need at least one stored
session, a day with no session is a real zero in the 7-day chart, and a session with no steps says so
instead of drawing an empty axis. Series colours come from `--chart-*` tokens defined for the dark
and light themes, so they match the badges and stay readable in both. Bars and slices do not animate:
the values are a report, not a transition, and instant drawing also works in a background tab where
animation frames are paused.

---

## Knowledge notes (Day 18)

Day 18 gives the planner a small knowledge base. A note is a short piece of black-box
testing guidance: the reviewed seed corpus lives in `app/llm/knowledge.py`, and
`POST /api/v1/knowledge` adds an operator note. Every note is embedded once and stored in
`knowledge_documents` with the model that embedded it.

When `/plan` runs, `KnowledgeService.search` embeds the objective plus the page title,
headings and button labels, ranks the stored notes by cosine similarity and keeps the
best 3 with a score above zero. They travel in the plan payload as `reference_notes`
with each content cut to 500 characters, and the plan instructions say they are guidance
only: they never override the objective, the page evidence or the rules. The plan row
stores the retrieved titles (`knowledge_note_titles`), so the report says what the plan
was grounded on.

| Choice | Why |
| --- | --- |
| Cosine score over stored JSON vectors, in Python | The corpus is small; this needs no vector extension and runs on SQLite and PostgreSQL alike |
| Seed notes inserted lazily on first list or search | No startup hook, and no key is needed to boot the app; existing titles cost no embedding call |
| A note embedded by another model is skipped | Vectors from two models are not comparable; changing `OPENAI_EMBEDDING_MODEL` means re-ingesting |
| Embedding failure is a `502`/`503`, like the plan call | The plan call has one failure rule: if its knowledge cannot be retrieved, the call fails the same way a model failure does |

A plan service built without a knowledge service sends `reference_notes: []`, which keeps
the existing planner tests and the payload shape unchanged. The `POST /knowledge` route
returns `409` for a duplicate title, `502` when the embedding call fails and `503`
without an API key.

---

## Evaluation (Day 19)

`GET /api/v1/evaluation` scores the agent's stored results. It reads stored rows only —
every session's latest plan and its case verdicts, the recorded steps, the stored failure
analysis and the bug reports of that plan — so it calls no model, touches no page and
needs no API key.

| Group | Values |
| --- | --- |
| Outcome totals | Planned and evaluated plans, grounded plans, cases, passed/failed/skipped/pending, pass rate, the three failure classes, unanalysed failures, bug reports, steps |
| Consistency checks | Four code rules over the same rows, each `passed`, `failed` or `not_applicable` with its checked and failed counts |
| Per-session rows | The same verdict counts and pass rate for one session, its plan version and status, analysed failures, reports, steps, retrieved notes and how many checks it broke |

The four checks are:

1. `verdict_evidence` — every passed or failed verdict cites at least one step that exists in its session.
2. `failure_class` — every stored failure class equals the class the evidence steps prove now (`classify_failure`).
3. `analysis_scope` — a case that is not failed carries no failure class or explanation.
4. `bug_reports` — every stored report belongs to a case of that plan that is failed and analysed as an `application_bug`.

The pass rate is `passed / (passed + failed)`: a skipped case was not exercised, so it is a
coverage gap, not a failure. It is `null` when no case has been decided. Only each
session's latest plan version is evaluated; earlier versions are history. A check with
nothing to examine is `not_applicable`, so an empty database does not look like a clean
result. The Evaluation screen in the dashboard shows the same values and reloads them on
request.

---

## Run jobs and Docker Compose (Day 20)

Day 20 moves long runs off the HTTP request and puts the stack in containers.
`POST /sessions/{id}/run-jobs` stores a `run_jobs` row and sends its id to a Celery worker
through Redis; the call returns `202` at once. The worker runs the same
`AgentLoopService.run` that `/run` uses — same planner, same run-service checks — then records
the outcome on the job row. `GET /run-jobs/{job_id}` and `GET /sessions/{id}/run-jobs` report
`queued`, `running`, `succeeded` or `failed`, with `stop_reason` and `iterations` once it
succeeded, or a short `error` when it failed. Steps, verdicts and reports are still read from
the endpoints that own them.

| Piece | File | Responsibility |
| --- | --- | --- |
| Table | `app/models/run_job.py` | `run_jobs`: status, iteration cap, stop reason, error, timestamps |
| Service | `app/services/jobs.py` | Enqueue (running session, one active job), publish, update, read |
| Worker | `app/workers/` | Celery app on Redis; `execute_run_job` task; runner around the loop |
| Schema | `alembic/versions/0008_…` | Creates `run_jobs` with a partial unique active-job index |
| Stack | `docker-compose.yml` | PostgreSQL, Redis, API, worker, nginx frontend |

Rules and choices:

- **Job state is a PostgreSQL row; Redis carries only the job id.** A Redis restart cannot lose the
  answer to "did this run finish".
- **One queued or running job per session**, enforced by a partial unique index as well as the service
  check; a second enqueue is a `409`.
- **A broker failure is a `503` and a `failed` job row** with a short reason — never a job stuck in
  `queued` with no worker coming.
- **The worker holds no extra power.** It imports the same services the API uses and calls the same
  loop; budgets, locks and action validation are unchanged.
- **The synchronous `/run` stays.** It is still the simplest local call and the contract tests cover
  it; the queue is for callers who do not want to hold a request open.

What is still not there: progress streaming, mid-flight cancellation, and recovery of a job left
`running` by a crashed worker (the row shows the truth; an operator must clear it). The dashboard
has no job button yet — it is read-only — so jobs are created with the API for now.

Compose details: the API container runs migrations on start and publishes `127.0.0.1:8000`; the
worker waits for the API health check; nginx serves the built dashboard on `127.0.0.1:8080` and
proxies `/api/` to the API so the browser uses one origin. Both backend containers bake Chromium
into the image and run as a non-root user; `shm_size` is raised for Chromium. Docker was not
installed on the build machine, so the Compose file was not run there — treat the first
`docker compose up --build` as its check.

---

## Test plans and results (Days 10–11)

`POST /sessions/{id}/plan` asks the model for the strategy the run should follow: a summary and 1–7
ordered test cases, each with a title, the behaviour it exercises, the observable outcome that proves
it, and a priority. Like `/decide` it executes nothing — the page is not touched and no step is added —
so a plan can be read, rejected or regenerated before it costs a browser action.

A plan is an object with several fields, not one tool call, so this endpoint uses **Structured
Outputs** rather than function calling: the JSON Schema is sent with `strict: True`, the provider
constrains the answer to it, and Pydantic checks the same shape again in this process.

| Piece | File | Responsibility |
| --- | --- | --- |
| Instructions + schema | `app/llm/plans.py` | Static planning prompt, closed JSON Schema, parser |
| Payload | `app/llm/prompts.py` | Objective, limits, available actions and the observed page |
| Client | `app/llm/client.py` | `StructuredClient` seam and the Responses API request |
| Service | `app/services/planning.py` | Generates, stores, reads and evaluates plans |
| Schema | `app/schemas/plans.py` | `TestPlan` (model output), `PlannedCase`, `SessionPlanResponse` |
| Tables | `app/models/plan.py` | `session_plans` (one row per version) and `session_test_cases` |

The bounds live in Pydantic, not in the JSON Schema: strict mode supports only a subset of the
schema language, where an unsupported keyword is a request error rather than a guardrail. So the
provider constrains *shape* and this process enforces *size* — at most 7 cases, and capped lengths on
every field. An answer that misses either check is a `502` with the offending field named and the
content itself left out of the message. Planning a session that is not running, or has no observation
yet, is a `409` before any model call.

### Stored plans and case verdicts (Day 11)

`POST /plan` now writes the plan to `session_plans` and its cases to `session_test_cases`, so
`GET /sessions/{id}/plan` returns it later. A second `/plan` call does not overwrite the first: it
stores version 2, and version 1 keeps its results, so a verdict always belongs to the plan it judged.

`POST /sessions/{id}/plan/evaluate` asks the model to judge the latest plan against the steps the run
already recorded. It is a separate call because evidence arrives while the run acts, and the judgement
usually happens after the run has stopped — evaluation therefore works on a finished session, unlike
planning. The model answers only `passed`, `failed` or `skipped` for each case, and must cite the step
numbers it relied on.

The answer is checked by this process, not trusted:

- every case is judged exactly once, and no unknown case is accepted;
- a `passed` or `failed` verdict must cite at least one step;
- every cited step must exist and must have been in the prompt (the first step and the most recent 14,
capped like the decision history);
- the plan's own status is **derived** from the stored verdicts — `pending` (nothing judged),
`partial` (some cases pending), `failed` (any failure), `passed` (all judged, none failed).
`skipped` is a reported gap, not a failure.

A bad answer is a `502` and stores nothing; the cases stay `pending`. The page is never touched by
either endpoint, so evaluation cannot change the evidence it is reading.

### Following the plan (Day 12)

The loop reads the latest stored plan and works its cases in order (see the agent-loop section above);
the model moves from one case to the next with the `next_case` tool, and every step records the case it
served. A case that cannot be exercised is still evidence: it ends as `skipped` when evaluated.

Not done yet: the loop re-plans when a case spends its allowance, not from a stored `failed` verdict,
and it still does not evaluate as it goes — `/plan/evaluate` remains a separate call after the evidence
exists. A case closed by the step cap is therefore reported as unfinished, not as failed. Failure
analysis is also a separate call: `/run` neither evaluates nor classifies, so the dashboard must ask
for both once the evidence exists.

---

## Getting started

Requirements: Python 3.13+, Node 20+, Git, PostgreSQL 16+. Docker with Compose is optional and is
the quickest way to run the whole stack.

### Docker Compose (Day 20)

```bash
cp .env.example .env          # set POSTGRES_PASSWORD and, for model calls, OPENAI_API_KEY
docker compose up --build
```

- Dashboard: http://127.0.0.1:8080 (nginx serves the built bundle and proxies `/api/` to the API)
- API: http://127.0.0.1:8000/api/v1/health
- The `api` container runs `alembic upgrade head` before starting; the `worker` waits for the API
  health check. Published ports bind to `127.0.0.1` only; PostgreSQL and Redis are not published.

Then the manual setup from scratch:

### Backend

```bash
cd backend
python -m venv .venv
cp .env.example .env            # PowerShell: Copy-Item .env.example .env
.venv/Scripts/python -m pip install -r requirements-dev.txt   # macOS/Linux: .venv/bin/python
.venv/Scripts/python -m playwright install chromium            # one-time, ~200 MB download

# one-time database setup (psql prompts for your postgres password)
psql -U postgres -c "CREATE ROLE testpilot LOGIN PASSWORD 'testpilot';"
psql -U postgres -c "CREATE DATABASE testpilot OWNER testpilot;"
```

Add the connection string to `backend/.env` (change the password for anything but a local dev
machine), then create the schema and start the API:

```bash
# DATABASE_URL=postgresql+psycopg://testpilot:testpilot@127.0.0.1:5432/testpilot
.venv/Scripts/python -m alembic upgrade head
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
- `DATABASE_URL` is read by both the API and Alembic, so migrations and the running service can
  never point at different databases.
- The browser only receives `VITE_*` variables. **Never put a secret in a `VITE_*` variable** — those
  are compiled into the public bundle.
- `OPENAI_API_KEY` is read server-side only, held as a `SecretStr`, and never returned by an API
  response or written to a log. An empty value is a valid state: `/decide`, `/plan` and
  `/plan/evaluate` answer `503` instead of attempting a call. `OPENAI_EMBEDDING_MODEL`
  (default `text-embedding-3-small`) names the model that embeds knowledge notes.
- Database credentials follow the same rule: server-side only, never in a response.
- `REDIS_URL` (default `redis://127.0.0.1:6379/0`) is the Celery broker. It carries only job ids;
  job state lives in PostgreSQL. The API starts without Redis; queueing a job answers `503`.
- For Docker Compose, the root `.env` (template: `.env.example`) supplies `POSTGRES_PASSWORD` and
  `OPENAI_API_KEY`; the images contain no secrets and never copy `.env` (see `.dockerignore`).

---

## Security posture

TestPilot AI will only test sites the operator owns or is authorised to test. Controls implemented so
far: SSRF protection that checks the URL's shape, blocks private/loopback/link-local literals, resolves
hostnames before navigating and re-checks every request (so redirects are covered); a closed action set
(click, fill, press — nothing else) whose targets and key names are validated against fixed grammars
before Playwright sees them, each with its own bounded timeout; browser isolation (fresh context,
blocked service workers, no downloads); and per-session step and wall-clock budgets enforced in the
service, not in a prompt. Model answers are validated twice: the provider is constrained by a strict
schema, and Pydantic checks the same shape again before anything is stored or executed. The model still gets no shell, no arbitrary Python and no file system: its
only reachable capabilities are the three validated actions, and its proposals are validated before
they are returned, let alone executed. Page text is passed as untrusted data with an explicit
instruction to ignore anything inside it; the model cannot set timeouts, and `store=False` keeps each
request off the provider's side. There is still no authentication — the API is a local development
surface and must not be exposed publicly. Docker Compose publishes the API and dashboard on
`127.0.0.1` only and does not publish PostgreSQL or Redis; containers run as a non-root user. A queued
job is a stored UUID: the worker accepts only that id and runs the same validated loop and budgets.

---

## Roadmap

| Week | Focus |
| --- | --- |
| 1 | Foundation: FastAPI + React, browser automation, PostgreSQL persistence |
| 2 | AI: LLM integration, Structured Outputs, planner, function calling, agent loop, execution |
| 3 | Intelligence: failure analysis, bug reports, dashboard, RAG, evaluation, Docker, deploy |

Daily progress reports are recorded in the chat as the project proceeds.
