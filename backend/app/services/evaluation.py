"""Evaluation — score the agent's stored results without inventing any number.

``GET /evaluation`` answers one question: how well did the agent do, and can the
stored results be trusted? It reads only rows the run already persisted:

* every session's **latest plan** and its case verdicts (earlier plan versions are
  history and are counted through the latest version they led to);
* the steps the browser recorded and the failure analysis stored on each case;
* the bug reports stored for that latest plan.

No model is called and no page is touched, so the summary needs no API key and works
after every session has finished. Two groups of values are computed:

* **Outcome totals** — verdict counts, pass rate (``passed / (passed + failed)``,
  skipped cases excluded because they were not exercised), failure classes, reports,
  steps and how many plans were grounded on knowledge notes.
* **Consistency checks** — four rules checked by code over the same rows:

  1. ``verdict_evidence`` — every passed or failed verdict cites at least one step
     that exists in its session.
  2. ``failure_class`` — every stored failure class equals the class
     :func:`app.services.failures.classify_failure` derives from the case's evidence
     now (cited steps plus the steps the case served).
  3. ``analysis_scope`` — a case that is not failed carries no failure class or
     explanation.
  4. ``bug_reports`` — a stored report belongs to a case of that plan that is failed
     and analysed as an ``application_bug``.

A check with nothing to examine is ``not_applicable`` rather than ``passed``, so an
empty database does not look like a clean bill of health.
"""

from collections.abc import Callable
from dataclasses import dataclass
from datetime import UTC, datetime

from app.schemas.evaluation import (
    CheckStatus,
    EvaluationCheck,
    EvaluationSummary,
    EvaluationTotals,
    SessionEvaluation,
)
from app.schemas.failures import FailureClass
from app.schemas.plans import PlanCaseStatus
from app.schemas.session import SessionResponse
from app.services.bugs import BugReportService, get_bug_service
from app.services.failures import classify_failure, select_failure_evidence
from app.services.planning import PlanService, get_plan_service
from app.services.runs import SessionRunService, get_run_service
from app.services.sessions import SessionService, get_session_service

CHECK_TITLES: dict[str, str] = {
    "verdict_evidence": "Every passed or failed verdict cites a recorded step.",
    "failure_class": "Every stored failure class matches the class its evidence proves.",
    "analysis_scope": "Only failed cases carry a failure analysis.",
    "bug_reports": "Every bug report describes an analysed application bug.",
}
CHECK_ORDER: tuple[str, ...] = tuple(CHECK_TITLES)


@dataclass
class _Counter:
    """How many items one rule examined, and how many broke it."""

    checked: int = 0
    failures: int = 0


class EvaluationService:
    """Computes outcome totals and consistency checks from stored rows."""

    def __init__(
        self,
        *,
        session_service: SessionService,
        run_service: SessionRunService,
        plan_service: PlanService,
        bug_service: BugReportService,
        now: Callable[[], datetime] | None = None,
    ) -> None:
        self._sessions = session_service
        self._runs = run_service
        self._plans = plan_service
        self._bugs = bug_service
        self._now = now or (lambda: datetime.now(UTC))

    def evaluate(self) -> EvaluationSummary:
        """Read every session's latest results and build the summary."""
        counters = {key: _Counter() for key in CHECK_ORDER}
        rows: list[SessionEvaluation] = []
        totals = {
            "sessions": 0,
            "planned_sessions": 0,
            "evaluated_plans": 0,
            "grounded_plans": 0,
            "cases": 0,
            "passed": 0,
            "failed": 0,
            "skipped": 0,
            "pending": 0,
            "application_bugs": 0,
            "test_assumptions": 0,
            "automation_errors": 0,
            "unanalysed_failures": 0,
            "bug_reports": 0,
            "steps": 0,
        }

        for session in self._sessions.list_sessions():
            row, breakdown = self._evaluate_session(session, counters)
            rows.append(row)
            totals["sessions"] += 1
            if row.plan_version is not None:
                totals["planned_sessions"] += 1
            if row.passed + row.failed + row.skipped > 0:
                totals["evaluated_plans"] += 1
            if row.knowledge_notes > 0:
                totals["grounded_plans"] += 1
            for key in (
                "cases",
                "passed",
                "failed",
                "skipped",
                "pending",
                "bug_reports",
                "steps",
            ):
                totals[key] += getattr(row, key)
            totals["unanalysed_failures"] += row.failed - row.analysed_failures
            for key in ("application_bugs", "test_assumptions", "automation_errors"):
                totals[key] += breakdown[key]

        decided = totals["passed"] + totals["failed"]
        return EvaluationSummary(
            generated_at=self._now(),
            totals=EvaluationTotals(
                **totals,
                pass_rate=None if decided == 0 else round(totals["passed"] / decided, 4),
            ),
            checks=[_to_check(key, counters[key]) for key in CHECK_ORDER],
            sessions=rows,
        )

    def _evaluate_session(
        self, session: SessionResponse, counters: dict[str, _Counter]
    ) -> tuple[SessionEvaluation, dict[str, int]]:
        steps = self._runs.list_steps(session.id)
        step_indexes = {step.index for step in steps}
        plan = self._plans.latest_plan(session.id)
        reports = [] if plan is None else self._bugs.get_reports(session.id).reports

        cases = [] if plan is None else plan.plan.test_cases
        by_case = {case.case_id: case for case in cases}
        cases_by_status = {
            status: sum(1 for case in cases if case.status == status)
            for status in (
                PlanCaseStatus.PASSED,
                PlanCaseStatus.FAILED,
                PlanCaseStatus.SKIPPED,
                PlanCaseStatus.PENDING,
            )
        }
        failures_by_class = {member: 0 for member in FailureClass}
        analysed = 0
        check_failures = 0

        def record(rule: str, broken: bool) -> None:
            nonlocal check_failures
            counters[rule].checked += 1
            if broken:
                counters[rule].failures += 1
                check_failures += 1

        for case in cases:
            if case.status in (PlanCaseStatus.PASSED, PlanCaseStatus.FAILED):
                missing = not case.evidence_step_indexes or not (
                    set(case.evidence_step_indexes) <= step_indexes
                )
                record("verdict_evidence", missing)

            if case.status == PlanCaseStatus.FAILED and case.failure_class is not None:
                analysed += 1
                failures_by_class[FailureClass(case.failure_class)] += 1
                derived = classify_failure(select_failure_evidence(case, steps))
                record("failure_class", derived != case.failure_class)

            stale = case.status != PlanCaseStatus.FAILED and (
                case.failure_class is not None or case.failure_explanation is not None
            )
            record("analysis_scope", stale)

        for report in reports:
            case = by_case.get(report.case_id)
            wrong = (
                case is None
                or case.status != PlanCaseStatus.FAILED
                or case.failure_class != FailureClass.APPLICATION_BUG
            )
            record("bug_reports", wrong)

        passed = cases_by_status[PlanCaseStatus.PASSED]
        failed = cases_by_status[PlanCaseStatus.FAILED]
        decided = passed + failed
        knowledge_notes = [] if plan is None else plan.knowledge_note_titles

        row = SessionEvaluation(
            session_id=session.id,
            url=session.url,
            objective=session.objective,
            session_status=session.status,
            plan_status=None if plan is None else plan.status,
            plan_version=None if plan is None else plan.version,
            cases=len(cases),
            passed=passed,
            failed=failed,
            skipped=cases_by_status[PlanCaseStatus.SKIPPED],
            pending=cases_by_status[PlanCaseStatus.PENDING],
            pass_rate=None if decided == 0 else round(passed / decided, 4),
            analysed_failures=analysed,
            bug_reports=len(reports),
            steps=len(steps),
            knowledge_notes=len(knowledge_notes),
            check_failures=check_failures,
        )
        breakdown = {
            "application_bugs": failures_by_class[FailureClass.APPLICATION_BUG],
            "test_assumptions": failures_by_class[FailureClass.TEST_ASSUMPTION],
            "automation_errors": failures_by_class[FailureClass.AUTOMATION_ERROR],
        }
        return row, breakdown


def _to_check(key: str, counter: _Counter) -> EvaluationCheck:
    if counter.checked == 0:
        status: CheckStatus = "not_applicable"
        detail = "Nothing to check yet."
    elif counter.failures == 0:
        status = "passed"
        plural = "s" if counter.checked != 1 else ""
        detail = f"{counter.checked} item{plural} checked; no violation."
    else:
        status = "failed"
        plural = "s" if counter.checked != 1 else ""
        detail = f"{counter.failures} of {counter.checked} item{plural} broke this rule."
    return EvaluationCheck(
        id=key,
        title=CHECK_TITLES[key],
        status=status,
        checked=counter.checked,
        failures=counter.failures,
        detail=detail,
    )


_service = EvaluationService(
    session_service=get_session_service(),
    run_service=get_run_service(),
    plan_service=get_plan_service(),
    bug_service=get_bug_service(),
)


def get_evaluation_service() -> EvaluationService:
    """FastAPI dependency, overridable in tests."""
    return _service
