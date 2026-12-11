"""Tests for the Day 12 loop: follow the stored plan, one case at a time.

The model is scripted and the browser is faked, so the parts this process owns are
what the tests check: the loop reads the latest stored plan version, names the current
case in the decision payload, records which case each step served, moves on when the
model calls ``next_case``, and takes a case away on its own when that case has spent
its step allowance.

Like Day 9, the real planner, run service and plan service are used; only the two model
clients are substituted. That keeps the pass-through checks — session state, budgets,
step validation — in the path under test.
"""

import contextlib
import json
from collections.abc import Callable, Iterator

import pytest
from fastapi.testclient import TestClient

from app.core.config import settings
from app.llm.client import ToolCall
from app.llm.plans import PLAN_SCHEMA_NAME
from app.main import app
from app.schemas.actions import ActionResult, FillAction
from app.schemas.observation import DomSnapshot, PageObservation
from app.services.agent_loop import (
    MAX_ACTIONS_PER_CASE,
    AgentLoopService,
    get_agent_loop,
)
from app.services.planner import PlannerService, get_planner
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
        duration_ms=10,
        dom=DomSnapshot(
            title="Fixture shop",
            headings=["Fixture shop"],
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
            value_length=len(action.value) if isinstance(action, FillAction) else None,
            duration_ms=4,
            observation=_observation(),
        )

    async def close(self) -> None:
        pass


class FakeEngine:
    def __init__(self) -> None:
        self.episodes: list[FakeEpisode] = []

    async def open_episode(self, url) -> FakeEpisode:
        episode = FakeEpisode()
        self.episodes.append(episode)
        return episode

    async def stop(self) -> None:
        pass


class ScriptedClient:
    """Returns tool calls in order, repeating the last one when the script runs out."""

    model = "fake-model"

    def __init__(self, *results: ToolCall) -> None:
        assert results
        self._results = list(results)
        self.requests: list[str] = []

    async def choose_tool(self, *, instructions, content, tools):
        self.requests.append(content)
        result = self._results.pop(0) if len(self._results) > 1 else self._results[0]
        return result

    def plan_payload(self, number: int) -> dict[str, object]:
        """The plan section of the ``number``-th decision request."""
        return json.loads(self.requests[number])["plan"]


class FakePlanClient:
    """Returns one queued plan per request, so a test can plan twice."""

    model = "fake-model"

    def __init__(self, *plans: dict[str, object]) -> None:
        self._plans = list(plans)
        self.requests: list[dict[str, object]] = []

    async def generate_structured(
        self, *, instructions, content, schema, schema_name
    ) -> str:
        self.requests.append({"content": content, "schema_name": schema_name})
        assert schema_name == PLAN_SCHEMA_NAME
        return json.dumps(self._plans.pop(0))


def _plan(*titles: str, summary: str = "Work the plan's cases in order."):
    return {
        "summary": summary,
        "test_cases": [
            {
                "title": title,
                "goal": f"Exercise '{title}' on the fixture page.",
                "expected_outcome": f"The page observably confirms '{title}'.",
                "priority": "high" if position == 0 else "low",
            }
            for position, title in enumerate(titles)
        ],
    }


def _click(target: str = "text=Search") -> ToolCall:
    return ToolCall(name="click", arguments={"reason": "Search next", "target": target})


def _next_case() -> ToolCall:
    return ToolCall(
        name="next_case", arguments={"reason": "This case is verified"}
    )


def _finish(status: str = "completed") -> ToolCall:
    return ToolCall(
        name="finish",
        arguments={
            "reason": "The page verifies the objective",
            "status": status,
            "summary": "Search returned matching products.",
        },
    )


@pytest.fixture
def make_loop(
    session_factory,
) -> Iterator[Callable[..., tuple[TestClient, ScriptedClient, FakePlanClient]]]:
    with contextlib.ExitStack() as stack:

        def _make(
            *results: ToolCall, plans: tuple[dict[str, object], ...] = (_plan("Only case"),)
        ) -> tuple[TestClient, ScriptedClient, FakePlanClient]:
            sessions = SessionService(session_factory)
            engine = FakeEngine()
            runs = SessionRunService(
                session_service=sessions,
                session_factory=session_factory,
                engine=engine,  # type: ignore[arg-type]
            )
            model = ScriptedClient(*results)
            planner = PlannerService(
                session_service=sessions,
                run_service=runs,
                client=model,  # type: ignore[arg-type]
            )
            plan_model = FakePlanClient(*plans)
            plan_service = PlanService(
                session_service=sessions,
                run_service=runs,
                client=plan_model,  # type: ignore[arg-type]
                session_factory=session_factory,
            )
            loop = AgentLoopService(planner=planner, runs=runs, plans=plan_service)
            app.dependency_overrides[get_session_service] = lambda: sessions
            app.dependency_overrides[get_run_service] = lambda: runs
            app.dependency_overrides[get_planner] = lambda: planner
            app.dependency_overrides[get_plan_service] = lambda: plan_service
            app.dependency_overrides[get_agent_loop] = lambda: loop
            client = stack.enter_context(TestClient(app))
            return client, model, plan_model

        yield _make

    app.dependency_overrides.clear()


def _started(client: TestClient, **limits: int) -> str:
    body: dict[str, object] = {"url": TARGET, "objective": OBJECTIVE}
    if limits:
        body["limits"] = limits
    created = client.post(SESSIONS_URL, json=body)
    assert created.status_code == 201
    session_id = created.json()["id"]
    assert client.post(f"{SESSIONS_URL}/{session_id}/start").status_code == 201
    return session_id


def _plan_session(client: TestClient, session_id: str) -> dict:
    response = client.post(f"{SESSIONS_URL}/{session_id}/plan")
    assert response.status_code == 200
    return response.json()


def _run(client: TestClient, session_id: str, **body: int):
    return client.post(f"{SESSIONS_URL}/{session_id}/run", json=body)


def test_the_loop_works_the_plan_cases_in_order(make_loop) -> None:
    client, model, _ = make_loop(
        _click(), _next_case(), _click("text=Add to cart"), _next_case(), _finish(),
        plans=(_plan("Search returns matches", "Cart accepts an item"),),
    )
    session_id = _started(client)
    plan = _plan_session(client, session_id)

    response = _run(client, session_id)

    assert response.status_code == 200
    body = response.json()
    assert body["stop_reason"] == "finished"
    assert body["plan_version"] == plan["version"]
    assert [entry["decision"]["kind"] for entry in body["decisions"]] == [
        "action",
        "next_case",
        "action",
        "next_case",
        "finish",
    ]
    assert [case["title"] for case in body["cases"]] == [
        "Search returns matches",
        "Cart accepts an item",
    ]
    assert [case["steps"] for case in body["cases"]] == [1, 1]
    assert [case["closed_by"] for case in body["cases"]] == ["model", "model"]

    # Each step records the case that was in focus when it was taken.
    case_ids = [case["case_id"] for case in plan["plan"]["test_cases"]]
    history = client.get(f"{SESSIONS_URL}/{session_id}/steps").json()
    assert [step["case_id"] for step in history] == [None, case_ids[0], case_ids[1]]


def test_the_payload_names_the_current_case_and_what_follows(make_loop) -> None:
    client, model, _ = make_loop(
        _next_case(), _next_case(), _next_case(), _finish(),
        plans=(_plan("First", "Second", "Third"),),
    )
    session_id = _started(client)
    _plan_session(client, session_id)

    _run(client, session_id)

    first = model.plan_payload(0)
    assert first["case_number"] == 1
    assert first["case_count"] == 3
    assert first["current_case"]["title"] == "First"
    assert first["current_case"]["expected_outcome"] == (
        "The page observably confirms 'First'."
    )
    assert first["remaining_cases"] == ["Second", "Third"]

    second = model.plan_payload(1)
    assert second["case_number"] == 2
    assert second["current_case"]["title"] == "Second"
    assert second["remaining_cases"] == ["Third"]

    # After the last case the loop works the objective alone; the plan is gone.
    last = model.plan_payload(3)
    assert last is None


def test_a_case_that_spends_its_allowance_is_closed_by_the_loop(make_loop) -> None:
    client, model, _ = make_loop(
        _click(),
        plans=(
            _plan("Case that never verifies"),
            _plan("Second plan case"),
        ),
    )
    session_id = _started(client)
    _plan_session(client, session_id)

    response = _run(client, session_id, max_iterations=MAX_ACTIONS_PER_CASE + 1)

    assert response.status_code == 200
    body = response.json()
    assert body["stop_reason"] == "max_iterations"
    assert body["session"]["status"] == "cancelled"
    assert len(body["cases"]) == 1
    assert body["cases"][0]["steps"] == MAX_ACTIONS_PER_CASE
    assert body["cases"][0]["closed_by"] == "step_cap"
    # The case was closed without a model call, so the decisions are the actions.
    assert len(model.requests) == MAX_ACTIONS_PER_CASE + 1
    # Day 13: the allowance ran out, so the loop asked for a revised plan and
    # continued with its case instead of falling back to the bare objective.
    assert body["replans"] == 1
    assert body["plan_version"] == 2
    assert model.plan_payload(MAX_ACTIONS_PER_CASE)["current_case"]["title"] == (
        "Second plan case"
    )


def test_the_model_can_move_a_case_on_without_acting(make_loop) -> None:
    client, _, _ = make_loop(
        _next_case(), _finish(), plans=(_plan("Already verified"),),
    )
    session_id = _started(client)
    _plan_session(client, session_id)

    response = _run(client, session_id)

    body = response.json()
    assert body["cases"] == [
        {
            "case_id": body["cases"][0]["case_id"],
            "position": 0,
            "title": "Already verified",
            "steps": 0,
            "plan_version": 1,
            "closed_by": "model",
        }
    ]
    assert body["replans"] == 0
    history = client.get(f"{SESSIONS_URL}/{session_id}/steps").json()
    assert [step["action"] for step in history] == ["observe"]


def test_a_case_closed_by_the_step_cap_triggers_one_revised_plan(make_loop) -> None:
    client, model, plan_model = make_loop(
        *[_click() for _ in range(MAX_ACTIONS_PER_CASE)], _next_case(), _finish(),
        plans=(_plan("Case that never verifies"), _plan("Revised case")),
    )
    session_id = _started(client)
    _plan_session(client, session_id)

    body = _run(client, session_id).json()

    assert body["stop_reason"] == "finished"
    assert body["replans"] == 1
    assert body["plan_version"] == 2
    # One response can name cases from two plan versions; each case says which.
    assert [case["title"] for case in body["cases"]] == [
        "Case that never verifies",
        "Revised case",
    ]
    assert [case["plan_version"] for case in body["cases"]] == [1, 2]
    assert [case["closed_by"] for case in body["cases"]] == ["step_cap", "model"]

    # The revised plan was generated by the same plan service, once.
    assert len(plan_model.requests) == 2
    assert model.plan_payload(MAX_ACTIONS_PER_CASE)["current_case"]["title"] == (
        "Revised case"
    )


def test_a_revised_plan_does_not_repeat_a_case_already_closed(make_loop) -> None:
    client, model, _ = make_loop(
        *[_click() for _ in range(MAX_ACTIONS_PER_CASE)], _next_case(), _finish(),
        plans=(
            _plan("Case that never verifies"),
            _plan("Case that never verifies", "New case"),
        ),
    )
    session_id = _started(client)
    _plan_session(client, session_id)

    body = _run(client, session_id).json()

    # The repeated title is dropped, so the loop works only the new case.
    payload = model.plan_payload(MAX_ACTIONS_PER_CASE)
    assert payload["current_case"]["title"] == "New case"
    assert payload["case_number"] == 2
    assert payload["remaining_cases"] == []
    assert [case["title"] for case in body["cases"]] == [
        "Case that never verifies",
        "New case",
    ]
    assert [case["steps"] for case in body["cases"]] == [MAX_ACTIONS_PER_CASE, 0]


def test_the_loop_asks_for_at_most_one_revised_plan(make_loop) -> None:
    client, _, plan_model = make_loop(
        _click(), plans=(_plan("Case A"), _plan("Case B"), _plan("Case C")),
    )
    session_id = _started(client)
    _plan_session(client, session_id)

    response = _run(client, session_id, max_iterations=MAX_ACTIONS_PER_CASE * 2 + 1)

    body = response.json()
    assert body["stop_reason"] == "max_iterations"
    assert body["replans"] == 1
    assert [case["title"] for case in body["cases"]] == ["Case A", "Case B"]
    assert [case["plan_version"] for case in body["cases"]] == [1, 2]
    # The first plan, the one re-plan — never the third queued plan.
    assert len(plan_model.requests) == 2


def test_the_loop_follows_the_latest_plan_version(make_loop) -> None:
    client, model, _ = make_loop(
        _finish(),
        plans=(
            _plan("Old case", summary="The first plan."),
            _plan("New case", summary="The revised plan."),
        ),
    )
    session_id = _started(client)
    _plan_session(client, session_id)
    second = _plan_session(client, session_id)

    response = _run(client, session_id)

    assert response.json()["plan_version"] == 2
    payload = model.plan_payload(0)
    assert payload["summary"] == "The revised plan."
    assert payload["current_case"]["title"] == "New case"
    assert second["version"] == 2


def test_next_case_without_a_case_is_a_502(make_loop) -> None:
    client, _, _ = make_loop(_next_case(), _click())
    # No plan was created, so no case is ever in focus.
    session_id = _started(client)

    response = _run(client, session_id)

    assert response.status_code == 502
    assert "next case" in response.json()["detail"].lower()
    assert client.get(f"{SESSIONS_URL}/{session_id}").json()["status"] == "running"
    history = client.get(f"{SESSIONS_URL}/{session_id}/steps").json()
    assert [step["action"] for step in history] == ["observe"]


def test_a_session_with_a_plan_but_no_new_observation_still_refuses_the_loop(
    make_loop,
) -> None:
    client, model, _ = make_loop(_click(), plans=(_plan("Case one"),))
    session_id = _started(client)
    _plan_session(client, session_id)
    model_calls = len(model.requests)

    response = _run(client, session_id, max_iterations=0)

    # A zero limit is a 422 rather than a stop, so the loop is not started at all.
    assert response.status_code == 422
    assert len(model.requests) == model_calls
