"""Failure analysis — say why a failed case failed, without trusting the model with it.

``POST /plan/evaluate`` stores ``failed`` for a case. That says the objective was not
met; it does not say whether the site broke, the plan assumed too much, or the tooling
could not carry out a step. This service answers that question in two parts:

* **Classification is code.** :func:`classify_failure` reads the stored steps and
  applies three fixed rules, so the same evidence always produces the same class. The
  model does not choose it and cannot change it.
* **The explanation is the model's.** It is a short piece of prose about the cited
  steps, constrained by a strict schema, checked here and stored beside the case.

The rules, in order of precedence:

1. A step with a recorded ``error`` means the browser could not perform the action —
   ``automation_error``. The tooling failed before the site could be judged.
2. With no step error, a 5xx document, a failed request (4xx/5xx or a network failure)
   or a ``console.error``/uncaught exception means the site reported a problem —
   ``application_bug``.
3. Otherwise the run worked and the page simply did not show the expected outcome —
   ``test_assumption``. That is the honest default: no technical failure was observed.

Analysis is allowed after the session has finished, exactly like evaluation, because
it reads stored evidence and never touches the page. A second analysis overwrites the
first for the same verdict; a new evaluation clears it, because a new verdict needs a
new explanation.
"""

from collections.abc import Callable
from datetime import UTC, datetime
from uuid import UUID

from sqlalchemy import delete, select
from sqlalchemy.orm import Session, sessionmaker

from app.core.exceptions import SessionStateError
from app.db.session import SessionFactory
from app.llm.client import OpenAIResponsesClient, StructuredClient
from app.llm.failures import (
    FAILURE_INSTRUCTIONS,
    FAILURE_SCHEMA,
    FAILURE_SCHEMA_NAME,
    FailureExplanation,
    parse_failure_explanations,
)
from app.llm.prompts import build_failure_input
from app.models.bug import BugReportRow
from app.models.plan import SessionTestCase
from app.schemas.failures import (
    CaseFailure,
    FailureClass,
    SessionFailuresResponse,
)
from app.schemas.plans import PlanCaseStatus, PlannedCase
from app.schemas.steps import SessionStepResponse
from app.services.planning import PlanService, get_plan_service
from app.services.runs import SessionRunService, get_run_service
from app.services.sessions import SessionService, get_session_service

# How many of a case's steps are shown and stored as its evidence. A few steps are
# enough to explain a failure, and the cap keeps a long case from filling the prompt.
# A step the verdict cited is always kept, even when the cited steps alone exceed it.
MAX_FAILURE_EVIDENCE_STEPS = 6


class FailureService:
    """Classifies and explains the failed cases of a session's latest plan."""

    def __init__(
        self,
        *,
        session_service: SessionService,
        run_service: SessionRunService,
        plan_service: PlanService,
        client: StructuredClient,
        session_factory: sessionmaker[Session],
        now: Callable[[], datetime] | None = None,
    ) -> None:
        self._sessions = session_service
        self._runs = run_service
        self._plans = plan_service
        self._client = client
        self._session_factory = session_factory
        self._now = now or (lambda: datetime.now(UTC))

    async def analyze(self, session_id: UUID) -> SessionFailuresResponse:
        """Classify and explain every failed case of the latest plan."""
        session = self._sessions.get_session(session_id)
        plan = self._plans.get_plan(session_id)
        failed = [
            case
            for case in plan.plan.test_cases
            if case.status == PlanCaseStatus.FAILED
        ]
        if not failed:
            raise SessionStateError(
                f"Session '{session_id}' has no failed case to analyse; "
                "evaluate its plan first."
            )

        steps = self._runs.list_steps(session_id)
        steps_by_case = {
            case.case_id: select_failure_evidence(case, steps) for case in failed
        }
        classes = {
            case.case_id: classify_failure(steps_by_case[case.case_id])
            for case in failed
        }

        raw = await self._client.generate_structured(
            instructions=FAILURE_INSTRUCTIONS,
            content=build_failure_input(session, plan, failed, classes, steps_by_case),
            schema=FAILURE_SCHEMA,
            schema_name=FAILURE_SCHEMA_NAME,
        )
        explanations = parse_failure_explanations(
            raw, case_ids=[case.case_id for case in failed]
        )
        analyzed_at = self._now()
        self._store(plan.plan_id, classes, explanations, analyzed_at)
        by_id = {explanation.case_id: explanation for explanation in explanations}

        return SessionFailuresResponse(
            session_id=session_id,
            plan_id=plan.plan_id,
            version=plan.version,
            model=self._client.model,
            failures=[
                CaseFailure(
                    case_id=case.case_id,
                    position=case.position,
                    title=case.title,
                    classification=classes[case.case_id],
                    explanation=by_id[case.case_id].explanation,
                    evidence_step_indexes=[
                        step.index for step in steps_by_case[case.case_id]
                    ],
                    analyzed_at=analyzed_at,
                )
                for case in failed
            ],
        )

    def _store(
        self,
        plan_id: UUID,
        classes: dict[UUID, FailureClass],
        explanations: list[FailureExplanation],
        analyzed_at: datetime,
    ) -> None:
        """Write the class, explanation and provenance onto the case rows."""
        by_id = {explanation.case_id: explanation for explanation in explanations}
        with self._session_factory.begin() as db:
            rows = db.scalars(
                select(SessionTestCase).where(SessionTestCase.plan_id == plan_id)
            ).all()
            for row in rows:
                if row.id not in classes:
                    continue
                row.failure_class = classes[row.id]
                row.failure_explanation = by_id[row.id].explanation
                row.failure_analyzed_at = analyzed_at
                row.failure_analysis_model = self._client.model
            # A bug report quotes the explanation that was just replaced, so it has
            # to be regenerated from the new one.
            db.execute(delete(BugReportRow).where(BugReportRow.case_id.in_(classes)))


def classify_failure(steps: list[SessionStepResponse]) -> FailureClass:
    """The failure class the stored steps prove, in precedence order."""
    if any(step.error for step in steps):
        return FailureClass.AUTOMATION_ERROR

    for step in steps:
        observation = step.observation
        if observation is None:
            continue
        if observation.status is not None and observation.status >= 500:
            return FailureClass.APPLICATION_BUG
        if observation.console_errors:
            return FailureClass.APPLICATION_BUG
        for failure in observation.failed_requests:
            if failure.failure or (failure.status is not None and failure.status >= 400):
                return FailureClass.APPLICATION_BUG

    return FailureClass.TEST_ASSUMPTION


def select_failure_evidence(
    case: PlannedCase, steps: list[SessionStepResponse]
) -> list[SessionStepResponse]:
    """The steps that support a case: every cited step, then the ones it served.

    The evaluator cites steps, and the loop stamps each step with the case it served.
    Both are real evidence. A cited step is taken first and is never dropped, because
    the verdict relied on it; the remaining room up to the cap is filled from the
    steps the case served. The result is ordered by step index for reading.
    """
    by_index = {step.index: step for step in steps}
    selected: dict[int, SessionStepResponse] = {}
    for index in case.evidence_step_indexes:
        step = by_index.get(index)
        if step is not None:
            selected.setdefault(index, step)
    for step in steps:
        if len(selected) >= MAX_FAILURE_EVIDENCE_STEPS:
            break
        if step.case_id == case.case_id:
            selected.setdefault(step.index, step)
    return [selected[index] for index in sorted(selected)]


_client = OpenAIResponsesClient()

_failure_service = FailureService(
    session_service=get_session_service(),
    run_service=get_run_service(),
    plan_service=get_plan_service(),
    client=_client,
    session_factory=SessionFactory,
)


def get_failure_service() -> FailureService:
    """FastAPI dependency, overridable in tests."""
    return _failure_service
