"""Planning service — the model's one job, behind the same guardrails as everything else.

A decision is produced from *stored state only*: the session's objective, its persisted
steps and the last page observation. The planner never drives the browser, so asking
for a decision cannot change a page, spend a step, or bypass a budget. Executing the
decision is a separate call to the run service, which re-checks the state — Day 9's
loop simply composes the two.

That separation is why the endpoint is useful on its own: it answers "what would the
agent do next, and why?" without doing it. It is also why the model can be swapped
for a fake in tests without touching a browser.
"""

from collections.abc import Callable
from datetime import UTC, datetime
from uuid import UUID

from app.core.exceptions import SessionNotRunningError, SessionStateError
from app.llm.client import DecisionClient, OpenAIResponsesClient
from app.llm.prompts import SYSTEM_INSTRUCTIONS, PlanFocus, build_decision_input
from app.llm.tools import TOOLS, parse_tool_call
from app.schemas.decisions import SessionDecisionResponse
from app.schemas.session import SessionStatus
from app.services.runs import SessionRunService, get_run_service
from app.services.sessions import SessionService, get_session_service


class PlannerService:
    """Asks the model what to do next, and validates the answer."""

    def __init__(
        self,
        *,
        session_service: SessionService,
        run_service: SessionRunService,
        client: DecisionClient,
        now: Callable[[], datetime] | None = None,
    ) -> None:
        self._sessions = session_service
        self._runs = run_service
        self._client = client
        # Injectable so tests can pin the clock the payload reports.
        self._now = now or (lambda: datetime.now(UTC))

    async def decide(
        self, session_id: UUID, *, focus: PlanFocus | None = None
    ) -> SessionDecisionResponse:
        """Return one validated decision for a running session.

        Refused with ``409`` when the session is not running: a decision without a
        live page has nothing to act on, and generating one would cost money for an
        answer that cannot be executed.

        ``focus`` is the planned case to work on. The loop supplies it, so this service
        stays a pure function of stored state and the standalone ``/decide`` endpoint
        keeps asking the plan-free question.
        """
        session = self._sessions.get_session(session_id)
        if session.status != SessionStatus.RUNNING:
            raise SessionNotRunningError(session_id)

        steps = self._runs.list_steps(session_id)
        if not any(step.observation is not None for step in steps):
            raise SessionStateError(
                f"Session '{session_id}' has no page observation to plan from yet."
            )

        content = build_decision_input(session, steps, focus=focus, now=self._now())
        call = await self._client.choose_tool(
            instructions=SYSTEM_INSTRUCTIONS,
            content=content,
            tools=TOOLS,
        )

        return SessionDecisionResponse(
            session_id=session_id,
            model=self._client.model,
            steps_considered=len(steps),
            decision=parse_tool_call(call.name, call.arguments),
        )


_client = OpenAIResponsesClient()

_planner = PlannerService(
    session_service=get_session_service(),
    run_service=get_run_service(),
    client=_client,
)


def get_planner() -> PlannerService:
    """FastAPI dependency, overridable in tests."""
    return _planner
