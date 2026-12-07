"""The agent loop — decide, perform, repeat, until something says stop.

Day 8 answered "what would the agent do next?" without doing it. This service is the
composition the run has been waiting for: ask the planner for one validated decision,
hand its action to the *same* ``SessionRunService.perform`` a scripted client uses,
and go around again. The loop adds repetition, not capability — every step still
passes the run service's status, budget, lock and validation checks, so the model
cannot do anything a manually stepped run could not.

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
from app.schemas.loop import (
    DEFAULT_MAX_ITERATIONS,
    AgentLoopIteration,
    AgentLoopResponse,
    StopReason,
)
from app.schemas.session import SessionStatus
from app.schemas.steps import SessionStepResponse
from app.services.planner import PlannerService, get_planner
from app.services.runs import SessionRunService, get_run_service

RECOVERABLE_ACTION_ERRORS = (ActionFailedError, ActionTimeoutError)


class AgentLoopService:
    """Runs one session's decision loop to a deterministic stop."""

    def __init__(self, *, planner: PlannerService, runs: SessionRunService) -> None:
        self._planner = planner
        self._runs = runs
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
        decisions: list[AgentLoopIteration] = []
        iterations = 0

        while True:
            # Checked before asking the model: a spent budget must not buy a
            # decision that cannot be executed.
            budget = self._runs.budget(session_id)
            if budget.steps_exhausted:
                return await self._stop(session_id, decisions, iterations, "step_budget")
            if budget.deadline_exceeded:
                return await self._stop(
                    session_id, decisions, iterations, "duration_budget"
                )
            if iterations >= max_iterations:
                return await self._stop(
                    session_id, decisions, iterations, "max_iterations"
                )

            iteration = iterations + 1
            response = await self._planner.decide(session_id)
            decision = response.decision
            iterations = iteration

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
                    decisions=decisions,
                )

            if decision.action is None:
                raise InvalidModelDecisionError(
                    "The model's 'action' decision had no action."
                )

            try:
                step = await self._runs.perform(session_id, decision.action)
            except RECOVERABLE_ACTION_ERRORS:
                # perform() records the failed step before raising, so the next
                # prompt already contains the error and the page as it remains.
                step = self._last_step(session_id)
            decisions.append(
                AgentLoopIteration(iteration=iteration, decision=decision, step=step)
            )

    async def _stop(
        self,
        session_id: UUID,
        decisions: list[AgentLoopIteration],
        iterations: int,
        reason: StopReason,
    ) -> AgentLoopResponse:
        """Close a run a limit ended, without pretending to have a verdict."""
        session = await self._runs.finish(session_id, SessionStatus.CANCELLED)
        return AgentLoopResponse(
            session=session,
            iterations=iterations,
            stop_reason=reason,
            decisions=decisions,
        )

    def _last_step(self, session_id: UUID) -> SessionStepResponse | None:
        steps = self._runs.list_steps(session_id)
        return steps[-1] if steps else None


_loop = AgentLoopService(planner=get_planner(), runs=get_run_service())


def get_agent_loop() -> AgentLoopService:
    """FastAPI dependency, overridable in tests."""
    return _loop
