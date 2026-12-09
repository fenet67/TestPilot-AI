"""Tests for the Day 9 loop: decide → perform, until a deterministic stop.

The loop's job is composition plus a stopping policy, so the model is scripted and
the browser is faked. That makes every stop reachable in a millisecond: a finish, a
spent step budget, a spent deadline, an iteration cap, a recoverable action failure
and an unrecoverable model failure. The real run service and planner are used, so
the checks a scripted client also passes still apply.

The clock is injectable, so the duration test moves time rather than sleeping.
"""

import contextlib
from collections.abc import Callable, Iterator
from datetime import UTC, datetime, timedelta

import pytest
from fastapi.testclient import TestClient

from app.core.config import settings
from app.core.exceptions import ActionFailedError, LLMRequestFailedError
from app.llm.client import ToolCall
from app.main import app
from app.schemas.actions import ActionResult, FillAction
from app.schemas.observation import DomSnapshot, PageObservation
from app.services.agent_loop import AgentLoopService, get_agent_loop
from app.services.planner import PlannerService, get_planner
from app.services.planning import PlanService, get_plan_service
from app.services.runs import SessionRunService, get_run_service
from app.services.sessions import SessionService, get_session_service

SESSIONS_URL = f"{settings.API_PREFIX}/sessions"
TARGET = "https://example.com/shop"
OBJECTIVE = "A visitor can search for a product and see matching results"


def _observation(url: str) -> PageObservation:
    return PageObservation(
        requested_url=url,
        final_url=url,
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
    """A live page whose next action can be made to fail."""

    def __init__(self, url: str) -> None:
        self.url = url
        self.closed = False
        self.performed = []
        self.failures: list[Exception] = []

    async def observe(self) -> PageObservation:
        return _observation(self.url)

    async def perform(self, action):
        if self.failures:
            raise self.failures.pop(0)
        self.performed.append(action)
        return ActionResult(
            action=action.type,
            target=action.target,
            value_length=len(action.value) if isinstance(action, FillAction) else None,
            duration_ms=5,
            observation=_observation(f"{self.url}/results"),
        )

    async def close(self) -> None:
        self.closed = True


class FakeEngine:
    def __init__(self) -> None:
        self.episodes: list[FakeEpisode] = []

    async def open_episode(self, url) -> FakeEpisode:
        episode = FakeEpisode(str(url))
        self.episodes.append(episode)
        return episode

    async def stop(self) -> None:
        """The run service never stops the engine; the lifespan hook does."""


class ScriptedClient:
    """Returns tool calls in order and repeats the last one when the script runs out."""

    model = "fake-model"

    def __init__(self, *results: ToolCall | Exception) -> None:
        assert results
        self._results = list(results)
        self.requests: list[str] = []

    async def choose_tool(self, *, instructions, content, tools):
        self.requests.append(content)
        result = (
            self._results.pop(0) if len(self._results) > 1 else self._results[0]
        )
        if isinstance(result, Exception):
            raise result
        return result


class NoPlanClient:
    """The loop reads a plan's absence; these tests never create one."""

    model = "fake-model"

    async def generate_structured(self, **kwargs):
        raise AssertionError("this test never plans")


class Clock:
    def __init__(self) -> None:
        self.value = datetime.now(UTC)

    def __call__(self) -> datetime:
        return self.value


def _click(target: str = "text=Search") -> ToolCall:
    return ToolCall(name="click", arguments={"reason": "Search next", "target": target})


def _finish(status: str = "completed") -> ToolCall:
    return ToolCall(
        name="finish",
        arguments={
            "reason": "The results page verifies the objective",
            "status": status,
            "summary": "Search returned matching products.",
        },
    )


@pytest.fixture
def make_loop(
    session_factory,
) -> Iterator[
    Callable[..., tuple[TestClient, FakeEngine, ScriptedClient]]
]:
    with contextlib.ExitStack() as stack:

        def _make(
            *results: ToolCall | Exception, clock: Clock | None = None
        ) -> tuple[TestClient, FakeEngine, ScriptedClient]:
            sessions = SessionService(session_factory)
            engine = FakeEngine()
            runs = SessionRunService(
                session_service=sessions,
                session_factory=session_factory,
                engine=engine,  # type: ignore[arg-type]
                now=clock,
            )
            model = ScriptedClient(*results)
            planner = PlannerService(
                session_service=sessions,
                run_service=runs,
                client=model,  # type: ignore[arg-type]
            )
            plan_service = PlanService(
                session_service=sessions,
                run_service=runs,
                client=NoPlanClient(),  # type: ignore[arg-type]
                session_factory=session_factory,
            )
            loop = AgentLoopService(planner=planner, runs=runs, plans=plan_service)
            app.dependency_overrides[get_session_service] = lambda: sessions
            app.dependency_overrides[get_run_service] = lambda: runs
            app.dependency_overrides[get_planner] = lambda: planner
            app.dependency_overrides[get_plan_service] = lambda: plan_service
            app.dependency_overrides[get_agent_loop] = lambda: loop
            client = stack.enter_context(TestClient(app))
            return client, engine, model

        yield _make

    app.dependency_overrides.clear()


def _create(client: TestClient, **limits: int) -> str:
    body: dict[str, object] = {"url": TARGET, "objective": OBJECTIVE}
    if limits:
        body["limits"] = limits
    response = client.post(SESSIONS_URL, json=body)
    assert response.status_code == 201
    return response.json()["id"]


def _start(client: TestClient, session_id: str) -> None:
    assert client.post(f"{SESSIONS_URL}/{session_id}/start").status_code == 201


def _run(client: TestClient, session_id: str, **body: int):
    return client.post(f"{SESSIONS_URL}/{session_id}/run", json=body)


def test_the_loop_performs_decisions_until_the_model_finishes(make_loop) -> None:
    client, engine, _ = make_loop(_click(), _click("text=Add to cart"), _finish())
    session_id = _create(client)
    _start(client, session_id)

    response = _run(client, session_id)

    assert response.status_code == 200
    body = response.json()
    assert body["stop_reason"] == "finished"
    assert body["session"]["status"] == "completed"
    assert body["iterations"] == 3
    assert [entry["decision"]["kind"] for entry in body["decisions"]] == [
        "action",
        "action",
        "finish",
    ]
    assert [entry["step"]["index"] for entry in body["decisions"][:2]] == [1, 2]
    assert body["decisions"][2]["step"] is None
    assert [action.type for action in engine.episodes[0].performed] == ["click", "click"]
    assert engine.episodes[0].closed is True

    history = client.get(f"{SESSIONS_URL}/{session_id}/steps").json()
    assert [step["index"] for step in history] == [0, 1, 2]


def test_the_loop_stops_at_max_iterations_and_cancels(make_loop) -> None:
    client, engine, model = make_loop(_click())
    session_id = _create(client)
    _start(client, session_id)

    response = _run(client, session_id, max_iterations=2)

    assert response.status_code == 200
    body = response.json()
    assert body["stop_reason"] == "max_iterations"
    assert body["iterations"] == 2
    assert len(body["decisions"]) == 2
    assert body["session"]["status"] == "cancelled"
    assert len(engine.episodes[0].performed) == 2
    assert len(model.requests) == 2


def test_the_step_budget_stops_the_loop_before_another_decision(make_loop) -> None:
    client, engine, model = make_loop(_click())
    session_id = _create(client, max_steps=2)
    _start(client, session_id)  # the observation is step 0

    response = _run(client, session_id, max_iterations=5)

    assert response.status_code == 200
    body = response.json()
    assert body["stop_reason"] == "step_budget"
    assert body["iterations"] == 1
    assert body["session"]["status"] == "cancelled"
    assert len(engine.episodes[0].performed) == 1
    assert len(model.requests) == 1
    assert len(client.get(f"{SESSIONS_URL}/{session_id}/steps").json()) == 2


def test_the_deadline_stops_the_loop_without_a_model_call(make_loop) -> None:
    clock = Clock()
    client, _, model = make_loop(_click(), clock=clock)
    session_id = _create(client, max_duration_seconds=10)
    _start(client, session_id)
    clock.value += timedelta(seconds=11)

    response = _run(client, session_id)

    assert response.status_code == 200
    body = response.json()
    assert body["stop_reason"] == "duration_budget"
    assert body["iterations"] == 0
    assert body["decisions"] == []
    assert body["session"]["status"] == "cancelled"
    assert model.requests == []


def test_a_failed_action_is_recorded_and_the_loop_continues(make_loop) -> None:
    client, engine, _ = make_loop(_click("text=Missing"), _finish())
    session_id = _create(client)
    _start(client, session_id)
    engine.episodes[0].failures.append(
        ActionFailedError("'click' on 'text=Missing' could not be performed.")
    )

    response = _run(client, session_id)

    assert response.status_code == 200
    body = response.json()
    assert body["stop_reason"] == "finished"
    assert body["session"]["status"] == "completed"
    assert body["decisions"][0]["step"]["error"] is not None
    assert body["decisions"][0]["step"]["action"] == "click"

    history = client.get(f"{SESSIONS_URL}/{session_id}/steps").json()
    assert [step["index"] for step in history] == [0, 1]
    assert history[1]["error"] is not None


def test_a_failed_model_call_leaves_the_session_running_for_a_retry(make_loop) -> None:
    client, engine, _ = make_loop(LLMRequestFailedError("The model request failed."))
    session_id = _create(client)
    _start(client, session_id)

    response = _run(client, session_id)

    assert response.status_code == 502
    assert client.get(f"{SESSIONS_URL}/{session_id}").json()["status"] == "running"
    assert engine.episodes[0].closed is False


def test_the_loop_refuses_a_session_that_is_not_running(make_loop) -> None:
    client, _, model = make_loop(_click())
    session_id = _create(client)

    response = _run(client, session_id)

    assert response.status_code == 409
    assert "not running" in response.json()["detail"]
    assert model.requests == []


def test_the_loop_of_an_unknown_session_is_404(make_loop) -> None:
    client, _, _ = make_loop(_click())

    response = _run(client, "b3f1c2d4-0000-4000-8000-000000000000")

    assert response.status_code == 404


@pytest.mark.parametrize("max_iterations", [0, 51])
def test_max_iterations_is_bounded(make_loop, max_iterations: int) -> None:
    client, _, _ = make_loop(_click())
    session_id = _create(client)
    _start(client, session_id)

    response = _run(client, session_id, max_iterations=max_iterations)

    assert response.status_code == 422


def test_the_request_body_is_optional(make_loop) -> None:
    client, _, _ = make_loop(_finish())
    session_id = _create(client)
    _start(client, session_id)

    response = client.post(f"{SESSIONS_URL}/{session_id}/run")

    assert response.status_code == 200
    assert response.json()["stop_reason"] == "finished"


def test_finish_failed_marks_the_session_failed(make_loop) -> None:
    client, _, _ = make_loop(_finish("failed"))
    session_id = _create(client)
    _start(client, session_id)

    response = _run(client, session_id)

    assert response.status_code == 200
    assert response.json()["stop_reason"] == "finished"
    assert response.json()["session"]["status"] == "failed"
