"""Bug reports — assemble a structured report from an analysed application bug.

``POST /plan/failures`` says why each failed case failed. Only the
``application_bug`` class means the site misbehaved; the other two classes belong to
the test or the tooling and never become a report.

This service turns each analysed application bug into one report a person can read
and reproduce. Nothing here is guessed or written by a model:

* the title, the expected behaviour and the analysis come from the stored case and
  its stored explanation;
* the severity is computed from the same evidence the classifier used, with the
  case's priority as the fallback;
* the reproduction steps are the recorded actions that served the case;
* the actual behaviour quotes the observations that proved the class.

The model call already happened during the failure analysis; a report is an
assembly of stored evidence. So generation needs no API key, touches no page, and
works after the session has finished. Generating again updates the same report, and
a new evaluation deletes it, because it would explain a verdict that no longer
exists.
"""

from collections.abc import Callable
from datetime import UTC, datetime
from uuid import UUID, uuid4

from sqlalchemy import select
from sqlalchemy.orm import Session, sessionmaker

from app.core.exceptions import SessionStateError
from app.db.session import SessionFactory
from app.models.bug import BugReportRow
from app.schemas.bugs import (
    MAX_BUG_TEXT_LENGTH,
    MAX_REPRODUCTION_STEP_LENGTH,
    MAX_REPRODUCTION_STEPS,
    BugReport,
    BugSeverity,
    SessionBugReportsResponse,
)
from app.schemas.failures import FailureClass
from app.schemas.plans import PlannedCase, SessionPlanResponse
from app.schemas.session import SessionResponse
from app.schemas.steps import SessionStepResponse
from app.services.planning import PlanService, get_plan_service
from app.services.runs import SessionRunService, get_run_service
from app.services.sessions import SessionService, _as_utc, get_session_service


class BugReportService:
    """Generates and reads the bug reports of a session's latest plan."""

    def __init__(
        self,
        *,
        session_service: SessionService,
        run_service: SessionRunService,
        plan_service: PlanService,
        session_factory: sessionmaker[Session],
        now: Callable[[], datetime] | None = None,
    ) -> None:
        self._sessions = session_service
        self._runs = run_service
        self._plans = plan_service
        self._session_factory = session_factory
        self._now = now or (lambda: datetime.now(UTC))

    def generate(self, session_id: UUID) -> SessionBugReportsResponse:
        """Build a report for every analysed application bug of the latest plan."""
        session = self._sessions.get_session(session_id)
        plan = self._plans.get_plan(session_id)
        bugs = [
            case
            for case in plan.plan.test_cases
            if case.failure_class == FailureClass.APPLICATION_BUG
        ]
        if not bugs:
            raise SessionStateError(
                f"Session '{session_id}' has no analysed application bug to report; "
                "evaluate the plan and analyse its failures first."
            )

        steps = self._runs.list_steps(session_id)
        now = self._now()
        rows = [
            _build_row(session, plan, case, steps, now) for case in bugs
        ]
        self._store(rows)
        return self.get_reports(session_id)

    def get_reports(self, session_id: UUID) -> SessionBugReportsResponse:
        """The reports stored for the latest plan, in plan order."""
        self._sessions.get_session(session_id)
        plan = self._plans.get_plan(session_id)
        with self._session_factory() as db:
            rows = db.scalars(
                select(BugReportRow)
                .where(
                    BugReportRow.session_id == session_id,
                    BugReportRow.plan_id == plan.plan_id,
                )
                .order_by(BugReportRow.position)
            ).all()
        return SessionBugReportsResponse(
            session_id=session_id,
            plan_id=plan.plan_id,
            version=plan.version,
            reports=[_to_report(row) for row in rows],
        )

    def _store(self, rows: list[BugReportRow]) -> None:
        """Insert each report, or update the row that already explains its case."""
        with self._session_factory.begin() as db:
            for row in rows:
                existing = db.scalar(
                    select(BugReportRow).where(BugReportRow.case_id == row.case_id)
                )
                if existing is None:
                    db.add(row)
                    continue
                existing.title = row.title
                existing.severity = row.severity
                existing.expected_behavior = row.expected_behavior
                existing.actual_behavior = row.actual_behavior
                existing.reproduction_steps = row.reproduction_steps
                existing.evidence_step_indexes = row.evidence_step_indexes
                existing.analysis = row.analysis
                existing.created_at = row.created_at


def _build_row(
    session: SessionResponse,
    plan: SessionPlanResponse,
    case: PlannedCase,
    steps: list[SessionStepResponse],
    now: datetime,
) -> BugReportRow:
    evidence = _evidence_steps(case, steps)
    return BugReportRow(
        id=uuid4(),
        session_id=session.id,
        plan_id=plan.plan_id,
        case_id=case.case_id,
        position=case.position,
        title=case.title,
        severity=bug_severity(case, evidence),
        expected_behavior=case.expected_outcome,
        actual_behavior=describe_actual(evidence),
        reproduction_steps=_reproduction_steps(session, case, steps),
        evidence_step_indexes=[step.index for step in evidence],
        analysis=case.failure_explanation or "No explanation was stored.",
        created_at=now,
    )


def bug_severity(
    case: PlannedCase, steps: list[SessionStepResponse]
) -> BugSeverity:
    """The severity the evidence proves, falling back to the case's priority.

    A server error or an uncaught page exception is ``critical``: the site broke
    while the user was using it. Otherwise the case's own priority decides, because
    the evidence shows a defect but not how wide its impact is.
    """
    for step in steps:
        observation = step.observation
        if observation is None:
            continue
        if observation.status is not None and observation.status >= 500:
            return BugSeverity.CRITICAL
        if any(entry.source == "pageerror" for entry in observation.console_errors):
            return BugSeverity.CRITICAL

    return {
        "high": BugSeverity.HIGH,
        "medium": BugSeverity.MEDIUM,
        "low": BugSeverity.LOW,
    }[case.priority]


def describe_actual(steps: list[SessionStepResponse]) -> str:
    """Quote the observations that made a case an application bug.

    Only the technical failures are quoted: a 5xx document, a console error and a
    failed request. The text is capped so a long console message cannot fill the
    report.
    """
    lines: list[str] = []
    for step in steps:
        observation = step.observation
        if observation is None:
            continue
        if observation.status is not None and observation.status >= 500:
            lines.append(f"Step {step.index}: the page answered HTTP {observation.status}.")
        for entry in observation.console_errors[:3]:
            lines.append(f"Step {step.index}: {entry.source} error: {entry.text}")
        for failed in observation.failed_requests[:3]:
            if failed.failure:
                lines.append(
                    f"Step {step.index}: {failed.method} {failed.url} failed "
                    f"({failed.failure})."
                )
            elif failed.status is not None and failed.status >= 400:
                lines.append(
                    f"Step {step.index}: {failed.method} {failed.url} answered "
                    f"HTTP {failed.status}."
                )

    if not lines:
        lines.append("The page did not show the expected outcome.")
    return _short("\n".join(lines), MAX_BUG_TEXT_LENGTH)


def _evidence_steps(
    case: PlannedCase, steps: list[SessionStepResponse]
) -> list[SessionStepResponse]:
    """The steps the case served, plus the steps its verdict cited."""
    selected: dict[int, SessionStepResponse] = {}
    for step in steps:
        if step.case_id == case.case_id:
            selected.setdefault(step.index, step)
    by_index = {step.index: step for step in steps}
    for index in case.evidence_step_indexes:
        step = by_index.get(index)
        if step is not None:
            selected.setdefault(index, step)
    return [selected[index] for index in sorted(selected)]


def _reproduction_steps(
    session: SessionResponse,
    case: PlannedCase,
    steps: list[SessionStepResponse],
) -> list[str]:
    """The recorded actions that served the case, as plain instructions.

    The case's own steps are the shortest honest reproduction. When the run did not
    stamp any step with the case — an older run, or a case the loop never reached —
    the cited steps are used instead, so the report still points at real actions.
    """
    served = [step for step in steps if step.case_id == case.case_id]
    actions = served or [
        step for step in steps if step.index in case.evidence_step_indexes
    ]

    lines: list[str] = [f"Open {session.url}."]
    for step in actions:
        line = _action_line(step)
        if line is not None:
            lines.append(line)
        if len(lines) >= MAX_REPRODUCTION_STEPS:
            break
    return lines


def _action_line(step: SessionStepResponse) -> str | None:
    """One recorded action as a sentence, or ``None`` for the opening observation."""
    if step.action == "observe":
        return None
    if step.action == "click":
        return f"Click {step.target}." if step.target else "Click an element."
    if step.action == "fill":
        length = step.value_length
        suffix = f" ({length} characters; the value is not stored)" if length else ""
        return f"Fill {step.target or 'a field'}{suffix}."
    if step.action == "press":
        return f"Press a key on {step.target}." if step.target else "Press a key."
    return None


def _short(text: str, limit: int) -> str:
    return text if len(text) <= limit else text[: limit - 1] + "…"


def _to_report(row: BugReportRow) -> BugReport:
    return BugReport(
        id=row.id,
        session_id=row.session_id,
        plan_id=row.plan_id,
        case_id=row.case_id,
        position=row.position,
        title=row.title,
        severity=BugSeverity(row.severity),
        expected_behavior=row.expected_behavior,
        actual_behavior=row.actual_behavior,
        reproduction_steps=[
            _short(line, MAX_REPRODUCTION_STEP_LENGTH)
            for line in row.reproduction_steps
        ],
        evidence_step_indexes=list(row.evidence_step_indexes),
        analysis=row.analysis,
        created_at=_as_utc(row.created_at),
    )


_bug_service = BugReportService(
    session_service=get_session_service(),
    run_service=get_run_service(),
    plan_service=get_plan_service(),
    session_factory=SessionFactory,
)


def get_bug_service() -> BugReportService:
    """FastAPI dependency, overridable in tests."""
    return _bug_service
