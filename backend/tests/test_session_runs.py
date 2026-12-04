"""Tests for running a session: start, step, history, budgets, finish.

These use a fake browser episode rather than Chromium. The run service's job is the
*shell* — status transitions, ordering, limits, persistence — and that is exactly
what can be tested without a network or a second of page load time. The real engine
has its own integration tests (``test_browser_engine.py``); the seam between them is
``open_episode``/``perform``, which the fake implements.

The client is the real FastAPI app with both services overridden onto a SQLite
database, so the HTTP contract (status codes, schemas) is the production one.
"""

import contextlib
from collections.abc import Callable, Iterator
from datetime import UTC, datetime, timedelta

import pytest
from fastapi.testclient import TestClient

from app.core.config import settings
from app.core.exceptions import ActionFailedError
from app.main import app
from app.schemas.actions import BrowserAction, FillAction
from app.schemas.observation import DomSnapshot, PageObservation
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
            title="Fixture",
            headings=["Fixture"],
            buttons=["Search"],
            links=[],
            inputs=[],
            text_excerpt="Fixture page",
        ),
        console_errors=[],
        failed_requests=[],
    )


class FakeEpisode:
    """Stands in for a live page: same two methods the run service calls."""

    def __init__(self, url: str) -> None:
        self.url = url
        self.closed = False
        self.performed: list[BrowserAction] = []
        self.fail_with: Exception | None = None

    async def observe(self) -> PageObservation:
        if self.fail_with is not None and not self.performed:
            raise self.fail_with
        return _observation(self.url)

    async def perform(self, action: BrowserAction):
        if self.fail_with is not None:
            raise self.fail_with
        self.performed.append(action)
        from app.schemas.actions import ActionResult

        return ActionResult(
            action=action.type,
            target=action.target,
            value_length=len(action.value) if isinstance(action, FillAction) else None,
            duration_ms=7,
            observation=_observation("https://example.com/shop/results"),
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


class Clock:
    """A clock the test can move forward."""

    def __init__(self) -> None:
        self.value = datetime.now(UTC)

    def __call__(self) -> datetime:
        return self.value


@pytest.fixture
def make_client(session_factory) -> Iterator[Callable[..., tuple[TestClient, FakeEngine]]]:
    """Build a client bound to a fake engine and, optionally, a controlled clock."""

    with contextlib.ExitStack() as stack:

        def _make(clock: Clock | None = None) -> tuple[TestClient, FakeEngine]:
            sessions = SessionService(session_factory)
            engine = FakeEngine()
            run_service = SessionRunService(
                session_service=sessions,
                session_factory=session_factory,
                engine=engine,  # type: ignore[arg-type]
                now=clock,
            )
            app.dependency_overrides[get_session_service] = lambda: sessions
            app.dependency_overrides[get_run_service] = lambda: run_service
            client = stack.enter_context(TestClient(app))
            return client, engine

        yield _make

    app.dependency_overrides.clear()


def _create(client: TestClient, **limits: int) -> str:
    body: dict[str, object] = {"url": TARGET, "objective": OBJECTIVE}
    if limits:
        body["limits"] = limits
    response = client.post(SESSIONS_URL, json=body)
    assert response.status_code == 201
    return response.json()["id"]


def _step_url(session_id: str, suffix: str = "") -> str:
    return f"{SESSIONS_URL}/{session_id}/steps{suffix}"


def test_start_observes_the_target_and_marks_the_session_running(make_client) -> None:
    client, engine = make_client()
    session_id = _create(client)

    response = client.post(f"{SESSIONS_URL}/{session_id}/start")

    assert response.status_code == 201
    body = response.json()
    assert body["session"]["status"] == "running"
    assert body["step"]["index"] == 0
    assert body["step"]["action"] == "observe"
    assert body["step"]["target"] is None
    assert body["step"]["observation"]["requested_url"] == TARGET
    assert len(engine.episodes) == 1


def test_start_of_unknown_session_is_404(make_client) -> None:
    client, _ = make_client()

    response = client.post(f"{SESSIONS_URL}/b3f1c2d4-0000-4000-8000-000000000000/start")

    assert response.status_code == 404


def test_starting_twice_is_refused(make_client) -> None:
    client, engine = make_client()
    session_id = _create(client)
    client.post(f"{SESSIONS_URL}/{session_id}/start")

    response = client.post(f"{SESSIONS_URL}/{session_id}/start")

    assert response.status_code == 409
    assert "already" in response.json()["detail"]
    assert len(engine.episodes) == 1


def test_step_persists_the_action_and_its_result(make_client) -> None:
    client, _ = make_client()
    session_id = _create(client)
    client.post(f"{SESSIONS_URL}/{session_id}/start")

    response = client.post(
        _step_url(session_id),
        json={"type": "fill", "target": "placeholder=Search products", "value": "shoes"},
    )

    assert response.status_code == 200
    body = response.json()
    assert body["index"] == 1
    assert body["action"] == "fill"
    assert body["target"] == "placeholder=Search products"
    # The value itself is never echoed back into evidence.
    assert body["value_length"] == 5
    assert "shoes" not in response.text
    assert body["observation"]["final_url"] == "https://example.com/shop/results"


def test_history_is_ordered_and_complete(make_client) -> None:
    client, _ = make_client()
    session_id = _create(client)
    client.post(f"{SESSIONS_URL}/{session_id}/start")
    client.post(_step_url(session_id), json={"type": "click", "target": "text=Search"})
    client.post(_step_url(session_id), json={"type": "press", "key": "Enter"})

    response = client.get(_step_url(session_id))

    assert response.status_code == 200
    steps = response.json()
    assert [step["index"] for step in steps] == [0, 1, 2]
    assert [step["action"] for step in steps] == ["observe", "click", "press"]


def test_step_before_starting_is_refused(make_client) -> None:
    client, _ = make_client()
    session_id = _create(client)

    response = client.post(
        _step_url(session_id), json={"type": "click", "target": "text=Search"}
    )

    assert response.status_code == 409
    assert "not running" in response.json()["detail"]


def test_step_budget_is_enforced(make_client) -> None:
    client, _ = make_client()
    session_id = _create(client, max_steps=1)
    client.post(f"{SESSIONS_URL}/{session_id}/start")  # uses the only step

    response = client.post(
        _step_url(session_id), json={"type": "click", "target": "text=Search"}
    )

    assert response.status_code == 409
    assert "limit of 1 steps" in response.json()["detail"]
    assert len(client.get(_step_url(session_id)).json()) == 1


def test_duration_budget_is_enforced(make_client) -> None:
    clock = Clock()
    client, _ = make_client(clock=clock)
    session_id = _create(client, max_duration_seconds=10)
    client.post(f"{SESSIONS_URL}/{session_id}/start")

    clock.value += timedelta(seconds=11)
    response = client.post(
        _step_url(session_id), json={"type": "click", "target": "text=Search"}
    )

    assert response.status_code == 409
    assert "budget" in response.json()["detail"]


def test_failed_action_is_recorded_and_returned(make_client) -> None:
    client, engine = make_client()
    session_id = _create(client)
    client.post(f"{SESSIONS_URL}/{session_id}/start")
    engine.episodes[0].fail_with = ActionFailedError(
        "'click' on 'text=Missing' could not be performed: no element matches."
    )

    response = client.post(
        _step_url(session_id), json={"type": "click", "target": "text=Missing"}
    )

    assert response.status_code == 400
    assert "no element matches" in response.json()["detail"]

    steps = client.get(_step_url(session_id)).json()
    assert [step["index"] for step in steps] == [0, 1]
    assert steps[1]["error"] is not None
    assert steps[1]["action"] == "click"


def test_finish_closes_the_page_and_completes_the_session(make_client) -> None:
    client, engine = make_client()
    session_id = _create(client)
    client.post(f"{SESSIONS_URL}/{session_id}/start")

    response = client.post(f"{SESSIONS_URL}/{session_id}/finish", json={"status": "completed"})

    assert response.status_code == 200
    assert response.json()["status"] == "completed"
    assert engine.episodes[0].closed is True

    refused = client.post(
        _step_url(session_id), json={"type": "click", "target": "text=Search"}
    )
    assert refused.status_code == 409
    assert client.post(f"{SESSIONS_URL}/{session_id}/start").status_code == 409


def test_finish_accepts_cancelled(make_client) -> None:
    client, _ = make_client()
    session_id = _create(client)
    client.post(f"{SESSIONS_URL}/{session_id}/start")

    response = client.post(f"{SESSIONS_URL}/{session_id}/finish", json={"status": "cancelled"})

    assert response.status_code == 200
    assert response.json()["status"] == "cancelled"


def test_finish_rejects_a_non_terminal_status(make_client) -> None:
    client, _ = make_client()
    session_id = _create(client)

    response = client.post(f"{SESSIONS_URL}/{session_id}/finish", json={"status": "running"})

    assert response.status_code == 422


def test_unknown_action_type_is_rejected(make_client) -> None:
    client, _ = make_client()
    session_id = _create(client)
    client.post(f"{SESSIONS_URL}/{session_id}/start")

    response = client.post(
        _step_url(session_id), json={"type": "evaluate", "script": "fetch('/admin')"}
    )

    assert response.status_code == 422


def test_steps_of_unknown_session_is_404(make_client) -> None:
    client, _ = make_client()

    response = client.get(
        _step_url("b3f1c2d4-0000-4000-8000-000000000000")
    )

    assert response.status_code == 404
