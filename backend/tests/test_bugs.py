"""Tests for the Day 16 bug reports: stored evidence becomes a report.

The whole chain — plan, one step, evaluate, analyse failures — runs through the real
services and routes with one fake structured client. The report itself calls no
model: its values come from the stored case, its explanation and its steps, so the
tests assert them directly.
"""

import contextlib
import json
from collections.abc import Callable, Iterator
from datetime import UTC, datetime
from uuid import uuid4

import pytest
from fastapi.testclient import TestClient

from app.core.config import settings
from app.llm.failures import FAILURE_SCHEMA_NAME
from app.llm.plans import PLAN_SCHEMA_NAME
from app.main import app
from app.schemas.actions import ActionResult
from app.schemas.bugs import BugSeverity
from app.schemas.observation import ConsoleEntry, DomSnapshot, FailedRequest, PageObservation
from app.schemas.plans import PlannedCase
from app.schemas.steps import SessionStepResponse
from app.services.bugs import BugReportService, bug_severity, get_bug_service
from app.services.failures import FailureService, get_failure_service
from app.services.planning import PlanService, get_plan_service
from app.services.runs import SessionRunService, get_run_service
from app.services.sessions import SessionService, get_session_service

SESSIONS_URL = f"{settings.API_PREFIX}/sessions"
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
    *,
    status: int = 200,
    console_errors: tuple[ConsoleEntry, ...] = (),
    failed_requests: tuple[FailedRequest, ...] = (),
) -> PageObservation:
    return PageObservation(
        requested_url=TARGET,
        final_url=TARGET,
        status=status,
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
        failed_requests=list(failed_requests),
    )


class FakeEpisode:
    def __init__(
        self,
        *,
        status: int = 200,
        console_errors: tuple[ConsoleEntry, ...] = (),
        failed_requests: tuple[FailedRequest, ...] = (),
    ) -> None:
        self._status = status
        self._console_errors = console_errors
        self._failed_requests = failed_requests

    def _page(self) -> PageObservation:
        return _observation(
            status=self._status,
            console_errors=self._console_errors,
            failed_requests=self._failed_requests,
        )

    async def observe(self) -> PageObservation:
        return self._page()

    async def perform(self, action) -> ActionResult:
        return ActionResult(
            action=action.type,
            target=getattr(action, "target", None),
            value_length=None,
            duration_ms=5,
            observation=self._page(),
        )

    async def close(self) -> None:
        pass


class FakeEngine:
    def __init__(self, **episode_options: object) -> None:
        self._episode_options = episode_options

    async def open_episode(self, url) -> FakeEpisode:
        return FakeEpisode(**self._episode_options)  # type: ignore[arg-type]

    async def stop(self) -> None:
        pass


class FakeModels:
    """One model for the three structured calls, scripted per schema."""

    model = "fake-model"

    def __init__(self, *, verdicts: tuple[str, ...]) -> None:
        self.verdicts = list(verdicts)
        self.requests: list[dict[str, object]] = []

    async def generate_structured(
        self, *, instructions, content, schema, schema_name
    ) -> str:
        self.requests.append(
            {
                "instructions": instructions,
                "content": content,
                "schema": schema,
                "schema_name": schema_name,
            }
        )
        if schema_name == PLAN_SCHEMA_NAME:
            return json.dumps(PLAN)

        payload = json.loads(content)
        if schema_name == "test_case_evaluation":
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
                    {
                        "case_id": failure["case_id"],
                        "explanation": (
                            "The cited steps show a page exception during the search."
                        ),
                    }
                    for failure in payload["failures"]
                ]
            }
        )


@pytest.fixture
def make_bug_client(
    session_factory,
) -> Iterator[Callable[..., tuple[TestClient, FakeModels]]]:
    with contextlib.ExitStack() as stack:

        def _make(
            *,
            verdicts: tuple[str, ...] = ("skipped", "failed"),
            **episode_options: object,
        ) -> tuple[TestClient, FakeModels]:
            sessions = SessionService(session_factory)
            runs = SessionRunService(
                session_service=sessions,
                session_factory=session_factory,
                engine=FakeEngine(**episode_options),  # type: ignore[arg-type]
            )
            models = FakeModels(verdicts=verdicts)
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
            app.dependency_overrides[get_session_service] = lambda: sessions
            app.dependency_overrides[get_run_service] = lambda: runs
            app.dependency_overrides[get_plan_service] = lambda: plan_service
            app.dependency_overrides[get_failure_service] = lambda: failure_service
            app.dependency_overrides[get_bug_service] = lambda: bug_service
            client = stack.enter_context(TestClient(app))
            return client, models

        yield _make

    app.dependency_overrides.clear()


def _reported_session(client: TestClient) -> str:
    """Start, plan, click, evaluate and analyse so one bug is ready to report."""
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
    assert client.post(f"{SESSIONS_URL}/{session_id}/plan/evaluate").status_code == 200
    assert client.post(f"{SESSIONS_URL}/{session_id}/plan/failures").status_code == 200
    return session_id


def _reports(client: TestClient, session_id: str):
    return client.get(f"{SESSIONS_URL}/{session_id}/plan/bug-reports")


def test_only_the_analysed_application_bug_becomes_a_report(make_bug_client) -> None:
    client, _ = make_bug_client(
        console_errors=(ConsoleEntry(source="pageerror", text="TypeError: cart is null"),)
    )
    session_id = _reported_session(client)

    generated = client.post(f"{SESSIONS_URL}/{session_id}/plan/bug-reports")

    assert generated.status_code == 200
    body = generated.json()
    assert body["version"] == 1
    assert len(body["reports"]) == 1
    report = body["reports"][0]
    # The first case was skipped, so it has no failure and no report.
    assert report["position"] == 1
    assert report["title"] == "Search returns matches"
    assert report["severity"] == "critical"
    assert report["expected_behavior"] == PLAN["test_cases"][1]["expected_outcome"]
    assert "pageerror error: TypeError: cart is null" in report["actual_behavior"]
    assert "page exception" in report["analysis"]
    assert report["evidence_step_indexes"] == [1]
    assert report["reproduction_steps"][0] == f"Open {TARGET}."
    assert "Click text=Search." in report["reproduction_steps"]

    stored = _reports(client, session_id)
    assert stored.status_code == 200
    assert stored.json() == body


def test_generating_again_updates_the_same_report(make_bug_client) -> None:
    client, _ = make_bug_client(
        console_errors=(ConsoleEntry(source="pageerror", text="TypeError: cart is null"),)
    )
    session_id = _reported_session(client)
    first = client.post(f"{SESSIONS_URL}/{session_id}/plan/bug-reports").json()

    second = client.post(f"{SESSIONS_URL}/{session_id}/plan/bug-reports").json()

    assert len(second["reports"]) == 1
    assert second["reports"][0]["id"] == first["reports"][0]["id"]


def test_a_new_verdict_deletes_the_old_reports(make_bug_client) -> None:
    client, _ = make_bug_client(
        console_errors=(ConsoleEntry(source="pageerror", text="TypeError: cart is null"),)
    )
    session_id = _reported_session(client)
    assert client.post(f"{SESSIONS_URL}/{session_id}/plan/bug-reports").status_code == 200

    assert client.post(f"{SESSIONS_URL}/{session_id}/plan/evaluate").status_code == 200

    assert _reports(client, session_id).json()["reports"] == []


def test_a_new_analysis_deletes_the_old_reports(make_bug_client) -> None:
    client, _ = make_bug_client(
        console_errors=(ConsoleEntry(source="pageerror", text="TypeError: cart is null"),)
    )
    session_id = _reported_session(client)
    assert client.post(f"{SESSIONS_URL}/{session_id}/plan/bug-reports").status_code == 200

    assert client.post(f"{SESSIONS_URL}/{session_id}/plan/failures").status_code == 200

    assert _reports(client, session_id).json()["reports"] == []


def test_a_test_assumption_failure_is_409_and_stores_nothing(make_bug_client) -> None:
    client, _ = make_bug_client(verdicts=("failed", "failed"))
    session_id = _reported_session(client)

    response = client.post(f"{SESSIONS_URL}/{session_id}/plan/bug-reports")

    assert response.status_code == 409
    assert "no analysed application bug" in response.json()["detail"].lower()
    assert _reports(client, session_id).json()["reports"] == []


def test_reports_without_a_plan_are_404(make_bug_client) -> None:
    client, _ = make_bug_client()
    created = client.post(SESSIONS_URL, json={"url": TARGET, "objective": OBJECTIVE})
    session_id = created.json()["id"]

    assert client.post(f"{SESSIONS_URL}/{session_id}/plan/bug-reports").status_code == 404
    assert _reports(client, session_id).status_code == 404


def test_a_server_error_is_critical_whatever_the_priority() -> None:
    case = _case(priority="low")
    step = _step(status=500)

    assert bug_severity(case, [step]) == BugSeverity.CRITICAL


def test_a_console_error_is_critical_and_a_clean_run_falls_back_to_priority() -> None:
    console = _step(
        console_errors=(ConsoleEntry(source="pageerror", text="Unhandled failure"),)
    )
    clean = _step()

    assert bug_severity(_case(priority="low"), [console]) == BugSeverity.CRITICAL
    assert bug_severity(_case(priority="high"), [clean]) == BugSeverity.HIGH
    assert bug_severity(_case(priority="medium"), [clean]) == BugSeverity.MEDIUM
    assert bug_severity(_case(priority="low"), [clean]) == BugSeverity.LOW


def _case(*, priority: str) -> PlannedCase:
    return PlannedCase(
        case_id=uuid4(),
        position=0,
        title="Search returns matches",
        goal="Search the catalogue for a known product.",
        expected_outcome="The results list shows the matching product.",
        priority=priority,  # type: ignore[arg-type]
        status="failed",
        evidence_step_indexes=[1],
    )


def _step(
    *,
    status: int = 200,
    console_errors: tuple[ConsoleEntry, ...] = (),
) -> SessionStepResponse:
    return SessionStepResponse(
        index=1,
        action="click",
        target="text=Search",
        duration_ms=5,
        observation=_observation(status=status, console_errors=console_errors),
        created_at=datetime(2026, 1, 1, tzinfo=UTC),
    )
