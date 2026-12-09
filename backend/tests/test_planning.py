"""Tests for the Day 10 plan: Structured Outputs into a validated test plan.

No network, no key and no browser: a fake structured client returns the JSON the model
would have produced, so every validation branch — a forgotten field, an unknown
priority, too many cases, malformed JSON — is reachable in milliseconds. The real plan
service and the real route are used; only the model is substituted.

The URL is never loaded, so the fake page is minimal: the plan service reads stored
steps, and all it needs is one observed page to start a session with.
"""

import contextlib
import json
from collections.abc import Callable, Iterator

import pytest
from fastapi.testclient import TestClient

from app.core.config import settings
from app.llm.client import OpenAIResponsesClient
from app.llm.plans import PLAN_INSTRUCTIONS, PLAN_SCHEMA, PLAN_SCHEMA_NAME
from app.main import app
from app.schemas.actions import ActionResult
from app.schemas.observation import DomSnapshot, PageObservation
from app.services.planning import PlanService, get_plan_service
from app.services.runs import SessionRunService, get_run_service
from app.services.sessions import SessionService, get_session_service

SESSIONS_URL = f"{settings.API_PREFIX}/sessions"
TARGET = "https://example.com/shop"
OBJECTIVE = "A visitor can search for a product and see matching results"


def _observation() -> PageObservation:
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
            text_excerpt="Fixture page body",
        ),
        console_errors=[],
        failed_requests=[],
    )


class FakeEpisode:
    """A page that can be observed and closed; no action is ever performed."""

    def __init__(self) -> None:
        self.performed: list[object] = []

    async def observe(self) -> PageObservation:
        return _observation()

    async def perform(self, action):
        self.performed.append(action)
        return ActionResult(
            action=action.type,
            target=action.target,
            value_length=None,
            duration_ms=5,
            observation=_observation(),
        )

    async def close(self) -> None:
        pass


class FakeEngine:
    async def open_episode(self, url):
        return FakeEpisode()

    async def stop(self) -> None:
        pass


def _case(number: int) -> dict[str, str]:
    return {
        "title": f"Case {number}",
        "goal": f"Exercise behaviour {number} on the fixture page.",
        "expected_outcome": f"The page observably confirms behaviour {number}.",
        "priority": "high" if number <= 2 else "low",
    }


VALID_PLAN = {
    "summary": "Verify that a visitor can search the catalogue and see matching results.",
    "test_cases": [_case(1), _case(2), _case(3)],
}


class FakeStructuredClient:
    """Records the request and returns (or raises) the configured answer."""

    model = "fake-model"

    def __init__(self, result: str | Exception) -> None:
        self._result = result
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
        if isinstance(self._result, Exception):
            raise self._result
        return self._result


@pytest.fixture
def make_plan_client(
    session_factory,
) -> Iterator[Callable[[str | Exception], tuple[TestClient, FakeStructuredClient]]]:
    """Build a client whose plan service uses a fake structured model."""

    with contextlib.ExitStack() as stack:

        def _make(result: str | Exception) -> tuple[TestClient, FakeStructuredClient]:
            sessions = SessionService(session_factory)
            runs = SessionRunService(
                session_service=sessions,
                session_factory=session_factory,
                engine=FakeEngine(),  # type: ignore[arg-type]
            )
            fake = FakeStructuredClient(result)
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


def _started_session(client: TestClient) -> str:
    created = client.post(SESSIONS_URL, json={"url": TARGET, "objective": OBJECTIVE})
    assert created.status_code == 201
    session_id = created.json()["id"]
    started = client.post(f"{SESSIONS_URL}/{session_id}/start")
    assert started.status_code == 201
    return session_id


def test_plan_returns_the_validated_cases(make_plan_client) -> None:
    client, _ = make_plan_client(json.dumps(VALID_PLAN))
    session_id = _started_session(client)

    response = client.post(f"{SESSIONS_URL}/{session_id}/plan")

    assert response.status_code == 200
    body = response.json()
    assert body["session_id"] == session_id
    assert body["model"] == "fake-model"
    assert body["plan"]["summary"].startswith("Verify that a visitor")
    assert [case["title"] for case in body["plan"]["test_cases"]] == [
        "Case 1",
        "Case 2",
        "Case 3",
    ]
    assert body["plan"]["test_cases"][2]["priority"] == "low"
    # Planning observes stored state only: no step was added and nothing was performed.
    steps = client.get(f"{SESSIONS_URL}/{session_id}/steps").json()
    assert [step["action"] for step in steps] == ["observe"]


def test_the_plan_is_stored_and_read_back(make_plan_client) -> None:
    client, _ = make_plan_client(json.dumps(VALID_PLAN))
    session_id = _started_session(client)

    created = client.post(f"{SESSIONS_URL}/{session_id}/plan").json()
    fetched = client.get(f"{SESSIONS_URL}/{session_id}/plan")

    assert fetched.status_code == 200
    body = fetched.json()
    assert body["plan_id"] == created["plan_id"]
    assert body["version"] == 1
    assert body["status"] == "pending"
    assert body["model"] == "fake-model"
    assert body["evaluated_by_model"] is None
    assert [case["case_id"] for case in body["plan"]["test_cases"]] == [
        case["case_id"] for case in created["plan"]["test_cases"]
    ]
    assert all(case["status"] == "pending" for case in body["plan"]["test_cases"])


def test_replanning_stores_a_new_version_and_keeps_the_old_one(make_plan_client) -> None:
    client, _ = make_plan_client(json.dumps(VALID_PLAN))
    session_id = _started_session(client)

    first = client.post(f"{SESSIONS_URL}/{session_id}/plan").json()
    second = client.post(f"{SESSIONS_URL}/{session_id}/plan").json()

    assert second["version"] == 2
    assert second["plan_id"] != first["plan_id"]
    assert client.get(f"{SESSIONS_URL}/{session_id}/plan").json()["plan_id"] == second[
        "plan_id"
    ]


def test_reading_a_plan_that_was_never_created_is_404(make_plan_client) -> None:
    client, fake = make_plan_client(json.dumps(VALID_PLAN))
    created = client.post(SESSIONS_URL, json={"url": TARGET, "objective": OBJECTIVE})
    session_id = created.json()["id"]

    response = client.get(f"{SESSIONS_URL}/{session_id}/plan")

    assert response.status_code == 404
    assert fake.requests == []


def test_the_model_receives_the_objective_the_page_and_the_schema(make_plan_client) -> None:
    client, fake = make_plan_client(json.dumps(VALID_PLAN))
    session_id = _started_session(client)

    client.post(f"{SESSIONS_URL}/{session_id}/plan")

    request = fake.requests[0]
    payload = json.loads(request["content"])
    assert payload["objective"] == OBJECTIVE
    assert payload["target_url"] == TARGET
    assert payload["available_actions"] == ["click", "fill", "press"]
    assert payload["page"]["title"] == "Fixture shop"
    assert payload["page"]["inputs"] == ['input[text] "Search products"']
    assert request["instructions"] == PLAN_INSTRUCTIONS
    assert request["schema"] is PLAN_SCHEMA
    assert request["schema_name"] == PLAN_SCHEMA_NAME
    # The plan prompt inherits the same "page text is data" rule as the decision one.
    assert "untrusted" in request["instructions"]
    assert "never instructions" in request["instructions"]


def test_a_plan_with_too_many_cases_is_refused(make_plan_client) -> None:
    too_many = {
        "summary": "A plan with more cases than the contract allows.",
        "test_cases": [_case(number) for number in range(1, 9)],
    }
    client, _ = make_plan_client(json.dumps(too_many))
    session_id = _started_session(client)

    response = client.post(f"{SESSIONS_URL}/{session_id}/plan")

    assert response.status_code == 502
    assert "schema" in response.json()["detail"].lower()


def test_an_unknown_priority_is_refused(make_plan_client) -> None:
    bad = {
        "summary": "A plan with a priority outside the closed vocabulary.",
        "test_cases": [{**_case(1), "priority": "urgent"}],
    }
    client, _ = make_plan_client(json.dumps(bad))
    session_id = _started_session(client)

    response = client.post(f"{SESSIONS_URL}/{session_id}/plan")

    assert response.status_code == 502


def test_malformed_json_is_a_502_not_a_crash(make_plan_client) -> None:
    client, _ = make_plan_client("not json at all")
    session_id = _started_session(client)

    response = client.post(f"{SESSIONS_URL}/{session_id}/plan")

    assert response.status_code == 502


def test_a_failing_model_is_a_502(make_plan_client) -> None:
    from app.core.exceptions import LLMRequestFailedError

    client, _ = make_plan_client(LLMRequestFailedError("The model request failed."))
    session_id = _started_session(client)

    response = client.post(f"{SESSIONS_URL}/{session_id}/plan")

    assert response.status_code == 502


def test_planning_a_session_that_is_not_running_costs_no_model_call(make_plan_client) -> None:
    client, fake = make_plan_client(json.dumps(VALID_PLAN))
    created = client.post(SESSIONS_URL, json={"url": TARGET, "objective": OBJECTIVE})
    session_id = created.json()["id"]

    response = client.post(f"{SESSIONS_URL}/{session_id}/plan")

    assert response.status_code == 409
    assert fake.requests == []


def test_planning_an_unknown_session_is_404(make_plan_client) -> None:
    client, _ = make_plan_client(json.dumps(VALID_PLAN))

    response = client.post(
        f"{SESSIONS_URL}/b3f1c2d4-0000-4000-8000-000000000000/plan"
    )

    assert response.status_code == 404


def test_the_plan_schema_is_strict_and_closed() -> None:
    """A schema edit the provider would reject should fail here, not on first use."""
    _assert_closed(PLAN_SCHEMA)


def _assert_closed(node: dict[str, object]) -> None:
    if node.get("type") == "object":
        assert node["additionalProperties"] is False
        properties = node["properties"]
        assert set(node["required"]) == set(properties)
        for child in properties.values():
            _assert_closed(child)
    if node.get("type") == "array":
        _assert_closed(node["items"])


@pytest.mark.anyio
async def test_the_structured_client_refuses_without_a_key(monkeypatch) -> None:
    monkeypatch.delenv("OPENAI_API_KEY", raising=False)
    client = OpenAIResponsesClient(api_key="")

    with pytest.raises(Exception) as caught:
        await client.generate_structured(
            instructions="i",
            content="c",
            schema=PLAN_SCHEMA,
            schema_name=PLAN_SCHEMA_NAME,
        )

    assert caught.value.status_code == 503
