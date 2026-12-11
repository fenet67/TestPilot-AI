"""The agent loop — decide, perform, repeat, until something says stop.

Day 8 answered "what would the agent do next?" without doing it. This service is the
composition the run has been waiting for: ask the planner for one validated decision,
hand its action to the *same* ``SessionRunService.perform`` a scripted client uses,
and go around again. The loop adds repetition, not capability — every step still
passes the run service's status, budget, lock and validation checks, so the model
cannot do anything a manually stepped run could not.

Day 12 adds the plan. When a session has a stored plan, the loop works its cases in
order: the decision payload names the current case, and the model moves on with the
``next_case`` tool. Three things keep that from becoming a second source of truth:

* **The plan is read, never rewritten.** The loop reads the latest version at the
  start of the call and does not create or evaluate anything; case results stay
  Day 11's evidence-based verdicts.
* **``next_case`` is a signal, not a verdict.** The model says "this case is done";
  the loop records which case it was and how many steps it used, and nothing is
  marked passed or failed.
* **A case has its own step allowance** (``MAX_ACTIONS_PER_CASE``). When it runs out,
  the loop moves on without a model call, so one case that cannot be exercised cannot
  spend the whole step budget. A limit still ends the run exactly as before.

Day 13 adds one correction. When a case spends its whole allowance, the plan did not fit
that case, so the loop asks ``PlanService`` for a revised plan from the page as it is
now, and works the new version's cases. Re-planning is bounded like everything else: at
most ``MAX_REPLANS_PER_RUN`` times per call, and a case whose title a previous version
already closed is not worked twice. The re-plan is a new stored version, so the report
still says which plan each case belonged to.

After the last case the loop continues on the objective alone, so the model still
decides how the run ends — the plan guides the work, it does not decide the outcome.

Stopping is deterministic and does not depend on the model behaving:

* it called ``finish`` → the session ends with the status it chose;
* ``max_iterations`` decisions were taken → ``cancelled``;
* the step budget is spent → ``cancelled``;
* the wall-clock budget is spent → ``cancelled``;
* the model call fails → the error propagates and the session stays ``running``,
  so the client can retry the loop without losing the live page.

A failed *action* is different from a failed *model call*: the run service already
persisted the failing step, so the next decision can read the error and try another
target. The loop continues (still bounded by the step budget) instead of throwing
away a run over one bad selector.

The loop lock is separate from the run service's per-session step lock because a
loop is several steps; it stops two concurrent ``/run`` calls from interleaving their
decisions on one page.
"""

import asyncio
from collections import defaultdict
from uuid import UUID

from app.core.exceptions import (
    ActionFailedError,
    ActionTimeoutError,
    InvalidModelDecisionError,
    SessionStateError,
)
from app.llm.prompts import PlanFocus
from app.schemas.loop import (
    DEFAULT_MAX_ITERATIONS,
    AgentLoopCase,
    AgentLoopIteration,
    AgentLoopResponse,
    StopReason,
)
from app.schemas.plans import PlannedCase, SessionPlanResponse
from app.schemas.session import SessionStatus
from app.schemas.steps import SessionStepResponse
from app.services.planner import PlannerService, get_planner
from app.services.planning import PlanService, get_plan_service
from app.services.runs import SessionRunService, get_run_service

RECOVERABLE_ACTION_ERRORS = (ActionFailedError, ActionTimeoutError)

# Steps one planned case may spend before the loop moves on by itself. Small on
# purpose: a case is a short verification, and a run's step budget is shared by all
# of them.
MAX_ACTIONS_PER_CASE = 6

# How many times one call may ask for a revised plan. A re-plan is a model call and
# rewrites the remaining cases, so it must not become a way around the run's budgets.
MAX_REPLANS_PER_RUN = 1


class AgentLoopService:
    """Runs one session's decision loop to a deterministic stop."""

    def __init__(
        self,
        *,
        planner: PlannerService,
        runs: SessionRunService,
        plans: PlanService,
    ) -> None:
        self._planner = planner
        self._runs = runs
        self._plans = plans
        self._locks: defaultdict[UUID, asyncio.Lock] = defaultdict(asyncio.Lock)

    async def run(
        self, session_id: UUID, *, max_iterations: int = DEFAULT_MAX_ITERATIONS
    ) -> AgentLoopResponse:
        """Drive ``session_id`` until the model finishes or a limit stops it.

        The session must already be running; the loop deliberately does not start
        one, so opening a browser stays its own observable request.
        """
        lock = self._locks[session_id]
        if lock.locked():
            raise SessionStateError(
                f"Session '{session_id}' already has an agent loop running."
            )
        async with lock:
            return await self._run_locked(session_id, max_iterations)

    async def _run_locked(
        self, session_id: UUID, max_iterations: int
    ) -> AgentLoopResponse:
        # Read the plan once, and only read it here: a revision happens only through
        # the bounded re-plan below, because a plan that changed unnoticed would make
        # the report a lie.
        plan = self._plans.latest_plan(session_id)
        queue: list[PlannedCase] = list(plan.plan.test_cases) if plan else []
        # Titles a previous plan version already closed, so a re-plan cannot make the
        # loop repeat work it has done.
        closed_titles: set[str] = set()

        decisions: list[AgentLoopIteration] = []
        closed: list[AgentLoopCase] = []
        iterations = 0
        case_actions = 0
        replans = 0

        while True:
            # Checked before asking the model: a spent budget must not buy a
            # decision that cannot be executed.
            budget = self._runs.budget(session_id)
            if budget.steps_exhausted:
                return await self._stop(
                    session_id, plan, decisions, closed, iterations, replans, "step_budget"
                )
            if budget.deadline_exceeded:
                return await self._stop(
                    session_id,
                    plan,
                    decisions,
                    closed,
                    iterations,
                    replans,
                    "duration_budget",
                )
            if iterations >= max_iterations:
                return await self._stop(
                    session_id,
                    plan,
                    decisions,
                    closed,
                    iterations,
                    replans,
                    "max_iterations",
                )

            if queue and case_actions >= MAX_ACTIONS_PER_CASE:
                # No model call: the allowance is a deterministic bound, so it must
                # not depend on the model agreeing to move on.
                case = queue.pop(0)
                closed.append(_case_summary(case, case_actions, "step_cap", plan))
                closed_titles.add(_title_key(case.title))
                case_actions = 0
                if plan is not None and replans < MAX_REPLANS_PER_RUN:
                    # The case did not fit the plan, so the plan is the thing to
                    # revise — from the page as the run left it, not from scratch.
                    plan = await self._plans.plan(session_id)
                    queue = _remaining(plan, closed_titles)
                    replans += 1
                continue

            focus = _focus(plan, queue) if queue else None
            iteration = iterations + 1
            response = await self._planner.decide(session_id, focus=focus)
            decision = response.decision
            iterations = iteration

            if decision.kind == "next_case":
                if focus is None:
                    raise InvalidModelDecisionError(
                        "The model asked for the next case when no case was in focus."
                    )
                case = queue.pop(0)
                closed.append(_case_summary(case, case_actions, "model", plan))
                closed_titles.add(_title_key(case.title))
                case_actions = 0
                decisions.append(
                    AgentLoopIteration(iteration=iteration, decision=decision)
                )
                continue

            if decision.kind == "finish":
                if decision.status is None:
                    raise InvalidModelDecisionError(
                        "The model's 'finish' decision had no status."
                    )
                session = await self._runs.finish(
                    session_id, SessionStatus(decision.status)
                )
                decisions.append(
                    AgentLoopIteration(iteration=iteration, decision=decision)
                )
                return AgentLoopResponse(
                    session=session,
                    iterations=iterations,
                    stop_reason="finished",
                    plan_version=None if plan is None else plan.version,
                    replans=replans,
                    cases=closed,
                    decisions=decisions,
                )

            if decision.action is None:
                raise InvalidModelDecisionError(
                    "The model's 'action' decision had no action."
                )

            try:
                step = await self._runs.perform(
                    session_id,
                    decision.action,
                    case_id=None if focus is None else focus.case.case_id,
                )
            except RECOVERABLE_ACTION_ERRORS:
                # perform() records the failed step before raising, so the next
                # prompt already contains the error and the page as it remains.
                step = self._last_step(session_id)
            case_actions += 1
            decisions.append(
                AgentLoopIteration(iteration=iteration, decision=decision, step=step)
            )

    async def _stop(
        self,
        session_id: UUID,
        plan: SessionPlanResponse | None,
        decisions: list[AgentLoopIteration],
        cases: list[AgentLoopCase],
        iterations: int,
        replans: int,
        reason: StopReason,
    ) -> AgentLoopResponse:
        """Close a run a limit ended, without pretending to have a verdict."""
        session = await self._runs.finish(session_id, SessionStatus.CANCELLED)
        return AgentLoopResponse(
            session=session,
            iterations=iterations,
            stop_reason=reason,
            plan_version=None if plan is None else plan.version,
            replans=replans,
            cases=cases,
            decisions=decisions,
        )

    def _last_step(self, session_id: UUID) -> SessionStepResponse | None:
        steps = self._runs.list_steps(session_id)
        return steps[-1] if steps else None


def _focus(plan: SessionPlanResponse, queue: list[PlannedCase]) -> PlanFocus:
    """The case in front of the queue, in the shape the prompt needs."""
    case = queue[0]
    return PlanFocus(
        summary=plan.plan.summary,
        case=case,
        number=case.position + 1,
        total=len(plan.plan.test_cases),
        remaining=tuple(item.title for item in queue[1:]),
    )


def _remaining(
    plan: SessionPlanResponse, closed_titles: set[str]
) -> list[PlannedCase]:
    """The new plan's cases that no earlier version already closed."""
    return [
        case
        for case in plan.plan.test_cases
        if _title_key(case.title) not in closed_titles
    ]


def _title_key(title: str) -> str:
    """Compare case titles loosely: case and extra spacing are not a new case."""
    return " ".join(title.lower().split())


def _case_summary(
    case: PlannedCase, steps: int, closed_by: str, plan: SessionPlanResponse | None
) -> AgentLoopCase:
    return AgentLoopCase(
        case_id=case.case_id,
        position=case.position,
        title=case.title,
        steps=steps,
        closed_by=closed_by,  # type: ignore[arg-type]  # two literal values only
        # A case is only ever in a plan, so this is None only for a plan-less run,
        # where no case can be closed in the first place.
        plan_version=0 if plan is None else plan.version,
    )


_loop = AgentLoopService(
    planner=get_planner(),
    runs=get_run_service(),
    plans=get_plan_service(),
)


def get_agent_loop() -> AgentLoopService:
    """FastAPI dependency, overridable in tests."""
    return _loop
