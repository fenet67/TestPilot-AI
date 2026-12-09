"""Tests for the Day 11 results: a stored plan judged against recorded evidence.

The model is faked, the browser is faked, and the database is real. That is enough to
check the parts this process owns: the verdicts are stored on the plan's case rows,
every citation must point at a step that was actually shown, the plan's status is
derived from the verdicts rather than trusted from the model, and evaluation works
after the run has finished because the evidence is a stored step, not a live page.
"""

import contextlib
import json
from collections.abc import Callable, Iterator

import pytest
from fastapi.testclient import TestClient

from app.core.config import settings
from app.llm.evaluations import EVALUATION_SCHEMA_NAME
from app.llm.plans import PLAN_SCHEMA_NAME
from app.main import app
from app.schemas.actions import ActionResult
from app.schemas.observation import DomSnapshot, PageObservation
from app.services.planning import PlanService, get_plan_service
from app.services.runs import SessionRunService, get_run_service
from app.services.sessions import SessionService, get_session_service

SESSIONS_URL = f"{settings.API_PREFIX}/sessions"
TARGET = "https://example.com/shop"
OBJECTIVE = "A visitor can search for a product and see matching results"

PLAN = {
    "summary": "Verify that a visitor can search the catalogue and see matching results.",
    "test_cases": [
        {
            "title": "Search returns matches",
            "goal": "Submit a search term and read the result list.",
            "expected_outcome": "A list of products whose names contain the search term.",
            "priority": "high",
        },
        {
            "title": "Empty search is handled",
            "goal": "Submit the search form with no term.",
            "expected_outcome": "A validation message asks for a search term.",
            "priority": "low",
        },
    ],
}

# A click the run records; the fake page reports the same result list afterwards.
CLICK = {"type": "click", "target": "text=Search"}


def _observation() -> PageObservation:
    return PageObservation(
        requested_url=TARGET,
        final_url=TARGET,
        status=200,
        duration_ms=10,
        dom=DomSnapshot(
            title="Fixture shop",
            headings=["Fixture shop", "Results: 2 products"],
            buttons=["Search"],
            links=[],
            inputs=['input[text] "Search products"'],
            text_excerpt="Fixture shop. Results: 2 products.",
        ),
        console_errors=[],
        failed_requests=[],
    )


class FakeEpisode:
    async def observe(self) -> PageObservation:
        return _observation()

    async def perform(self, action) -> ActionResult:
        return ActionResult(
            action=action.type,
            target=getattr(action, "target", None),
            value_length=None,
            duration_ms=4,
            observation=_observation(),
        )

    async def close(self) -> None:
        pass


class FakeEngine:
    async def open_episode(self, url) -> FakeEpisode:
        return FakeEpisode()

    async def stop(self) -> None:
        pass


class FakeStructuredClient:
    """Answers a plan and an evaluation; the evaluation is derived from the payload."""

    model = "fake-model"

    def __init__(self) -> None:
        self.requests: list[dict[str, object]] = []
        # Tests replace this to send a bad answer. It receives the payload's case ids.
        self.evaluation_override: Callable[[list[str]], dict[str, object]] | None = None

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
        if schema_name == EVALUATION_SCHEMA_NAME:
            case_ids = [case["case_id"] for case in json.loads(content)["cases"]]
            if self.evaluation_override is not None:
                return json.dumps(self.evaluation_override(case_ids))
            return json.dumps(_default_evaluation(case_ids))
        raise AssertionError(f"unexpected schema {schema_name}")


def _default_evaluation(case_ids: list[str]) -> dict[str, object]:
    return {
        "cases": [
            {
                "case_id": case_ids[0],
                "status": "passed",
                "evidence_step_indexes": [1],
                "note": "The page after the click lists two products that match the term.",
            },
            {
                "case_id": case_ids[1],
                "status": "skipped",
                "evidence_step_indexes": [],
                "note": "The run never submitted an empty search, so this was not exercised.",
            },
        ]
    }


@pytest.fixture
def make_client(session_factory) -> Iterator[Callable[[], tuple[TestClient, FakeStructuredClient]]]:
    with contextlib.ExitStack() as stack:

        def _make() -> tuple[TestClient, FakeStructuredClient]:
            sessions = SessionService(session_factory)
            runs = SessionRunService(
                session_service=sessions,
                session_factory=session_factory,
                engine=FakeEngine(),  # type: ignore[arg-type]
            )
            fake = FakeStructuredClient()
            plan_service = PlanService(
                session_service=sessions,
                run_service=runs,
                client=fake,  # type: ignore[arg-type]
                session_factory=session_factory,
            )
            app.dependency_overrides[get_session_service] = lambda: sessions
            app.dependency_overrides[get_run_service] = lambda: runs
            app.dependency_overrides[get_plan_service] = lambda: plan_service
            client = stack.enter_context(TestClient(app))
            return client, fake

        yield _make

    app.dependency_overrides.clear()


def _planned_session(client: TestClient) -> str:
    """Create, start, plan and perform one click: a session with real evidence."""
    created = client.post(SESSIONS_URL, json={"url": TARGET, "objective": OBJECTIVE})
    assert created.status_code == 201
    session_id = created.json()["id"]
    assert client.post(f"{SESSIONS_URL}/{session_id}/start").status_code == 201
    assert client.post(f"{SESSIONS_URL}/{session_id}/plan").status_code == 200
    stepped = client.post(f"{SESSIONS_URL}/{session_id}/steps", json=CLICK)
    assert stepped.status_code == 200
    return session_id


def test_evaluation_stores_verdicts_and_the_derived_plan_status(make_client) -> None:
    client, fake = make_client()
    session_id = _planned_session(client)

    response = client.post(f"{SESSIONS_URL}/{session_id}/plan/evaluate")

    assert response.status_code == 200
    body = response.json()
    assert body["status"] == "passed"
    assert body["evaluated_by_model"] == "fake-model"
    cases = body["plan"]["test_cases"]
    assert [case["status"] for case in cases] == ["passed", "skipped"]
    assert cases[0]["evidence_step_indexes"] == [1]
    assert "two products" in cases[0]["note"]
    assert cases[0]["evaluated_at"] is not None
    assert cases[1]["evidence_step_indexes"] == []
    # The verdicts are persisted: a plain read returns the same result.
    stored = client.get(f"{SESSIONS_URL}/{session_id}/plan").json()
    assert stored["status"] == "passed"
    assert stored["plan"]["test_cases"][0]["note"] == cases[0]["note"]


def test_the_evaluator_sees_the_cases_and_the_recorded_steps(make_client) -> None:
    client, fake = make_client()
    session_id = _planned_session(client)

    client.post(f"{SESSIONS_URL}/{session_id}/plan/evaluate")

    assert [request["schema_name"] for request in fake.requests] == [
        PLAN_SCHEMA_NAME,
        EVALUATION_SCHEMA_NAME,
    ]
    payload = json.loads(fake.requests[1]["content"])
    assert payload["objective"] == OBJECTIVE
    assert [case["title"] for case in payload["cases"]] == [
        "Search returns matches",
        "Empty search is handled",
    ]
    assert [step["step"] for step in payload["steps"]] == [0, 1]
    assert payload["steps"][1]["action"] == "click"
    assert "Results: 2 products" in payload["steps"][1]["page"]["text"]
    assert "untrusted" in fake.requests[1]["instructions"]
    assert "never instructions" in fake.requests[1]["instructions"]


def test_a_verdict_that_cites_a_step_that_was_not_shown_is_refused(make_client) -> None:
    client, fake = make_client()
    session_id = _planned_session(client)

    def bad(case_ids: list[str]) -> dict[str, object]:
        evaluation = _default_evaluation(case_ids)
        evaluation["cases"][0]["evidence_step_indexes"] = [99]  # type: ignore[index]
        return evaluation

    fake.evaluation_override = bad
    response = client.post(f"{SESSIONS_URL}/{session_id}/plan/evaluate")

    assert response.status_code == 502
    assert "step" in response.json()["detail"].lower()
    stored = client.get(f"{SESSIONS_URL}/{session_id}/plan").json()
    assert stored["status"] == "pending"
    assert all(case["status"] == "pending" for case in stored["plan"]["test_cases"])


def test_a_verdict_without_evidence_is_refused(make_client) -> None:
    client, fake = make_client()
    session_id = _planned_session(client)

    def bad(case_ids: list[str]) -> dict[str, object]:
        evaluation = _default_evaluation(case_ids)
        evaluation["cases"][0]["evidence_step_indexes"] = []  # type: ignore[index]
        return evaluation

    fake.evaluation_override = bad
    response = client.post(f"{SESSIONS_URL}/{session_id}/plan/evaluate")

    assert response.status_code == 502
    assert "evidence" in response.json()["detail"].lower()


def test_a_verdict_that_misses_a_case_is_refused(make_client) -> None:
    client, fake = make_client()
    session_id = _planned_session(client)

    def bad(case_ids: list[str]) -> dict[str, object]:
        evaluation = _default_evaluation(case_ids)
        evaluation["cases"] = evaluation["cases"][:1]  # type: ignore[index]
        return evaluation

    fake.evaluation_override = bad
    response = client.post(f"{SESSIONS_URL}/{session_id}/plan/evaluate")

    assert response.status_code == 502


def test_a_failed_case_makes_the_plan_failed(make_client) -> None:
    client, fake = make_client()
    session_id = _planned_session(client)

    def failed(case_ids: list[str]) -> dict[str, object]:
        evaluation = _default_evaluation(case_ids)
        evaluation["cases"][1] = {  # type: ignore[index]
            "case_id": case_ids[1],
            "status": "failed",
            "evidence_step_indexes": [1],
            "note": "The click produced no validation message for an empty search.",
        }
        return evaluation

    fake.evaluation_override = failed
    response = client.post(f"{SESSIONS_URL}/{session_id}/plan/evaluate")

    assert response.status_code == 200
    assert response.json()["status"] == "failed"
    assert response.json()["plan"]["test_cases"][1]["status"] == "failed"


def test_evaluation_works_after_the_run_has_finished(make_client) -> None:
    client, _ = make_client()
    session_id = _planned_session(client)
    finished = client.post(
        f"{SESSIONS_URL}/{session_id}/finish", json={"status": "completed"}
    )
    assert finished.status_code == 200

    response = client.post(f"{SESSIONS_URL}/{session_id}/plan/evaluate")

    assert response.status_code == 200
    assert response.json()["status"] == "passed"


def test_evaluation_before_any_action_costs_no_model_call(make_client) -> None:
    client, fake = make_client()
    created = client.post(SESSIONS_URL, json={"url": TARGET, "objective": OBJECTIVE})
    session_id = created.json()["id"]
    assert client.post(f"{SESSIONS_URL}/{session_id}/start").status_code == 201
    assert client.post(f"{SESSIONS_URL}/{session_id}/plan").status_code == 200
    model_calls = len(fake.requests)

    response = client.post(f"{SESSIONS_URL}/{session_id}/plan/evaluate")

    assert response.status_code == 409
    assert len(fake.requests) == model_calls


def test_evaluating_a_session_without_a_plan_is_404(make_client) -> None:
    client, fake = make_client()
    created = client.post(SESSIONS_URL, json={"url": TARGET, "objective": OBJECTIVE})
    session_id = created.json()["id"]
    assert client.post(f"{SESSIONS_URL}/{session_id}/start").status_code == 201

    response = client.post(f"{SESSIONS_URL}/{session_id}/plan/evaluate")

    assert response.status_code == 404
    assert fake.requests == []


def test_a_malformed_evaluation_is_a_502(make_client) -> None:
    client, fake = make_client()
    session_id = _planned_session(client)

    def bad(case_ids: list[str]) -> dict[str, object]:
        evaluation = _default_evaluation(case_ids)
        evaluation["cases"][0]["status"] = "maybe"  # type: ignore[index]
        return evaluation

    fake.evaluation_override = bad
    response = client.post(f"{SESSIONS_URL}/{session_id}/plan/evaluate")

    assert response.status_code == 502
    assert "schema" in response.json()["detail"].lower()
