"""Tests for the decision layer: tool contract, prompts and the /decide endpoint.

No network, no API key and no browser: ``FakeClient`` is the seam the planner depends
on, and it records exactly what would have been sent to a model. That is enough to
test the parts this project owns — what the model is shown, and what is accepted back
— while the real client is checked only for its refusal to run unconfigured.

The fake browser episode is minimal on purpose: the planner reads stored steps, so all
it needs is one observed page to start a session with.
"""

import contextlib
import json
from collections.abc import Callable, Iterator

import pytest
from fastapi.testclient import TestClient

from app.core.config import settings
from app.core.exceptions import InvalidModelDecisionError, LLMRequestFailedError
from app.llm.client import OpenAIResponsesClient, ToolCall, loads_arguments
from app.llm.tools import TOOLS, parse_tool_call
from app.main import app
from app.schemas.actions import ActionResult, FillAction
from app.schemas.observation import DomSnapshot, PageObservation
from app.services.planner import PlannerService, get_planner
from app.services.runs import SessionRunService, get_run_service
from app.services.sessions import SessionService, get_session_service

SESSIONS_URL = f"{settings.API_PREFIX}/sessions"
TARGET = "https://example.com/shop"
OBJECTIVE = "A visitor can search for a product and see matching results"
SECRET_VALUE = "hunter2-not-a-real-password"


def _observation(title: str = "Fixture shop", url: str = TARGET) -> PageObservation:
    return PageObservation(
        requested_url=url,
        final_url=url,
        status=200,
        duration_ms=12,
        dom=DomSnapshot(
            title=title,
            headings=["Fixture shop"],
            buttons=["Search"],
            links=["Home -> /"],
            inputs=['input[text] "Search products"'],
            text_excerpt="Fixture page body",
        ),
        console_errors=[],
        failed_requests=[],
    )


class FakeEpisode:
    def __init__(self) -> None:
        self.actions = []

    async def observe(self):
        return _observation()

    async def perform(self, action):
        self.actions.append(action)
        return ActionResult(
            action=action.type,
            target=action.target,
            value_length=len(action.value) if isinstance(action, FillAction) else None,
            duration_ms=5,
            observation=_observation(url=f"{TARGET}/results"),
        )

    async def close(self) -> None:
        pass


class FakeEngine:
    async def open_episode(self, url):
        return FakeEpisode()

    async def stop(self) -> None:
        pass


class FakeClient:
    """Records the request and returns (or raises) the configured result."""

    model = "fake-model"

    def __init__(self, result: ToolCall | Exception) -> None:
        self._result = result
        self.requests: list[dict[str, object]] = []

    async def choose_tool(self, *, instructions, content, tools) -> ToolCall:
        self.requests.append(
            {"instructions": instructions, "content": content, "tools": tools}
        )
        if isinstance(self._result, Exception):
            raise self._result
        return self._result


@pytest.fixture
def make_client(session_factory) -> Iterator[Callable[..., tuple[TestClient, FakeClient]]]:
    """Build a client whose planner uses a fake model."""

    with contextlib.ExitStack() as stack:

        def _make(result: ToolCall | Exception) -> tuple[TestClient, FakeClient]:
            sessions = SessionService(session_factory)
            runs = SessionRunService(
                session_service=sessions,
                session_factory=session_factory,
                engine=FakeEngine(),  # type: ignore[arg-type]
            )
            fake = FakeClient(result)
            planner = PlannerService(
                session_service=sessions,
                run_service=runs,
                client=fake,  # type: ignore[arg-type]
            )
            app.dependency_overrides[get_session_service] = lambda: sessions
            app.dependency_overrides[get_run_service] = lambda: runs
            app.dependency_overrides[get_planner] = lambda: planner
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


def _decide(client: TestClient, session_id: str):
    return client.post(f"{SESSIONS_URL}/{session_id}/decide")


def test_decide_returns_a_validated_action(make_client) -> None:
    client, fake = make_client(
        ToolCall(
            name="click",
            arguments={"reason": "Search is the next step", "target": "text=Search"},
        )
    )
    session_id = _started_session(client)

    response = _decide(client, session_id)

    assert response.status_code == 200
    body = response.json()
    assert body["model"] == "fake-model"
    assert body["steps_considered"] == 1
    assert body["decision"]["kind"] == "action"
    assert body["decision"]["reason"] == "Search is the next step"
    assert body["decision"]["action"] == {
        "type": "click",
        "target": "text=Search",
        "timeout_ms": 5000,
    }
    assert body["decision"]["status"] is None


def test_the_model_sees_the_objective_the_page_and_a_bounded_history(make_client) -> None:
    client, fake = make_client(
        ToolCall(name="click", arguments={"reason": "r", "target": "text=Search"})
    )
    session_id = _started_session(client)
    _decide(client, session_id)

    request = fake.requests[0]
    payload = json.loads(request["content"])
    assert payload["objective"] == OBJECTIVE
    assert payload["target_url"] == TARGET
    assert payload["page"]["title"] == "Fixture shop"
    assert payload["page"]["buttons"] == ["Search"]
    assert payload["progress"]["steps_used"] == 1
    assert payload["progress"]["steps_remaining"] == 19
    assert payload["history"][0]["action"] == "observe"
    # Page text is presented as data, and the instructions say not to obey it.
    assert "untrusted page data" in request["instructions"]
    assert request["tools"] == TOOLS


def test_a_fill_never_sends_the_typed_value_to_the_model(make_client) -> None:
    client, fake = make_client(
        ToolCall(name="click", arguments={"reason": "r", "target": "text=Search"})
    )
    session_id = _started_session(client)
    filled = client.post(
        f"{SESSIONS_URL}/{session_id}/steps",
        json={"type": "fill", "target": "placeholder=Search products", "value": SECRET_VALUE},
    )
    assert filled.status_code == 200

    _decide(client, session_id)

    content = fake.requests[0]["content"]
    assert SECRET_VALUE not in content
    payload = json.loads(content)
    assert payload["history"][-1]["value_length"] == len(SECRET_VALUE)


def test_finish_ends_the_proposal_with_a_status(make_client) -> None:
    client, _ = make_client(
        ToolCall(
            name="finish",
            arguments={
                "reason": "The results page lists matches",
                "status": "completed",
                "summary": "Search returned matching products.",
            },
        )
    )
    session_id = _started_session(client)

    response = _decide(client, session_id)

    assert response.status_code == 200
    decision = response.json()["decision"]
    assert decision["kind"] == "finish"
    assert decision["status"] == "completed"
    assert decision["action"] is None
    assert decision["summary"] == "Search returned matching products."


def test_a_press_with_no_target_is_a_page_level_key(make_client) -> None:
    client, _ = make_client(
        ToolCall(name="press", arguments={"reason": "r", "key": "Enter", "target": None})
    )
    session_id = _started_session(client)

    response = _decide(client, session_id)

    assert response.status_code == 200
    assert response.json()["decision"]["action"] == {
        "type": "press",
        "key": "Enter",
        "target": None,
        "timeout_ms": 5000,
    }


def test_an_invalid_target_is_refused_before_it_reaches_a_browser(make_client) -> None:
    client, _ = make_client(
        ToolCall(
            name="click",
            arguments={"reason": "r", "target": "javascript=alert(1)"},
        )
    )
    session_id = _started_session(client)

    response = _decide(client, session_id)

    assert response.status_code == 502
    assert "invalid" in response.json()["detail"].lower()


def test_an_unknown_tool_is_refused(make_client) -> None:
    client, _ = make_client(
        ToolCall(name="run_shell", arguments={"reason": "r", "command": "rm -rf /"})
    )
    session_id = _started_session(client)

    response = _decide(client, session_id)

    assert response.status_code == 502
    assert "unknown tool" in response.json()["detail"]


def test_a_failing_model_is_a_502_not_a_crash(make_client) -> None:
    client, _ = make_client(LLMRequestFailedError("The model request failed."))
    session_id = _started_session(client)

    response = _decide(client, session_id)

    assert response.status_code == 502


def test_a_session_that_is_not_running_is_refused_without_a_model_call(make_client) -> None:
    client, fake = make_client(
        ToolCall(name="click", arguments={"reason": "r", "target": "text=Search"})
    )
    created = client.post(SESSIONS_URL, json={"url": TARGET, "objective": OBJECTIVE})
    session_id = created.json()["id"]

    response = _decide(client, session_id)

    assert response.status_code == 409
    assert fake.requests == []


def test_deciding_for_an_unknown_session_is_404(make_client) -> None:
    client, _ = make_client(
        ToolCall(name="click", arguments={"reason": "r", "target": "text=Search"})
    )

    response = client.post(
        f"{SESSIONS_URL}/b3f1c2d4-0000-4000-8000-000000000000/decide"
    )

    assert response.status_code == 404


@pytest.mark.anyio
async def test_the_openai_client_refuses_without_a_key(monkeypatch) -> None:
    monkeypatch.delenv("OPENAI_API_KEY", raising=False)
    client = OpenAIResponsesClient(api_key="")

    with pytest.raises(Exception) as caught:
        await client.choose_tool(instructions="i", content="c", tools=TOOLS)

    assert caught.value.status_code == 503


def test_tool_schemas_are_strict_and_closed() -> None:
    """A schema edit OpenAI would reject should fail here, not at runtime."""
    for tool in TOOLS:
        assert tool["strict"] is True
        parameters = tool["parameters"]
        assert parameters["additionalProperties"] is False
        assert set(parameters["required"]) == set(parameters["properties"])


def test_untooled_arguments_are_refused() -> None:
    assert loads_arguments('{"reason": "r", "target": "text=Go"}') == {
        "reason": "r",
        "target": "text=Go",
    }
    with pytest.raises(InvalidModelDecisionError):
        loads_arguments("not json")
    with pytest.raises(InvalidModelDecisionError):
        loads_arguments("[]")
    with pytest.raises(InvalidModelDecisionError):
        parse_tool_call("click", {"reason": "r"})
