"""Plan service — a stored test plan, and evidence-based case verdicts.

Day 10 produced a plan and returned it; nothing outlived the request. This service
makes the plan part of the session: ``POST /plan`` stores it as a new version, ``GET
/plan`` reads the latest one back, and ``POST /plan/evaluate`` turns recorded steps
into per-case verdicts.

Three deliberate choices:

* **A plan is versioned, not overwritten.** A verdict must belong to the exact plan it
  judged, so re-planning appends ``version + 1`` and the old version keeps its
  results.
* **Generation is refused for a session that is not running or has no observation**,
  exactly like ``/decide``: a plan for a page nobody has looked at would be guesswork
  that costs a model call. Evaluation is the opposite: it usually happens *after* the
  run has finished, because that is when the evidence exists. It needs a plan and at
  least one performed step, and it does not touch the page.
* **The model judges, this process decides.** The model may only answer
  ``passed``/``failed``/``skipped`` and may only cite steps that were in the payload.
  The parser refuses anything else, and the plan's overall status is derived from the
  stored verdicts rather than taken from the model.

Neither call performs an action, so neither can change a page or spend a step.
"""

from collections.abc import Callable
from datetime import UTC, datetime
from uuid import UUID, uuid4

from sqlalchemy import delete, func, select
from sqlalchemy.orm import Session, sessionmaker

from app.core.exceptions import (
    PlanNotFoundError,
    SessionNotRunningError,
    SessionStateError,
)
from app.db.session import SessionFactory
from app.llm.client import OpenAIResponsesClient, StructuredClient
from app.llm.evaluations import (
    EVALUATION_INSTRUCTIONS,
    EVALUATION_SCHEMA,
    EVALUATION_SCHEMA_NAME,
    EvaluationCase,
    parse_evaluation,
)
from app.llm.plans import PLAN_INSTRUCTIONS, PLAN_SCHEMA, PLAN_SCHEMA_NAME, parse_plan
from app.llm.prompts import (
    build_evaluation_input,
    build_knowledge_query,
    build_plan_input,
    select_evidence_steps,
)
from app.models.bug import BugReportRow
from app.models.plan import SessionPlan, SessionTestCase
from app.schemas.knowledge import KnowledgeNote
from app.schemas.plans import (
    PlanCaseStatus,
    PlanDetail,
    PlannedCase,
    PlanStatus,
    SessionPlanResponse,
    TestPlan,
)
from app.schemas.session import SessionStatus
from app.services.knowledge import KnowledgeService
from app.services.runs import SessionRunService, get_run_service
from app.services.sessions import SessionService, _as_utc, get_session_service


class PlanService:
    """Stores test plans, reads them back and judges their cases from evidence."""

    def __init__(
        self,
        *,
        session_service: SessionService,
        run_service: SessionRunService,
        client: StructuredClient,
        session_factory: sessionmaker[Session],
        knowledge: KnowledgeService | None = None,
        now: Callable[[], datetime] | None = None,
    ) -> None:
        self._sessions = session_service
        self._runs = run_service
        self._client = client
        self._session_factory = session_factory
        # Day 18: when present, the plan prompt receives the notes most similar to the
        # objective and the page. ``None`` keeps a plan service without retrieval.
        self._knowledge = knowledge
        self._now = now or (lambda: datetime.now(UTC))

    async def plan(self, session_id: UUID) -> SessionPlanResponse:
        """Generate a plan for a running, observed session and store it."""
        session = self._sessions.get_session(session_id)
        if session.status != SessionStatus.RUNNING:
            raise SessionNotRunningError(session_id)

        steps = self._runs.list_steps(session_id)
        if not any(step.observation is not None for step in steps):
            raise SessionStateError(
                f"Session '{session_id}' has no page observation to plan from yet."
            )

        notes: list[KnowledgeNote] = []
        if self._knowledge is not None:
            notes = await self._knowledge.search(build_knowledge_query(session, steps))

        raw = await self._client.generate_structured(
            instructions=PLAN_INSTRUCTIONS,
            content=build_plan_input(session, steps, reference_notes=notes),
            schema=PLAN_SCHEMA,
            schema_name=PLAN_SCHEMA_NAME,
        )
        parsed = parse_plan(raw)
        plan_row, case_rows = self._store_plan(
            session_id, parsed, [note.title for note in notes]
        )
        return _to_response(session_id, plan_row, case_rows)

    def get_plan(self, session_id: UUID) -> SessionPlanResponse:
        """The session's latest stored plan, with whatever verdicts it has."""
        self._sessions.get_session(session_id)
        plan_row, case_rows = self._latest_plan(session_id)
        return _to_response(session_id, plan_row, case_rows)

    def latest_plan(self, session_id: UUID) -> SessionPlanResponse | None:
        """The latest plan, or ``None`` — for callers to whom planning is optional.

        The loop uses this: a session that was never planned is a normal run, not an
        error, while ``GET /plan`` must still answer ``404`` so a client can tell the
        two apart.
        """
        self._sessions.get_session(session_id)
        try:
            plan_row, case_rows = self._latest_plan(session_id)
        except PlanNotFoundError:
            return None
        return _to_response(session_id, plan_row, case_rows)

    async def evaluate(self, session_id: UUID) -> SessionPlanResponse:
        """Judge every case of the latest plan against the recorded steps."""
        session = self._sessions.get_session(session_id)
        plan_row, case_rows = self._latest_plan(session_id)

        steps = self._runs.list_steps(session_id)
        # Step 0 is the observation; a verdict about behaviour needs an action after it.
        if not any(step.index > 0 for step in steps):
            raise SessionStateError(
                f"Session '{session_id}' has no performed steps to judge yet."
            )

        evidence_steps = select_evidence_steps(steps)
        cases = [_to_case(row) for row in case_rows]
        raw = await self._client.generate_structured(
            instructions=EVALUATION_INSTRUCTIONS,
            content=build_evaluation_input(session, cases, evidence_steps),
            schema=EVALUATION_SCHEMA,
            schema_name=EVALUATION_SCHEMA_NAME,
        )
        verdicts = parse_evaluation(
            raw,
            case_ids=[case.case_id for case in cases],
            step_indexes={step.index for step in evidence_steps},
        )
        self._store_verdicts(plan_row.id, verdicts)
        # Re-read: the verdicts and the evaluator model were written by another session.
        plan_row, case_rows = self._latest_plan(session_id)
        return _to_response(session_id, plan_row, case_rows)

    def _store_plan(
        self, session_id: UUID, plan: TestPlan, knowledge_note_titles: list[str]
    ) -> tuple[SessionPlan, list[SessionTestCase]]:
        """Append a new plan version and its cases in one transaction."""
        now = self._now()
        with self._session_factory.begin() as db:
            previous = db.scalar(
                select(func.max(SessionPlan.version)).where(
                    SessionPlan.session_id == session_id
                )
            )
            plan_row = SessionPlan(
                id=uuid4(),
                session_id=session_id,
                version=int(previous or 0) + 1,
                summary=plan.summary,
                model=self._client.model,
                evaluated_by_model=None,
                knowledge_note_titles=knowledge_note_titles or None,
                created_at=now,
            )
            db.add(plan_row)
            db.flush()

            case_rows = [
                SessionTestCase(
                    id=uuid4(),
                    plan_id=plan_row.id,
                    position=position,
                    title=case.title,
                    goal=case.goal,
                    expected_outcome=case.expected_outcome,
                    priority=case.priority,
                    status=PlanCaseStatus.PENDING,
                    evidence_step_indexes=None,
                    note=None,
                    evaluated_at=None,
                )
                for position, case in enumerate(plan.test_cases)
            ]
            db.add_all(case_rows)

        return plan_row, case_rows

    def _store_verdicts(self, plan_id: UUID, verdicts: list[EvaluationCase]) -> None:
        """Replace every case's verdict and record which model judged them."""
        now = self._now()
        by_id = {verdict.case_id: verdict for verdict in verdicts}
        with self._session_factory.begin() as db:
            rows = db.scalars(
                select(SessionTestCase).where(SessionTestCase.plan_id == plan_id)
            ).all()
            for row in rows:
                verdict = by_id[row.id]
                row.status = PlanCaseStatus(verdict.status)
                row.evidence_step_indexes = list(verdict.evidence_step_indexes)
                row.note = verdict.note
                row.evaluated_at = now
                # A new verdict makes an old failure analysis stale: it explained a
                # verdict that no longer exists.
                row.failure_class = None
                row.failure_explanation = None
                row.failure_analyzed_at = None
                row.failure_analysis_model = None
            # A bug report quotes the verdict and the explanation, so a new verdict
            # makes it stale. Drop it with the old analysis instead of leaving a
            # report that describes a result the plan no longer holds.
            db.execute(delete(BugReportRow).where(BugReportRow.plan_id == plan_id))
            plan_row = db.get(SessionPlan, plan_id)
            if plan_row is not None:
                plan_row.evaluated_by_model = self._client.model

    def _latest_plan(self, session_id: UUID) -> tuple[SessionPlan, list[SessionTestCase]]:
        with self._session_factory() as db:
            plan_row = db.scalar(
                select(SessionPlan)
                .where(SessionPlan.session_id == session_id)
                .order_by(SessionPlan.version.desc())
                .limit(1)
            )
            if plan_row is None:
                raise PlanNotFoundError(session_id)
            cases = db.scalars(
                select(SessionTestCase)
                .where(SessionTestCase.plan_id == plan_row.id)
                .order_by(SessionTestCase.position)
            ).all()
            return plan_row, list(cases)

_client = OpenAIResponsesClient()

def _plan_service_with_knowledge() -> PlanService:
    """The process-wide plan service, retrieving knowledge notes (Day 18)."""
    return PlanService(
        session_service=get_session_service(),
        run_service=get_run_service(),
        client=_client,
        session_factory=SessionFactory,
        knowledge=KnowledgeService(session_factory=SessionFactory, client=_client),
    )


_plan_service = _plan_service_with_knowledge()


def get_plan_service() -> PlanService:
    """FastAPI dependency, overridable in tests."""
    return _plan_service


def _to_response(
    session_id: UUID, plan_row: SessionPlan, case_rows: list[SessionTestCase]
) -> SessionPlanResponse:
    return SessionPlanResponse(
        session_id=session_id,
        plan_id=plan_row.id,
        version=plan_row.version,
        status=_derive_status(case_rows),
        model=plan_row.model,
        evaluated_by_model=plan_row.evaluated_by_model,
        plan=PlanDetail(
            summary=plan_row.summary,
            test_cases=[_to_case(row) for row in case_rows],
        ),
        knowledge_note_titles=list(plan_row.knowledge_note_titles or []),
        created_at=_as_utc(plan_row.created_at),
    )


def _to_case(row: SessionTestCase) -> PlannedCase:
    return PlannedCase(
        case_id=row.id,
        position=row.position,
        title=row.title,
        goal=row.goal,
        expected_outcome=row.expected_outcome,
        priority=row.priority,  # type: ignore[arg-type]  # bounded by the plan schema
        status=PlanCaseStatus(row.status),
        evidence_step_indexes=list(row.evidence_step_indexes or []),
        note=row.note,
        evaluated_at=None if row.evaluated_at is None else _as_utc(row.evaluated_at),
        failure_class=row.failure_class,
        failure_explanation=row.failure_explanation,
        failure_analyzed_at=(
            None if row.failure_analyzed_at is None else _as_utc(row.failure_analyzed_at)
        ),
    )


def _derive_status(case_rows: list[SessionTestCase]) -> PlanStatus:
    """Compute the plan's state from its cases, so the two cannot disagree.

    ``skipped`` never fails a plan: a case the run could not exercise is a gap to
    report, not a defeat. A failed case is always a failure, and a plan with any case
    still pending is at best partial.
    """
    statuses = [PlanCaseStatus(row.status) for row in case_rows]
    if not statuses:
        return PlanStatus.PENDING
    if PlanCaseStatus.FAILED in statuses:
        return PlanStatus.FAILED
    if all(status == PlanCaseStatus.PENDING for status in statuses):
        return PlanStatus.PENDING
    if PlanCaseStatus.PENDING in statuses:
        return PlanStatus.PARTIAL
    return PlanStatus.PASSED
