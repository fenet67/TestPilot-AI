"""Tests for Day 20 run jobs: store, publish, run and record the outcome.

The queue is split at the publisher seam: the API stores a ``queued`` row and calls
the publisher with its id, while the worker calls ``runner.execute`` with a loop.
Tests cover both halves without Redis or Chromium — a recording publisher, a fake
loop and a fake browser engine make the success, refusal and broker-failure paths
deterministic.
"""

import contextlib
from collections.abc import Callable, Iterator
from types import SimpleNamespace
from uuid import UUID, uuid4

import pytest
from fastapi.testclient import TestClient

from app.core.config import settings
from app.core.exceptions import LLMRequestFailedError
from app.main import app
from app.schemas.actions import ActionResult
from app.schemas.observation import DomSnapshot, PageObservation
from app.services.jobs import RunJobService, get_job_service
from app.services.runs import SessionRunService, get_run_service
from app.services.sessions import SessionService, get_session_service
from app.workers.celery_app import celery_app
from app.workers.runner import execute
from app.workers.tasks import execute_run_job

SESSIONS_URL = f"{settings.API_PREFIX}/sessions"
JOBS_URL = f"{settings.API_PREFIX}/run-jobs"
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
    async def observe(self) -> PageObservation:
        return _observation()

    async def perform(self, action) -> ActionResult:
        return ActionResult(
            action=action.type,
            target=getattr(action, "target", None),
            value_length=None,
            duration_ms=5,
            observation=_observation(),
        )

    async def close(self) -> None:
        pass


class FakeEngine:
    def __init__(self) -> None:
        self.stopped = False

    async def open_episode(self, url) -> FakeEpisode:
        return FakeEpisode()

    async def stop(self) -> None:
        self.stopped = True


class FakeRunsRelease:
    """Stands in for the run service in runner tests: records close_all calls."""

    def __init__(self) -> None:
        self.closed = False

    async def close_all(self) -> None:
        self.closed = True


class FakeLoop:
    """An agent loop that succeeds with fixed counts or raises the given error."""

    def __init__(self, *, error: Exception | None = None) -> None:
        self._error = error
        self.calls: list[tuple[UUID, int]] = []

    async def run(self, session_id: UUID, *, max_iterations: int):
        self.calls.append((session_id, max_iterations))
        if self._error is not None:
            raise self._error
        return SimpleNamespace(stop_reason="finished", iterations=3)


@pytest.fixture
def make_jobs_client(
    session_factory,
) -> Iterator[Callable[..., tuple[TestClient, RunJobService, list[UUID], FakeEngine]]]:
    with contextlib.ExitStack() as stack:

        def _make(
            *,
            publish_error: Exception | None = None,
        ) -> tuple[TestClient, RunJobService, list[UUID], FakeEngine]:
            sessions = SessionService(session_factory)
            engine = FakeEngine()
            runs = SessionRunService(
                session_service=sessions,
                session_factory=session_factory,
                engine=engine,  # type: ignore[arg-type]
            )
            published: list[UUID] = []

            def publisher(job_id: UUID) -> None:
                if publish_error is not None:
                    raise publish_error
                published.append(job_id)

            jobs = RunJobService(
                session_service=sessions,
                session_factory=session_factory,
                publisher=publisher,
            )
            app.dependency_overrides[get_session_service] = lambda: sessions
            app.dependency_overrides[get_run_service] = lambda: runs
            app.dependency_overrides[get_job_service] = lambda: jobs
            client = stack.enter_context(TestClient(app))
            return client, jobs, published, engine

        yield _make

    app.dependency_overrides.clear()


def _running_session(client: TestClient) -> str:
    created = client.post(SESSIONS_URL, json={"url": TARGET, "objective": OBJECTIVE})
    assert created.status_code == 201
    session_id = created.json()["id"]
    assert client.post(f"{SESSIONS_URL}/{session_id}/start").status_code == 201
    return session_id


def test_enqueue_stores_a_queued_job_and_sends_its_id(make_jobs_client) -> None:
    client, _, published, _ = make_jobs_client()
    session_id = _running_session(client)

    response = client.post(f"{SESSIONS_URL}/{session_id}/run-jobs")

    assert response.status_code == 202
    job = response.json()
    assert job["session_id"] == session_id
    assert job["status"] == "queued"
    assert job["max_iterations"] == 10
    assert job["stop_reason"] is None
    assert job["started_at"] is None
    assert job["finished_at"] is None
    assert published == [UUID(job["id"])]

    one = client.get(f"{JOBS_URL}/{job['id']}")
    assert one.status_code == 200
    assert one.json() == job
    listed = client.get(f"{SESSIONS_URL}/{session_id}/run-jobs")
    assert listed.status_code == 200
    assert [item["id"] for item in listed.json()] == [job["id"]]


def test_enqueue_takes_the_iteration_cap_from_the_body(make_jobs_client) -> None:
    client, _, _, _ = make_jobs_client()
    session_id = _running_session(client)

    response = client.post(f"{SESSIONS_URL}/{session_id}/run-jobs", json={"max_iterations": 4})

    assert response.status_code == 202
    assert response.json()["max_iterations"] == 4

    for bad in (0, 51):
        refused = client.post(
            f"{SESSIONS_URL}/{session_id}/run-jobs", json={"max_iterations": bad}
        )
        assert refused.status_code == 422


def test_enqueue_requires_a_running_session(make_jobs_client) -> None:
    client, _, published, _ = make_jobs_client()
    created = client.post(SESSIONS_URL, json={"url": TARGET, "objective": OBJECTIVE})
    session_id = created.json()["id"]

    refused = client.post(f"{SESSIONS_URL}/{session_id}/run-jobs")

    assert refused.status_code == 409
    assert "not running" in refused.json()["detail"]
    assert published == []
    assert client.get(f"{SESSIONS_URL}/{session_id}/run-jobs").json() == []


def test_unknown_session_and_unknown_job_are_404(make_jobs_client) -> None:
    client, _, _, _ = make_jobs_client()
    missing = uuid4()

    assert client.post(f"{SESSIONS_URL}/{missing}/run-jobs").status_code == 404
    assert client.get(f"{SESSIONS_URL}/{missing}/run-jobs").status_code == 404
    assert client.get(f"{JOBS_URL}/{missing}").status_code == 404


def test_a_second_active_job_for_one_session_is_refused(make_jobs_client) -> None:
    client, _, published, _ = make_jobs_client()
    session_id = _running_session(client)

    first = client.post(f"{SESSIONS_URL}/{session_id}/run-jobs")
    second = client.post(f"{SESSIONS_URL}/{session_id}/run-jobs")

    assert first.status_code == 202
    assert second.status_code == 409
    assert "already has a queued or running job" in second.json()["detail"]
    assert len(published) == 1
    assert len(client.get(f"{SESSIONS_URL}/{session_id}/run-jobs").json()) == 1


def test_a_session_can_be_queued_again_after_the_first_job_ended(make_jobs_client) -> None:
    client, jobs, published, _ = make_jobs_client()
    session_id = _running_session(client)
    first_id = client.post(f"{SESSIONS_URL}/{session_id}/run-jobs").json()["id"]
    jobs.mark_failed(UUID(first_id), "The model provider could not be reached.")

    second = client.post(f"{SESSIONS_URL}/{session_id}/run-jobs")

    assert second.status_code == 202
    assert len(published) == 2
    listed = client.get(f"{SESSIONS_URL}/{session_id}/run-jobs").json()
    assert [item["id"] for item in listed] == [second.json()["id"], first_id]


def test_a_broker_failure_is_a_503_and_marks_the_job_failed(make_jobs_client) -> None:
    client, _, _, _ = make_jobs_client(publish_error=RuntimeError("redis is down"))
    session_id = _running_session(client)

    response = client.post(f"{SESSIONS_URL}/{session_id}/run-jobs")

    assert response.status_code == 503
    assert "job queue is unavailable" in response.json()["detail"]
    listed = client.get(f"{SESSIONS_URL}/{session_id}/run-jobs").json()
    assert len(listed) == 1
    assert listed[0]["status"] == "failed"
    assert listed[0]["error"] == "Could not queue the job: the job broker is unavailable."
    assert listed[0]["finished_at"] is not None
    # A failed enqueue must not block the next attempt.
    assert client.get(f"{SESSIONS_URL}/{session_id}/run-jobs").status_code == 200


@pytest.mark.anyio
async def test_runner_marks_the_job_running_then_succeeded(make_jobs_client) -> None:
    client, jobs, _, _ = make_jobs_client()
    session_id = _running_session(client)
    job_id = UUID(client.post(f"{SESSIONS_URL}/{session_id}/run-jobs").json()["id"])
    loop = FakeLoop()
    runs = FakeRunsRelease()
    engine = FakeEngine()

    result = await execute(
        job_id,
        jobs=jobs,
        loop=loop,  # type: ignore[arg-type]
        runs=runs,  # type: ignore[arg-type]
        engine=engine,  # type: ignore[arg-type]
    )

    assert result.status == "succeeded"
    assert result.stop_reason == "finished"
    assert result.iterations == 3
    assert result.error is None
    assert result.started_at is not None
    assert result.finished_at is not None
    assert loop.calls == [(UUID(session_id), 10)]
    assert runs.closed is True
    assert engine.stopped is True
    assert client.get(f"{JOBS_URL}/{job_id}").json()["status"] == "succeeded"


@pytest.mark.anyio
async def test_runner_records_a_failed_job_and_still_releases_the_browser(
    make_jobs_client,
) -> None:
    client, jobs, _, _ = make_jobs_client()
    session_id = _running_session(client)
    job_id = UUID(client.post(f"{SESSIONS_URL}/{session_id}/run-jobs").json()["id"])
    loop = FakeLoop(error=LLMRequestFailedError("The model provider could not be reached."))
    runs = FakeRunsRelease()
    engine = FakeEngine()

    result = await execute(
        job_id,
        jobs=jobs,
        loop=loop,  # type: ignore[arg-type]
        runs=runs,  # type: ignore[arg-type]
        engine=engine,  # type: ignore[arg-type]
    )

    assert result.status == "failed"
    assert result.error == "The model provider could not be reached."
    assert result.stop_reason is None
    assert result.iterations is None
    assert result.finished_at is not None
    assert runs.closed is True
    assert engine.stopped is True


@pytest.mark.anyio
async def test_runner_caps_and_fills_a_failure_message(make_jobs_client) -> None:
    client, jobs, _, _ = make_jobs_client()
    session_id = _running_session(client)
    job_id = UUID(client.post(f"{SESSIONS_URL}/{session_id}/run-jobs").json()["id"])

    long = await execute(
        job_id,
        jobs=jobs,
        loop=FakeLoop(error=RuntimeError("x" * 900)),  # type: ignore[arg-type]
        runs=FakeRunsRelease(),  # type: ignore[arg-type]
        engine=FakeEngine(),  # type: ignore[arg-type]
    )
    assert long.error is not None and len(long.error) == 500

    other_id = UUID(client.post(f"{SESSIONS_URL}/{session_id}/run-jobs").json()["id"])
    blank = await execute(
        other_id,
        jobs=jobs,
        loop=FakeLoop(error=RuntimeError("   ")),  # type: ignore[arg-type]
        runs=FakeRunsRelease(),  # type: ignore[arg-type]
        engine=FakeEngine(),  # type: ignore[arg-type]
    )
    assert blank.error == "RuntimeError"  # class name fills a blank message


def test_the_celery_task_is_registered_on_the_redis_broker() -> None:
    assert execute_run_job.name == "app.workers.tasks.execute_run_job"
    assert execute_run_job.name in celery_app.tasks
    assert celery_app.conf.broker_url == settings.REDIS_URL
    assert celery_app.conf.task_default_queue == "runs"
