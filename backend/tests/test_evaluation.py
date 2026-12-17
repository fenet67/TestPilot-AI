"""Tests for the Day 19 evaluation summary: totals and consistency checks.

The chain — plan, step, evaluate, analyse, report — runs through the real services
and routes with the model and browser faked. The evaluation itself calls no model:
its numbers come from stored rows, so the tests assert them directly and tamper with
stored rows to prove each consistency check can fail.
"""

import contextlib
import json
from collections.abc import Callable, Iterator
from uuid import UUID

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import select

from app.core.config import settings
from app.llm.evaluations import EVALUATION_SCHEMA_NAME
from app.llm.failures import FAILURE_SCHEMA_NAME
from app.llm.plans import PLAN_SCHEMA_NAME
from app.main import app
from app.models.plan import SessionPlan, SessionTestCase
from app.schemas.actions import ActionResult
from app.schemas.observation import ConsoleEntry, DomSnapshot, PageObservation
from app.services.bugs import BugReportService, get_bug_service
from app.services.evaluation import EvaluationService, get_evaluation_service
from app.services.failures import FailureService, get_failure_service
from app.services.planning import PlanService, get_plan_service
from app.services.runs import SessionRunService, get_run_service
from app.services.sessions import SessionService, get_session_service

SESSIONS_URL = f"{settings.API_PREFIX}/sessions"
EVALUATION_URL = f"{settings.API_PREFIX}/evaluation"
TARGET = "https://example.com/shop"
OBJECTIVE = "A visitor can search for a product and see matching results"

PLAN = {
    "summary": "Verify that a search returns matching products.",
    "test_cases": [
        {
            "title": "Search form is visible",
            "goal": "Look for the search field.",
            "expected_outcome": "The page shows a search field.",
            "priority": "low",
        },
        {
            "title": "Search returns matches",
            "goal": "Search the catalogue for a known product.",
            "expected_outcome": "The results list shows the matching product.",
            "priority": "high",
        },
    ],
}


def _observation(
    *, console_errors: tuple[ConsoleEntry, ...] = ()
) -> PageObservation:
    return PageObservation(
        requested_url=TARGET,
        final_url=TARGET,
        status=200,
        duration_ms=12,
        dom=DomSnapshot(
            title="Fixture shop",
            headings=["Fixture shop"],
            buttons=["Search"],
            links=[],
            inputs=['input[text] "Search products"'],
            text_excerpt="Fixture shop. Results: 2 products.",
        ),
        console_errors=list(console_errors),
        failed_requests=[],
    )


class FakeEpisode:
    def __init__(self, console_errors: tuple[ConsoleEntry, ...]) -> None:
        self._console_errors = console_errors

    async def observe(self) -> PageObservation:
        return _observation(console_errors=self._console_errors)

    async def perform(self, action) -> ActionResult:
        return ActionResult(
            action=action.type,
            target=getattr(action, "target", None),
            value_length=None,
            duration_ms=5,
            observation=_observation(console_errors=self._console_errors),
        )

    async def close(self) -> None:
        pass


class FakeEngine:
    def __init__(self, console_errors: tuple[ConsoleEntry, ...]) -> None:
        self._console_errors = console_errors

    async def open_episode(self, url) -> FakeEpisode:
        return FakeEpisode(self._console_errors)

    async def stop(self) -> None:
        pass


class FakeModels:
    model = "fake-model"

    def __init__(self, *, verdicts: tuple[str, ...], explanation: str) -> None:
        self.verdicts = list(verdicts)
        self.explanation = explanation
        self.calls = 0

    async def generate_structured(
        self, *, instructions, content, schema, schema_name
    ) -> str:
        self.calls += 1
        if schema_name == PLAN_SCHEMA_NAME:
            return json.dumps(PLAN)
        payload = json.loads(content)
        if schema_name == EVALUATION_SCHEMA_NAME:
            return json.dumps(
                {
                    "cases": [
                        {
                            "case_id": case["case_id"],
                            "status": self.verdicts[index],
                            "evidence_step_indexes": (
                                [] if self.verdicts[index] == "skipped" else [1]
                            ),
                            "note": "The cited steps show what the page did.",
                        }
                        for index, case in enumerate(payload["cases"])
                    ]
                }
            )
        assert schema_name == FAILURE_SCHEMA_NAME
        return json.dumps(
            {
                "explanations": [
                    {"case_id": failure["case_id"], "explanation": self.explanation}
                    for failure in payload["failures"]
                ]
            }
        )


@pytest.fixture
def make_eval_client(session_factory) -> Iterator[Callable[..., tuple[TestClient, FakeModels]]]:
    with contextlib.ExitStack() as stack:

        def _make(
            *,
            verdicts: tuple[str, ...] = ("skipped", "failed"),
            explanation: str = "The cited steps show a page exception during the search.",
            console_errors: tuple[ConsoleEntry, ...] = (),
        ) -> tuple[TestClient, FakeModels]:
            sessions = SessionService(session_factory)
            runs = SessionRunService(
                session_service=sessions,
                session_factory=session_factory,
                engine=FakeEngine(console_errors),  # type: ignore[arg-type]
            )
            models = FakeModels(verdicts=verdicts, explanation=explanation)
            plan_service = PlanService(
                session_service=sessions,
                run_service=runs,
                client=models,  # type: ignore[arg-type]
                session_factory=session_factory,
            )
            failure_service = FailureService(
                session_service=sessions,
                run_service=runs,
                plan_service=plan_service,
                client=models,  # type: ignore[arg-type]
                session_factory=session_factory,
            )
            bug_service = BugReportService(
                session_service=sessions,
                run_service=runs,
                plan_service=plan_service,
                session_factory=session_factory,
            )
            evaluation_service = EvaluationService(
                session_service=sessions,
                run_service=runs,
                plan_service=plan_service,
                bug_service=bug_service,
            )
            app.dependency_overrides[get_session_service] = lambda: sessions
            app.dependency_overrides[get_run_service] = lambda: runs
            app.dependency_overrides[get_plan_service] = lambda: plan_service
            app.dependency_overrides[get_failure_service] = lambda: failure_service
            app.dependency_overrides[get_bug_service] = lambda: bug_service
            app.dependency_overrides[get_evaluation_service] = lambda: evaluation_service
            client = stack.enter_context(TestClient(app))
            return client, models

        yield _make

    app.dependency_overrides.clear()


def _planned_session(client: TestClient) -> str:
    created = client.post(SESSIONS_URL, json={"url": TARGET, "objective": OBJECTIVE})
    assert created.status_code == 201
    session_id = created.json()["id"]
    assert client.post(f"{SESSIONS_URL}/{session_id}/start").status_code == 201
    assert client.post(f"{SESSIONS_URL}/{session_id}/plan").status_code == 200
    assert (
        client.post(
            f"{SESSIONS_URL}/{session_id}/steps",
            json={"type": "click", "target": "text=Search"},
        ).status_code
        == 200
    )
    return session_id


def _reported_session(client: TestClient) -> str:
    session_id = _planned_session(client)
    assert client.post(f"{SESSIONS_URL}/{session_id}/plan/evaluate").status_code == 200
    assert client.post(f"{SESSIONS_URL}/{session_id}/plan/failures").status_code == 200
    assert client.post(f"{SESSIONS_URL}/{session_id}/plan/bug-reports").status_code == 200
    return session_id


def _check(body: dict, check_id: str) -> dict:
    return next(check for check in body["checks"] if check["id"] == check_id)


def test_an_empty_database_has_no_numbers_and_no_false_pass(make_eval_client) -> None:
    client, _ = make_eval_client()

    response = client.get(EVALUATION_URL)

    assert response.status_code == 200
    body = response.json()
    assert body["sessions"] == []
    assert body["totals"]["sessions"] == 0
    assert body["totals"]["cases"] == 0
    assert body["totals"]["pass_rate"] is None
    assert {check["id"] for check in body["checks"]} == {
        "verdict_evidence",
        "failure_class",
        "analysis_scope",
        "bug_reports",
    }
    # Nothing examined is not the same as a rule that passed.
    assert all(check["status"] == "not_applicable" for check in body["checks"])


def test_totals_and_checks_describe_a_stored_application_bug(make_eval_client) -> None:
    client, models = make_eval_client(
        console_errors=(ConsoleEntry(source="pageerror", text="TypeError: cart is null"),)
    )
    session_id = _reported_session(client)
    calls_before = models.calls

    response = client.get(EVALUATION_URL)

    assert response.status_code == 200
    body = response.json()
    # The evaluation calls no model.
    assert models.calls == calls_before
    assert body["totals"] == {
        "sessions": 1,
        "planned_sessions": 1,
        "evaluated_plans": 1,
        "grounded_plans": 0,
        "cases": 2,
        "passed": 0,
        "failed": 1,
        "skipped": 1,
        "pending": 0,
        "pass_rate": 0.0,
        "application_bugs": 1,
        "test_assumptions": 0,
        "automation_errors": 0,
        "unanalysed_failures": 0,
        "bug_reports": 1,
        "steps": 2,
    }
    row = body["sessions"][0]
    assert row["session_id"] == session_id
    assert row["plan_status"] == "failed"
    assert row["plan_version"] == 1
    assert row["analysed_failures"] == 1
    assert row["bug_reports"] == 1
    assert row["steps"] == 2
    assert row["check_failures"] == 0
    assert _check(body, "verdict_evidence")["status"] == "passed"
    assert _check(body, "verdict_evidence")["checked"] == 1  # only the failed verdict
    assert _check(body, "failure_class")["checked"] == 1
    assert _check(body, "analysis_scope")["checked"] == 2
    assert _check(body, "bug_reports")["status"] == "passed"
    assert _check(body, "bug_reports")["failures"] == 0


def test_skipped_cases_are_not_counted_against_the_pass_rate(make_eval_client) -> None:
    client, _ = make_eval_client(verdicts=("passed", "skipped"))
    session_id = _planned_session(client)
    assert client.post(f"{SESSIONS_URL}/{session_id}/plan/evaluate").status_code == 200

    body = client.get(EVALUATION_URL).json()

    assert body["totals"]["passed"] == 1
    assert body["totals"]["skipped"] == 1
    assert body["totals"]["pass_rate"] == 1.0
    assert body["totals"]["evaluated_plans"] == 1
    assert body["sessions"][0]["pass_rate"] == 1.0


def test_a_plan_that_was_never_evaluated_has_no_pass_rate(make_eval_client) -> None:
    client, _ = make_eval_client()
    _planned_session(client)

    body = client.get(EVALUATION_URL).json()

    assert body["totals"]["planned_sessions"] == 1
    assert body["totals"]["evaluated_plans"] == 0
    assert body["totals"]["pending"] == 2
    assert body["totals"]["pass_rate"] is None
    assert body["sessions"][0]["plan_status"] == "pending"
    assert _check(body, "verdict_evidence")["status"] == "not_applicable"


def test_only_the_latest_plan_version_is_evaluated(make_eval_client) -> None:
    client, _ = make_eval_client(verdicts=("passed", "passed"))
    session_id = _planned_session(client)
    assert client.post(f"{SESSIONS_URL}/{session_id}/plan/evaluate").status_code == 200
    assert client.post(f"{SESSIONS_URL}/{session_id}/plan").status_code == 200

    body = client.get(EVALUATION_URL).json()

    assert body["sessions"][0]["plan_version"] == 2
    assert body["sessions"][0]["passed"] == 0
    assert body["sessions"][0]["pending"] == 2
    assert body["totals"]["passed"] == 0
    assert body["totals"]["pass_rate"] is None


def test_a_verdict_that_cites_a_missing_step_fails_the_evidence_check(
    make_eval_client, session_factory
) -> None:
    client, _ = make_eval_client(verdicts=("passed", "skipped"))
    session_id = _planned_session(client)
    assert client.post(f"{SESSIONS_URL}/{session_id}/plan/evaluate").status_code == 200
    with session_factory.begin() as db:
        plan = db.scalar(select(SessionPlan).where(SessionPlan.session_id == UUID(session_id)))
        case = db.scalar(
            select(SessionTestCase).where(
                SessionTestCase.plan_id == plan.id, SessionTestCase.position == 0
            )
        )
        case.evidence_step_indexes = [99]

    body = client.get(EVALUATION_URL).json()

    check = _check(body, "verdict_evidence")
    assert check["status"] == "failed"
    assert check["checked"] == 1
    assert check["failures"] == 1
    assert body["sessions"][0]["check_failures"] == 1


def test_a_stored_failure_class_that_contradicts_the_evidence_fails(
    make_eval_client, session_factory
) -> None:
    client, _ = make_eval_client(
        verdicts=("skipped", "failed"),
        explanation="The page did not show the expected result.",
    )
    session_id = _planned_session(client)
    assert client.post(f"{SESSIONS_URL}/{session_id}/plan/evaluate").status_code == 200
    assert client.post(f"{SESSIONS_URL}/{session_id}/plan/failures").status_code == 200
    with session_factory.begin() as db:
        plan = db.scalar(select(SessionPlan).where(SessionPlan.session_id == UUID(session_id)))
        case = db.scalar(
            select(SessionTestCase).where(
                SessionTestCase.plan_id == plan.id, SessionTestCase.position == 1
            )
        )
        # The fake page was clean, so the evidence proves test_assumption.
        case.failure_class = "application_bug"

    body = client.get(EVALUATION_URL).json()

    check = _check(body, "failure_class")
    assert check["status"] == "failed"
    assert check["checked"] == 1
    assert check["failures"] == 1


def test_an_analysis_left_on_a_non_failed_case_fails_the_scope_check(
    make_eval_client, session_factory
) -> None:
    client, _ = make_eval_client(verdicts=("passed", "skipped"))
    session_id = _planned_session(client)
    assert client.post(f"{SESSIONS_URL}/{session_id}/plan/evaluate").status_code == 200
    with session_factory.begin() as db:
        plan = db.scalar(select(SessionPlan).where(SessionPlan.session_id == UUID(session_id)))
        case = db.scalar(
            select(SessionTestCase).where(
                SessionTestCase.plan_id == plan.id, SessionTestCase.position == 0
            )
        )
        case.failure_explanation = "An explanation that no longer describes a failure."

    body = client.get(EVALUATION_URL).json()

    check = _check(body, "analysis_scope")
    assert check["status"] == "failed"
    assert check["checked"] == 2
    assert check["failures"] == 1


def test_a_report_whose_case_is_no_longer_an_analysed_bug_fails_the_report_check(
    make_eval_client, session_factory
) -> None:
    client, _ = make_eval_client(
        console_errors=(ConsoleEntry(source="pageerror", text="TypeError: cart is null"),)
    )
    session_id = _reported_session(client)
    with session_factory.begin() as db:
        plan = db.scalar(select(SessionPlan).where(SessionPlan.session_id == UUID(session_id)))
        case = db.scalar(
            select(SessionTestCase).where(
                SessionTestCase.plan_id == plan.id, SessionTestCase.position == 1
            )
        )
        case.status = "passed"

    body = client.get(EVALUATION_URL).json()

    check = _check(body, "bug_reports")
    assert check["status"] == "failed"
    assert check["checked"] == 1
    assert check["failures"] == 1


def test_every_session_gets_one_row_newest_first(make_eval_client) -> None:
    client, _ = make_eval_client(verdicts=("passed", "skipped"))
    first = _planned_session(client)
    second = _planned_session(client)

    body = client.get(EVALUATION_URL).json()

    assert [row["session_id"] for row in body["sessions"]] == [second, first]
    assert body["totals"]["sessions"] == 2
    assert body["totals"]["cases"] == 4
