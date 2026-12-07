"""Plan service — a validated test plan, produced from stored state only.

The plan is generated the same way a decision is: read the session, read the page the
run already observed, build a bounded payload, ask the model, validate the answer.
Nothing here touches the browser, so asking for a plan can never change a page or
spend a step.

Like ``/decide``, planning is refused for a session that is not running or has no
observation: a plan for a page nobody has looked at would be guesswork, and it would
cost a model call to produce it.
"""

from uuid import UUID

from app.core.exceptions import SessionNotRunningError, SessionStateError
from app.llm.client import OpenAIResponsesClient, StructuredClient
from app.llm.plans import PLAN_INSTRUCTIONS, PLAN_SCHEMA, PLAN_SCHEMA_NAME, parse_plan
from app.llm.prompts import build_plan_input
from app.schemas.plans import SessionPlanResponse
from app.schemas.session import SessionStatus
from app.services.runs import SessionRunService, get_run_service
from app.services.sessions import SessionService, get_session_service


class PlanService:
    """Asks the model for a structured test plan, and validates it."""

    def __init__(
        self,
        *,
        session_service: SessionService,
        run_service: SessionRunService,
        client: StructuredClient,
    ) -> None:
        self._sessions = session_service
        self._runs = run_service
        self._client = client

    async def plan(self, session_id: UUID) -> SessionPlanResponse:
        """Return a validated test plan for a running, observed session."""
        session = self._sessions.get_session(session_id)
        if session.status != SessionStatus.RUNNING:
            raise SessionNotRunningError(session_id)

        steps = self._runs.list_steps(session_id)
        if not any(step.observation is not None for step in steps):
            raise SessionStateError(
                f"Session '{session_id}' has no page observation to plan from yet."
            )

        raw = await self._client.generate_structured(
            instructions=PLAN_INSTRUCTIONS,
            content=build_plan_input(session, steps),
            schema=PLAN_SCHEMA,
            schema_name=PLAN_SCHEMA_NAME,
        )
        return SessionPlanResponse(
            session_id=session_id,
            model=self._client.model,
            plan=parse_plan(raw),
        )


_client = OpenAIResponsesClient()

_plan_service = PlanService(
    session_service=get_session_service(),
    run_service=get_run_service(),
    client=_client,
)


def get_plan_service() -> PlanService:
    """FastAPI dependency, overridable in tests."""
    return _plan_service
