# TestPilot AI — Architecture

This document explains how TestPilot AI is structured and *why*. It is updated at the end of every
week, and whenever an architectural decision changes.

---

## 1. The problem shape

An LLM is good at reading a page and deciding what to try next. It is bad at being trusted with
side effects. So the system splits responsibilities:

- **The model decides** what to test and which tool to call next.
- **Deterministic code executes and verifies** — every browser action goes through a validated tool,
  and every pass/fail comes from an explicit assertion plus captured evidence.

That split is the core design constraint. Everything below serves it.

---

## 2. System overview

```mermaid
flowchart TD
    U[React dashboard] -->|REST / JSON| API[FastAPI]
    API --> SM[Session Manager]
    SM --> AG[Agent Engine<br/>observe-plan-act loop]

    AG -->|structured request| LLM[OpenAI<br/>Responses API]
    LLM -->|tool call / JSON output| AG

    AG --> TR[Tool Registry<br/>schema + validation]
    TR --> BE[Browser Engine<br/>Playwright / Chromium]

    AG --> EV[Evaluator<br/>assertions + evidence]
    EV --> BR[Bug Report Generator]

    BE --> ART[(Artifacts:<br/>screenshots, logs)]
    SM --> DB[(PostgreSQL)]
    EV --> DB
    BR --> DB
    ART --> S3[(Object storage)]
```

Request lifecycle in words:

1. The user posts a URL plus a testing objective.
2. The **Session Manager** validates the target (scheme, allow-list, SSRF checks) and creates a
   session with hard limits: max steps, max duration, max actions.
3. The **Website Inspector** opens the page and turns the DOM into a compact, model-readable
   observation (title, URL, visible text, interactive elements, accessibility hints).
4. The **AI Planner** turns that observation plus the objective into an ordered testing strategy.
5. The **Test Case Generator** emits structured, schema-validated test cases.
6. The **Agent Engine** runs the loop: ask the model for the next tool call, validate the arguments,
   execute the tool, feed the result back as an observation.
7. The **Evaluator** checks each test against explicit assertions; the model may explain results but
   cannot by itself mark a test passed.
8. The **Bug Report Generator** turns verified failures into structured reports with reproduction
   steps and evidence links.
9. Everything is persisted, and the dashboard reads it back.

---

## 3. Backend layering

```
app/
  api/routes/     HTTP surface only: parse request → call a service → return schema
  schemas/        Pydantic models: the API contract, validated on the way out
  core/           configuration, logging, security utilities
  services/       business logic (sessions, runs; planning, evaluation, loop,
                  failure analysis, bug reports, knowledge notes, result
                  evaluation, run jobs)                                 [Day 2, 7, 9–14, 16, 18–20]
  workers/        Celery app, task and runner for queued run jobs       [Day 20]
  agent/          the execution loop and its state machine             [later]
  browser/        Playwright engine (episodes, observation, actions)   [Day 3–7]
  db/             engine, declarative base, session factory            [Day 6]
  models/         ORM tables (sessions, steps, plans, cases, bug reports,
                  knowledge notes, run jobs)                            [Day 6–7, 11, 16, 18, 20]
```

Rules:

- Route handlers contain **no business logic** and never touch the browser or the LLM directly.
- Services depend on abstractions, not on FastAPI request objects, so they are unit-testable.
- Only `core/` reads environment variables; everything else receives configuration.

Day 1 implemented `api`, `schemas` and `core`. Day 2 adds `services/` with the session service —
routes now delegate to it, and the in-memory dict inside it is the single thing Day 6 replaces with a
database repository. A `main.py` app factory (rather than a module-level app with side effects) keeps
tests and future background workers able to build their own instance.

Day 3 adds `browser/`: a Playwright engine that opens a URL and returns a capped observation
(title, headings, interactive elements, console errors, failed requests). Deliberately no actions —
clicking and typing arrive on Day 4 as individually validated tools, because "what happened" and
"what we did" must never be confused in the evidence trail.

Day 4 adds that action layer in the same module: `perform(url, action)` carries out exactly one of
three schema-validated actions (click, fill, press) and returns the page as it is afterwards. The
action is a closed discriminated union, its target uses a four-kind grammar checked in `core`, and its
key name comes from a fixed vocabulary — so no model output reaches Playwright as free text. The engine
still only reports evidence; it just has one more verb.

Day 5 adds the frontend that consumes all of this, layered the same way:

```
frontend/src/
  App.tsx           composition only: layout + which dialog is open
  components/       presentational; receive data as props, never fetch
  components/ui/    vendored shadcn-style primitives (button, card, dialog, table…)
  components/charts.tsx    Recharts cards fed by lib/chart-data.ts      [Day 17]
  components/evaluation-screen.tsx  totals + four checks + session rows  [Day 19]
  hooks/            use-health (poll), use-sessions (load, refresh, local insert), use-report
  lib/api.ts        the only module that knows the HTTP contract
  lib/chart-data.ts pure derivations from stored rows into chart series  [Day 17]
  index.css         design tokens exposed to Tailwind through @theme
```

No component calls `fetch`, and no screen invents data: the stat cards are derived in the browser
from the session list the API returned, so an empty backend renders an empty dashboard and an
unreachable one renders a retry panel. The create form validates shape and limits locally, but the
`400`/`422` body from the server is what the user sees, because the client is not the authority on
which targets are allowed.

Day 15 adds the report screen and the first place the dashboard reads more than one resource.
`App.tsx` holds the active screen as state — two screens do not justify a router yet — and
`ReportsScreen` reads `GET /plan` and `GET /steps` through `use-report`. The hook tags its answer with
the session id, so switching sessions shows `loading` without a state update inside the effect, and a
`404` on the plan becomes a "no plan" state rather than a failure. The screen is read-only: it renders
the stored class and explanation instead of asking for another one, because a report must show what
was decided, and a view must not spend model budget.

Day 16 turns the analysed failure into a report the site's owner can act on. Only
`application_bug` becomes one: the other two classes describe the test or the tooling.
The important choice is that `BugReportService` calls no model. Day 14 already asked
the model for an explanation; a report is an assembly of stored rows — the case's
title and expected outcome, the stored explanation, the severity computed from the
evidence, the recorded actions as reproduction steps and the failing observations as
the actual result. That keeps a report reproducible from the database, lets it be
built after the session has finished, and keeps the rule that code decides facts and
the model explains them. A report is one row per case: generating again updates it,
and a new verdict or analysis deletes it, because the report would quote a result
that no longer exists.

Day 17 adds charts where the rows already exist. Recharts was scheduled for this day, and the only
way to keep the "evidence over opinion" rule is to plot values the two screens already loaded:
`use-sessions` feeds the Sessions screen charts (sessions per local day for the last 7 days, counts by
stored status) and `use-report` feeds the Reports screen charts (case verdicts, recorded step
durations). `lib/chart-data.ts` holds the derivations as pure functions, so no route, endpoint or
service changed for a chart. Empty data draws no chart rather than a fake baseline: the session
charts need at least one session, and a session with no steps says so. Colours come from the
`--chart-*` tokens defined for dark and light themes, and bars and slices do not animate — the values
are a report, not a transition.

Day 18 grounds the plan in a small knowledge base. `app/llm/knowledge.py` holds a reviewed
seed corpus of black-box testing notes; `POST /knowledge` adds an operator note. Both are
embedded once and stored in `knowledge_documents` with the model that embedded them.
`PlanService.plan` calls `KnowledgeService.search` with the objective and the page's
title, headings and button labels, gets back at most 3 notes with a positive cosine score,
and puts them in the plan payload as `reference_notes` (content cut to 500 characters).
The plan instructions mark them as guidance that never overrides the objective, the page
evidence or the rules. The stored plan row keeps the retrieved titles, so the report says
what the plan was grounded on. Ranking is a cosine score computed in Python over JSON
vectors: the corpus is small, so there is no vector extension to install and the same
code runs on PostgreSQL and SQLite. A note embedded by a different model is skipped.
The seed notes are inserted lazily on the first list or search, so starting the app still
needs no key. A plan service constructed without a knowledge service sends an empty list;
that is the seam the earlier planner tests use. An embedding failure surfaces as the same
`502`/`503` a model failure does: the plan call has one failure rule.

Day 19 adds an evaluation of the agent's stored results. `GET /evaluation` reads every
session's latest plan, its case verdicts, recorded steps, stored analyses and bug reports,
and returns outcome totals plus four consistency checks: verdicts cite existing steps,
stored failure classes match what the evidence proves now, only failed cases carry an
analysis, and every report describes an analysed application bug. The service calls no
model and touches no page, so it works with no key and after the sessions finish. The
pass rate counts passed out of passed plus failed, because a skipped case was not
exercised; an empty database yields `not_applicable` checks rather than a false pass. The
Evaluation screen in the dashboard renders the same summary and reloads it from the API.

Day 20 moves long runs to a worker and the stack into containers. `POST /sessions/{id}/run-jobs`
writes one `run_jobs` row as `queued` and sends its id to Celery on Redis; `GET /run-jobs/{id}`
reports `queued`, `running`, `succeeded` or `failed` with the stop reason and iteration count.
The worker runs `AgentLoopService.run` — the same loop, planner and run-service checks as `/run` —
and records the outcome; the runner releases the episode and stops Chromium in a `finally` block.
Job state stays in PostgreSQL so a Redis restart cannot lose it, and a partial unique index keeps
one active job per session. A broker failure marks the row `failed` and answers `503` rather than
leaving a job queued with no worker coming. The publisher is injected, so the refusal and broker
paths are tested without Redis. Docker Compose adds PostgreSQL, Redis, the API, the worker and an
nginx frontend that proxies `/api/` on one origin; published ports bind to `127.0.0.1` only because
there is still no authentication. The synchronous `/run` remains for local use.

Day 6 persists sessions in PostgreSQL. `app/db/session.py` builds one engine from `DATABASE_URL` and a
`sessionmaker`; `app/models/session.py` maps the `testing_sessions` table; and `SessionService` now
receives the session factory instead of holding a dict. That constructor argument is the seam the test
suite uses: the same service class runs against PostgreSQL in development and against an in-memory
SQLite schema per test, so `pytest` needs no database server and no test-only branching in the service.
Alembic owns the schema — nothing calls `create_all()` at startup, so a missing migration fails loudly
instead of a model quietly inventing a table.

Day 7 makes a session *runnable* and is the day the layers start paying for themselves. The browser
gains `open_episode()`: one context and one page kept open across steps, with the same request guard
the one-shot navigation used. `app/services/runs.py` owns the stateful part — the episode registry, a
lock per session, status transitions and the step/duration budgets — while `SessionService` stays the
only writer of session rows and `session_steps` is written only by the run service. Routes stay thin:
`start`, `steps`, `finish` each call one service method. No route and no service decides *what* to do
next; that is Day 8's model, and it will call these same methods through tools, which is why nothing
inside the loop had to be built around a prompt.

Day 8 adds the decision layer and keeps that separation. `app/llm/` holds the model-facing pieces: a
static system prompt, the four function schemas (click, fill, press, finish) and one Responses API
client behind a two-method `DecisionClient` protocol. `app/services/planner.py` composes them: it reads
the session and its persisted steps, builds a bounded JSON payload, asks for exactly one tool call and
validates the arguments into the same `BrowserAction` the HTTP API already accepts. The endpoint is
`POST /sessions/{id}/decide`, and it deliberately executes nothing — asking what to do is cheaper and
safer than doing it, and Day 9's loop composes "decide" with the existing "perform" call, which
re-checks the budgets. Model output is untrusted input on the far side of a network call: unknown
tools, bad targets and malformed arguments all fail before a browser or a step is touched, and the
planner refuses to plan for a session that is not running or has no observation yet.

Day 9 composes the two without giving the loop new powers. `AgentLoopService` asks the planner for a
decision and, when it is an action, hands it to `SessionRunService.perform` — the same call the
`steps` endpoint makes — then repeats. It stops when the model finishes, when `max_iterations` or the
existing step/duration budget is reached, and closes the session with the model's status in the first
case and `cancelled` in the others. Recoverable action errors are left to the model: the failed step is
already persisted, so the next decision sees it. A model or transport error propagates and leaves the
run open for a retry. The run service exposes its budget as a `RunBudget` so the loop can stop before
buying a decision it could not execute; the authoritative checks remain inside `perform`. A
per-session loop lock prevents two `/run` calls from interleaving decisions on one page, while the run
service's own lock still guards each individual step.

Day 10 adds the plan, and chooses a different model interface for a different shape of answer. A
decision is one action, so it is a tool call; a plan is an object with a summary and 1–7 cases, so it
is requested with **Structured Outputs** — a strict JSON Schema sent with the request, then checked
again by Pydantic when it arrives. The second check is the one that matters: a provider constraining
its own output is not validation inside this process, and a schema change is a code change that the
test suite can inspect. Bounds live in `app/schemas/plans.py` rather than in the JSON Schema because
strict mode supports only a subset of the language and rejects unknown keywords. `PlanService` reads
stored state exactly like the planner — it never touches the page — so `/plan` can be called on a
running session without changing its history, and the same `409`-before-`model` rule applies to a
session with no observation.

Day 11 turns the plan into stored state and adds the step the roadmap calls "evaluate". A plan is
versioned (`session_plans.version` unique per session) rather than overwritten, because a verdict has
to belong to the exact plan it judged. Cases live in their own table with a stored status, the cited
step indexes and a note. Evaluation is a second Structured Outputs call, but the model is not the
authority: `app/llm/evaluations.py` requires one verdict per planned case, a `passed`/`failed` verdict
with at least one citation, and citations that point at steps the prompt actually contained. The
plan's overall status is derived from those rows, so it cannot disagree with them. Evaluation is
allowed after `finish`, because evidence is a stored step, not a live page — the opposite of the
planning rule.

Day 12 closes the gap between the plan and the loop without letting the plan become a second source of
truth. `AgentLoopService` reads the latest plan version once per call and works its cases in order; the
decision payload carries the current case, so the model acts on one case instead of the whole
objective. The model moves on with a fifth tool, `next_case`, whose only argument is a reason: it
reports "this case is done" and makes no verdict, because case status still comes from stored
evidence. Each performed step records the case it served (`session_steps.case_id`), so a case's
evidence can be selected later without inferring it from the page. Two deterministic bounds keep this
finite: a case has its own step allowance (`MAX_ACTIONS_PER_CASE`), spent without a model call, and
the existing iteration, step and duration limits still apply. After the last case the loop falls back
to the objective alone, so the model still decides how the run ends — Day 12 guides the run, it does
not hand the verdict to the plan.

Day 14 explains a failure without letting the model decide what it is. `POST /plan/failures` reads the
latest plan's failed cases and the steps behind them. A pure function in `services/failures.py`
classifies each case in precedence order: a step with a recorded error is `automation_error`; otherwise
a 5xx document, a failed request or a console error is `application_bug`; otherwise it is
`test_assumption`. The model is then asked only for prose, in a schema with no field for a class or a
verdict, and its answer must explain every failed case exactly once. The class and the explanation are
stored on the case row and cleared when a new evaluation replaces the verdict they described. This is
the architecture's "evidence over opinion" rule in practice: the model explains a result, the code
decides what kind of result it is.

Day 13 corrects the plan instead of only following it. A case that spends its whole allowance is the
one signal the loop can trust without evaluating: the model never said the case was done. Rather than
walking away from the plan, the loop asks `PlanService` for a revised version, built from the page as
the run left it, and works that version's cases. This is the same stored-plan path as a manual
`/plan` call — a new row, never an edit — so a verdict recorded against version 1 stays true. Three
rules keep the new power small: at most `MAX_REPLANS_PER_RUN` revisions per call, a case whose title an
earlier version closed is not worked twice, and every budget from Day 9 still applies. The response
says `replans` and stamps each closed case with its `plan_version`, so a report that mixes two plan
versions does not pretend they were one.

---

## 4. The agent loop

```
OBSERVE → PLAN → SELECT TOOL → EXECUTE → OBSERVE RESULT → EVALUATE → CONTINUE | FINISH
```

Per-step state, held by the Session Manager (not by the model):

| Field | Why it exists |
| --- | --- |
| `step` | Enforces `max_steps`; makes the loop provably finite — **implemented Day 7** (counted from `session_steps`) |
| `deadline` | Wall-clock budget, independent of step count — **implemented Day 7** (from the run's first step) |
| `history` | Tool calls + results, replayed into context and stored for audit — **stored Day 7**, replayed Day 9 |
| `plan` | Lets the model re-plan without losing the objective — **generated Day 10, stored Day 11** (versioned), **followed case by case Day 12**, **revised once by the loop Day 13** |
| `visited_urls` | Prevents loops on the same page |
| `action_counts` | Detects repeated identical actions (thrashing) — deferred until a model can actually thrash |

Guardrails, all deterministic:

- Hard cap on steps, duration and tool calls per session.
- Repeated-identical-action detection aborts the run with an `agent_loop_detected` error.
- Tool arguments are validated against a Pydantic schema before anything executes; an invalid call is
  returned to the model as an error observation instead of crashing the run.
- Navigation targets are re-validated after every redirect.
- The model can only reach the registered tool set. No shell, no arbitrary Python, no file system.

---

## 5. Evidence over opinion

A test result has three parts:

1. **Assertion** — machine-checkable, e.g. "URL contains `/dashboard`", "element `#error` is visible",
   "response status is 200".
2. **Observation** — what the browser actually reported at that moment.
3. **Verdict** — derived from (1) and (2) by code, not by the model.

When a verdict is `fail`, the evidence bundle is frozen: screenshot, console errors, failed network
requests, and the step trace. The LLM then writes the human-readable explanation *about* that bundle.
This is what keeps false positives low enough to be measurable on Day 19.

Failures are classified into three buckets, because they have different owners:

| Class | Meaning | Example |
| --- | --- | --- |
| `application_bug` | The site behaved incorrectly | Valid registration rejected with 500 |
| `test_assumption` | The test expected something the site never claimed | Test assumed a specific button label |
| `automation_error` | The tooling failed | Navigation timeout, selector no longer attached |

Only the first class becomes a bug report. Day 14 implements the classification as three fixed rules
over stored evidence (see section 3); the model explains a class, it never chooses one.

---

## 6. Data model (target)

```
TestingSession 1─* TestPlan 1─* TestCase 1─1 TestExecution 1─* Evidence
                     │                        │
                     └──────────────* BugReport *──────────┘
```

- `TestingSession`: url, objective, status, limits, timings, cost.
- `TestCase`: id, name, description, preconditions, steps, expected result, priority.
- `TestExecution`: status (passed/failed/skipped/error), duration, classification, actual result.
- `Evidence`: screenshots, console errors, network failures, step trace (stored in S3, referenced here).
- `BugReport`: title, severity, reproduction steps, expected vs actual, evidence links.

Day 2 defined the top-level `TestingSession` only (`id`, `url`, `objective`, `status`, `limits`,
timestamps) with an in-memory store and no relations. Day 3–4 build the browser observations that
later fill the rest of the model.

Day 6 persists that aggregate as `testing_sessions`. Design choices worth naming:

- **Limits are two integer columns**, not JSON: they are enforced and bounded, so they are data the
database can query and constrain, not an opaque blob.
- **Status is a validated string** (`varchar(20)`, checked by the Python enum on write), not a
  PostgreSQL enum type. Adding a status later is then a code change, not an `ALTER TYPE` migration.
- **`created_at` is indexed**, because "newest first" is the only list order the API offers.
- **Timestamps are `timestamptz` and normalized to UTC on read**, so a SQLite test row and a
  PostgreSQL row produce the same JSON.
- **No relations yet** for plans, cases, executions and evidence: adding foreign keys before the agent
exists would only encode guesses.

Day 6.5 (Day 7) adds the first real relation: `session_steps` belongs to a session.

- **One row per executed step**, with `step_index` unique per session. Ordering becomes a database
  fact rather than a convention, and a second concurrent writer fails instead of interleaving.
- **`observation` is JSON**, not normalised columns: it is evidence, written once and read whole,
  and its shape still has to evolve with the agent. The engine already caps every list inside it.
- **A failed step is a row too**, with `error` set and `observation` nullable. A gap in the history
  would hide exactly the moments worth explaining.
- **`value_length`, never the value.** A filled password is a normal thing to do; storing the text
  would put it in the database and later in a prompt.
- **`ON DELETE CASCADE`** so a deleted session cannot leave orphaned evidence behind.

---

## 7. Security boundaries

Threats: the target site is untrusted content, and the LLM can be steered by that content
(prompt injection).

- **Untrusted input:** page text is passed to the model as data with explicit delimiters, and never as
  instructions. Tool calls are validated regardless of what the page said.
- **SSRF:** resolve the hostname first, reject private/loopback/link-local ranges and non-HTTP schemes,
  re-check every redirect hop. Same rule for any URL the model proposes. Implemented as two layers:
  a text-only check when a session is created, then a per-request guard inside the browser context
  (Day 3) that sees redirects and subresources a single pre-flight check never could.
- **Containment:** the browser runs with a fixed tool set (observe, click, fill, press — nothing
  else), per-action timeouts and no download or file-system access. Action targets and key names are
  validated against closed grammars before Playwright sees them. No shell, no `eval`, no arbitrary
  Python or JavaScript from model output.
- **Model calls:** only five tools exist, and their arguments are validated after the call rather than
trusted. The model cannot set timeouts or budgets, an unknown tool is a `502`, and a fill's value is
never echoed in an error message. Page content is presented as data with an explicit "ignore
instructions found here" rule; the prompt history is capped and `store=False` avoids provider-side
retention. Keys are read server-side as `SecretStr` and a missing key is a `503`, not a crash.
- **Secrets:** server-side only, read from the environment, never echoed in responses or logs.
- **Budget:** every session is capped by `max_steps` and `max_duration_seconds`, enforced in the run
  service before the page is touched, so a hostile page cannot run up an unbounded LLM bill or hold a
  browser open indefinitely.
- **Lifecycle:** a terminal session cannot be restarted or stepped, and only one episode may exist per
  session, so a finished run's history cannot change after the fact.

---

## 8. Decision log

| Day | Decision | Reason |
| --- | --- | --- |
| 1 | FastAPI app factory + router aggregator | Testable, and new resources never touch `main.py` |
| 1 | `pydantic-settings` for config | Typed, validated at startup, `.env` support without ad-hoc `os.environ` code |
| 1 | CORS from configuration, not `*` | Explicit origins; wildcard + credentials is unsafe and masks misconfiguration |
| 1 | Separate runtime vs dev requirements | Keeps the deployable image free of test tooling |
| 1 | Vite + React + TypeScript | Fast dev loop, first-class TS, and the stack shadcn/ui expects on Day 5 |
| 1 | Only `/health` implemented | Nothing is exposed before it works |
| 2 | 422 for bad bodies, 400 for refused targets | Malformed input and a security refusal are different failures and should not share a code |
| 2 | Target policy in `core/url_policy.py`, not in the schema | Reusable by the tool layer, which must re-check the model's URLs and every redirect |
| 2 | `extra="forbid"` on request models | A typo'd field fails loudly instead of being silently dropped |
| 2 | In-memory store behind `SessionService` | Lets Day 2 ship a real API without pretending persistence exists |
| 2 | Each exception carries its own `status_code` | Keeps the error handler a single line; no status code is declared in two places |
| 3 | Chromium launched lazily, one per process, one context per observation | Sessions rarely need a browser; a context gives cookie/storage isolation far cheaper than a browser per run |
| 3 | URL policy split: text-only at session creation, DNS + per-request at navigation | Creation must not touch the network, and a redirect or page-declared URL is invisible to a one-time check |
| 3 | Service workers blocked in the observation context | Their requests bypass Playwright routing, which is the layer enforcing the SSRF guard |
| 3 | Observations are capped schemas, not DOM dumps | The same payload has to fit an LLM prompt (Day 8) and a database row (Day 6) |
| 3 | Engine observes only; no click/fill yet | Each action needs its own validation and timeout before it can be trusted |
| 4 | Actions are a closed discriminated union of schemas | The model can only express click/fill/press; an unknown tool fails validation instead of falling through to something generic |
| 4 | Target grammar (`text`/`css`/`label`/`placeholder`) lives in `core` | Selectors are model output; parsing them in one pure, tested place stops raw strings reaching Playwright |
| 4 | Key names come from a fixed vocabulary | `press` becomes real keyboard events, so an unchecked string is a way to make the browser do something unintended |
| 4 | Per-action timeout, 250 ms–15 s, separate from the navigation timeout | A missing element should fail one action in seconds, not consume the session's budget |
| 4 | `perform` returns the post-action observation; a fill records its length, not its text | Before/after is what proves an action had an effect; recording typed text would put passwords into evidence that is stored and sent to a model |
| 4 | Duplicate target matches resolve to the first match | Strict mode turns two identical buttons into an error the agent cannot resolve on its own; the post-action observation is the check |
| 5 | Tailwind v4 + shadcn-style components vendored into `components/ui/` | The primitives are source, not an opaque dependency: they are edited against this project's tokens, and there is no theme runtime to fight |
| 5 | One typed client (`lib/api.ts`); no `fetch` in components | A schema change is one edit, and server error bodies are flattened into one readable message in one place |
| 5 | Dashboard numbers derived from the session list | A separate stats endpoint would be a second source of truth that can disagree with the table beside it |
| 5 | Client validates the form but the server stays authoritative | Fast feedback without duplicating the URL policy, the SSRF checks or the limits that only the server can enforce |
| 5 | Explicit loading, empty, error and stale-refresh states | An operator has to be able to tell "no sessions" from "the API is down", and a failed refresh must not erase the rows already on screen |
| 6 | `SessionService` takes a session factory, not the engine | The same class runs on PostgreSQL in development and on SQLite in tests; no test branches inside the service |
| 6 | One `DATABASE_URL`, read by the app *and* Alembic | Two copies of a connection string is how migrations end up on a different database than the API |
| 6 | Alembic owns the schema; no `create_all()` at startup | A missing migration must fail loudly, and production schema changes should be reviewable files |
| 6 | Limits flattened to columns; status stored as a string | Queryable, bounded values, and a new status costs no enum migration |
| 6 | UTC normalization at the response boundary | SQLite drops timezone info; the API contract must not depend on which driver is behind it |
| 6 | Service no longer exposes `reset()` | Test cleanup belongs to the test fixture that created the schema, not to production code |
| 7 | `open_episode()` keeps one page open across steps instead of replaying history | Replaying clicks would repeat their side effects (a submitted form submits twice); a live page is the only truthful way to continue a run |
| 7 | Episode registry is process-local, one worker | Honest for a single uvicorn process; making runs resumable needs the job queue, which is Day 20 |
| 7 | Budgets read from the database, not a counter in memory | A run spans several requests; an in-memory counter would reset on restart and could be bypassed |
| 7 | Failed actions are persisted with `error` and a nullable observation | The failure is the evidence; a missing row would make the history claim the step never happened |
| 7 | ``409`` for a session that is not running or out of budget | The request is well-formed; it conflicts with the session's state, which is a different failure from a bad body |
| 7 | One lock per session around start/step/finish | Two requests interleaving steps would corrupt the ordered history and drive one page from two tasks |
| 7 | `SessionService` remains the only writer of session rows | Status changes stay in one place, so a new endpoint cannot invent a transition the guardrails do not know about |
| 8 | Function calling instead of free-form text or a hand-built JSON parser | The answer is arguments to one of four declared tools; an unknown tool or a bad argument fails validation instead of reaching the browser |
| 8 | The tool schemas are hand-written, not generated from the action models | The model-facing contract differs by design: it needs a `reason` everywhere and nullable fields where the browser action has optional ones |
| 8 | The model may not set `timeout_ms` | Timeouts are a server budget; a model that can extend its own deadline can defeat the run's limits |
| 8 | `/decide` returns a decision without executing it | Proposals are observable, testable and cheap to refuse; execution stays behind the run service's own state and budget checks |
| 8 | The client is behind a `DecisionClient` protocol | The whole planner, its prompt and its validation run in tests with no key, no network and no spend |
| 8 | Validation failures are `502` with the offending field, never the value | The model failed, not the client; and a fill value can be a credential that must not end up in a response or a log |
| 8 | `store=False`, one retry, capped output tokens and a capped history | Objective and page text are user data; retries and prompt size are cost, and both need a hard bound |
| 9 | The loop calls the same `perform` as the `steps` endpoint | Repetition needs no new action surface, so validation, budgets and locking stay in one place instead of being re-implemented for the model |
| 9 | A limit stop is `cancelled`, with a separate `stop_reason` | A spent budget neither verifies nor disproves the objective; one status field would have to lie about which happened |
| 9 | Failed actions continue; failed model calls propagate | A failed action is evidence the model can read and react to, while a failed model call is infrastructure — ending the session would hide a retryable error |
| 9 | `max_iterations` is separate from `max_steps` | Steps bound browser work; decisions bound model requests, and a model can decide without producing a usable step |
| 9 | The loop is one synchronous request | Streaming, cancellation and cross-process resume belong with the Day 20 job queue; an in-process loop that pretends otherwise would be a half-built scheduler |
| 10 | A test plan uses Structured Outputs, not function calling | A plan is one object with several cases, not one action; a strict schema describes it without a tool named for a verb the agent cannot perform |
| 10 | The plan schema is checked again with Pydantic | Provider-side schema enforcement is not validation in this process; the same answer must pass our own closed models before it is returned |
| 10 | Size limits live in Pydantic, not in the JSON Schema | Strict mode rejects unsupported keywords as request errors, and a Pydantic bound is enforced on every answer regardless of provider behaviour |
| 10 | `/plan` produced a plan without storing it on the first slice | The endpoint proved the schema and the refusal path first; Day 11 added the tables once the answer had been reviewed |
| 11 | Plans are versioned, not overwritten | A verdict must belong to the plan it judged; re-planning must not rewrite history it already reported on |
| 11 | Cases are rows with a stored status | A result is queried and reported on, not just read whole; a JSON blob would make `passed`/`failed` impossible to filter or count |
| 11 | The model's verdict is checked against the steps that were shown | A citation is evidence only if it points at a real step; a verdict that cites nothing (or a step nobody took) is a fabricated result, not a result |
| 11 | The plan's status is derived from its cases | One source of truth: the two values cannot drift apart, and re-evaluation updates both together |
| 11 | Evaluation is allowed after the session is finished | Evidence is persisted with the step; refusing to read it once the page is closed would hide the results of every run |
| 12 | The loop reads the plan once per call | A plan that changed mid-run would make the report describe a plan that was never executed; a new plan is a new version and a new call |
| 12 | `next_case` is a signal, not a verdict | The model may only say "move on"; passed/failed/skipped stays derived from stored evidence, so the plan cannot be passed by the agent's own opinion |
| 12 | A planned case has its own step allowance | Otherwise one case that cannot be exercised, or a model that keeps retrying it, could spend the whole step budget before the cases that matter |
| 12 | Steps store the case they served | Evidence for a case is then selected by fact, not inferred from timestamps or page text, and a manually stepped run simply leaves it null |
| 13 | A spent case allowance triggers one re-plan | The plan did not fit that case, and the run's remaining cases may not fit either; revising the strategy is more useful than walking away from it |
| 13 | Re-planning appends a version instead of editing one | A verdict already belongs to the version it judged; a revision must not rewrite the history the last report described |
| 13 | A revised plan does not repeat a closed case title | A revision generated from the current page tends to restate the work already done; repeating it would spend the run's budget on the same case |
| 13 | Re-plans are capped per call, not carried between calls | A bound that lived in the session would need a column and could be spent by an earlier retry; one call, one revision is the smallest rule that still helps |
| 14 | The failure class is computed, not generated | Three fixed rules over stored steps give the same class for the same evidence; a model asked to classify could drift between runs and could be steered by page text |
| 14 | The model receives the class as a fact and returns only an explanation | Explaining evidence is a language task; naming the owner of a failure is a policy decision, so the two are separated |
| 14 | A new verdict clears the stored failure analysis | The explanation describes a verdict; once that verdict is replaced, keeping the old text would misreport the case |
| 15 | The report screen is read-only | A report shows what was decided; planning, evaluating or analysing from a view would spend model budget on a page load and blur the difference between evidence and a new claim |
| 15 | Screens are switched by state, not a router | Two screens and no deep links yet; a router would add URL surface nothing else asks for, and the Day 15 rule is to build what the screen needs |
| 16 | Bug reports are assembled from stored rows, with no model call | Day 14 already asked the model for the explanation; a report built from rows is reproducible, needs no key and cannot drift from the analysis it quotes |
| 16 | Only `application_bug` becomes a report | The other two classes describe the test or the tooling, not the site; a report is something the site's owner can act on |
| 16 | A new verdict or analysis deletes stored reports | A report quotes a verdict and an explanation; keeping it after they are replaced would misreport the case |
| 17 | Chart series are derived from rows the screen already loaded | A stats endpoint would be a second source of truth that could disagree with the table beside it; pure helpers in `lib/chart-data.ts` keep it inspectable |
| 17 | No chart animation | The values are a report, not a transition; drawing immediately also shows the chart in a background tab where animation frames are paused |
| 17 | Chart colours are theme tokens (`--chart-*`) | Dark and light themes change one token block, not the chart code, and series colours match the badges |
| 18 | Knowledge is retrieved for the plan prompt as `reference_notes`, not for every decision | A plan is where strategy is chosen; a decision payload already carries the page and the plan, and adding notes to every step would repeat the same text on each model call |
| 18 | Cosine ranking over JSON vectors in Python, no vector extension | The corpus is a few dozen notes; a brute-force score is inspectable, needs no PostgreSQL extension, and runs on SQLite in the tests |
| 18 | Each note stores its embedding model; other-model notes are skipped | Vectors from two models are not comparable, and scoring them anyway would silently rank noise |
| 18 | Seed notes are inserted lazily on first list or search | No startup hook and no key needed to boot the app; after the first call existing titles cost no embedding request |
| 18 | Retrieved titles are stored on the plan row | The report can show what grounded a plan, and a later corpus change does not rewrite what that plan actually saw |
| 18 | A plan service without a knowledge service sends `reference_notes: []` | Keeps the prompt shape fixed and lets the Day 10–17 tests run without an embedder |
| 19 | The evaluation is computed on read from stored rows, not stored as its own table | Every number is derived from the rows it describes, so it cannot drift from them, and a new endpoint needs no migration |
| 19 | Only the latest plan of each session is evaluated | Earlier versions are history; current verdicts, analyses and reports all belong to the latest version |
| 19 | Skipped cases are excluded from the pass rate | A skipped case was not exercised, so counting it as not passed would mix coverage gaps with failures |
| 19 | Consistency checks report `not_applicable` when nothing was examined | An empty database must not read as a clean bill of health |
| 19 | The failure classification check re-runs `classify_failure` over the stored evidence | The class is a code fact, so it can be recomputed; a stored class that differs proves the rows no longer agree |
| 20 | Job state is a PostgreSQL row; Redis carries only the job id | A broker restart cannot lose the answer to "did the run finish", and jobs are queried beside their session |
| 20 | One active job per session, enforced by a partial unique index | The service check gives a clean `409`; the index keeps it true under two concurrent enqueues |
| 20 | A broker failure stores a `failed` job and answers `503` | A queued row with no worker coming would look like slow progress forever; the failure is recorded where the caller polls |
| 20 | The worker calls the same `AgentLoopService` as `/run` | Queueing changes where the loop runs, not what it may do: budgets, locks and action validation stay in one place |
| 20 | Published ports bind to `127.0.0.1`; database and Redis are not published | There is no authentication yet, so the container stack must not widen the local surface |

---

## 9. Deliberately not built yet

Auth and deployment arrive on their scheduled days. Sessions, steps, plans, case results and run jobs
are persisted in PostgreSQL; nothing yet moves a session between statuses on its own.

The browser engine and its actions are reachable through `start`/`steps`/`finish`, `/decide` produces
a validated proposal, and `/run` executes decisions — in the order of the stored plan, when there is one
— until the model finishes or a limit stops it.
`/run` still lives inside one HTTP request: it cannot be streamed or cancelled mid-flight.
`POST /sessions/{id}/run-jobs` moves the same loop to a Celery worker (Day 20), but progress is not
streamed, a running job cannot be cancelled, and a job left `running` by a crashed worker is not
reaped automatically — the row stays `running` until an operator clears it. Decisions are returned in that response but not stored as their own rows, so there is
no decision history to replay or evaluate later. A plan and its case verdicts are stored and the loop
works its cases in order and revises the plan once when a case spends its allowance, but it does not
evaluate as it goes, so a stored `failed` verdict never triggers anything. Failed cases can be
classified and explained on request, and an analysed application bug becomes a stored report on
request, but nothing runs that analysis or report generation automatically after a run. Nothing collects screenshots as case evidence
yet. Navigating to a URL the *operator* supplies has a
known residual gap: DNS can change between our
resolution and Chromium's (rebinding), and a browser-level private-network block is still the missing
piece. Because runs hold an open page, a crashed worker leaves a session stuck in `running` until it is
finished explicitly — there is no reaper yet. Screenshots and the accessibility tree are not captured;
the observation is text and element labels only.

One implementation consequence: document requests are fetched with redirects disabled so every hop can be
vetted, which means document bodies are buffered rather than streamed. That is fine for inspection and
would need revisiting before any large downloadable is allowed.

The dashboard reads sessions and health; the Reports screen reads the latest plan, its steps and its
bug reports; the Evaluation screen reads the stored-result summary from `GET /evaluation`. The charts
added on Day 17 plot those same rows and add no endpoint. The evaluation runs no benchmark suite
against a known fixture site, so it measures what the stored runs show, not the agent's accuracy
against ground truth. There is no routing,
no auth and no frontend test suite — the API tests are the contract tests. The create form can only
send what `SessionCreate` accepts, and the server still decides whether the target is allowed.
Nothing on the dashboard claims a session has run: status is whatever the service stored.

The knowledge base added on Day 18 is read by planners and written by `POST /knowledge`; the
dashboard has no screen for it, and the URL policy, browser containment and model-call bounds
from section 7 are unchanged. The knowledge base is seeded from reviewed notes and operator
input only: stored page text and model output are never ingested as notes automatically.
