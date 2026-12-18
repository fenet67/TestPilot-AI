"""Run job service — durable scheduling records for background agent-loop runs.

Day 20 lets a client ask for a run without holding an HTTP request open for the
whole loop. The flow is:

1. ``POST /sessions/{id}/run-jobs`` calls :meth:`RunJobService.enqueue`. It checks
   the session is running and has no active job, stores a ``queued`` row, then
   hands the job id to the publisher (Celery on Redis).
2. A worker calls :meth:`mark_running`, runs the same :class:`AgentLoopService.run`
   the synchronous ``/run`` endpoint uses, and calls :meth:`mark_succeeded` or
   :meth:`mark_failed`.
3. The client polls ``GET /run-jobs/{id}`` and reads steps, plan and reports from
   the endpoints that already own them.

The job row is the only state the queue stores in PostgreSQL; Redis carries just the
id. If the broker refuses the task, the row is marked ``failed`` with a short reason
and the client gets a ``503`` — the job is never left silently ``queued``.

The publisher is injected so tests run without Redis, and so a broker outage is a
tested path instead of an untested import.
"""

from collections.abc import Callable
from datetime import UTC, datetime
from uuid import UUID, uuid4

from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session, sessionmaker

from app.core.exceptions import (
    ActiveRunJobError,
    JobQueueUnavailableError,
    RunJobNotFoundError,
    SessionNotRunningError,
)
from app.db.session import SessionFactory
from app.models.run_job import ACTIVE_JOB_STATUSES, RunJobRow
from app.schemas.jobs import RunJobResponse, RunJobStatus
from app.schemas.loop import DEFAULT_MAX_ITERATIONS, AgentLoopResponse
from app.schemas.session import SessionStatus
from app.services.sessions import SessionService, _as_utc, get_session_service

MAX_JOB_ERROR_LENGTH = 500
QUEUE_UNAVAILABLE_MESSAGE = (
    "Could not queue the job: the job broker is unavailable."
)

# Takes one stored job id and hands it to the queue. The production publisher calls
# Celery's ``delay``; tests replace it with a recorder or a failure.
JobPublisher = Callable[[UUID], None]


class RunJobService:
    """Stores, lists and updates run jobs, and publishes new ones."""

    def __init__(
        self,
        *,
        session_service: SessionService,
        session_factory: sessionmaker[Session],
        publisher: JobPublisher,
        now: Callable[[], datetime] | None = None,
    ) -> None:
        self._sessions = session_service
        self._session_factory = session_factory
        self._publisher = publisher
        self._now = now or (lambda: datetime.now(UTC))

    def enqueue(
        self,
        session_id: UUID,
        *,
        max_iterations: int = DEFAULT_MAX_ITERATIONS,
    ) -> RunJobResponse:
        """Store a queued job for a running session and publish its id.

        Refused with ``404`` for an unknown session, ``409`` when the session is not
        running or already has a queued/running job, and ``503`` when the broker
        cannot accept the task (the row is then stored as ``failed``).
        """
        session = self._sessions.get_session(session_id)
        if session.status != SessionStatus.RUNNING:
            raise SessionNotRunningError(session_id)

        row = RunJobRow(
            id=uuid4(),
            session_id=session_id,
            status=RunJobStatus.QUEUED,
            max_iterations=max_iterations,
            created_at=self._now(),
        )
        try:
            with self._session_factory.begin() as db:
                active = db.scalar(
                    select(RunJobRow.id).where(
                        RunJobRow.session_id == session_id,
                        RunJobRow.status.in_(ACTIVE_JOB_STATUSES),
                    )
                )
                if active is not None:
                    raise ActiveRunJobError(session_id)
                db.add(row)
        except IntegrityError:
            # The partial unique index caught a concurrent enqueue.
            raise ActiveRunJobError(session_id) from None

        try:
            self._publisher(row.id)
        except Exception:
            self._update(
                row.id,
                status=RunJobStatus.FAILED,
                error=QUEUE_UNAVAILABLE_MESSAGE,
                finished_at=self._now(),
            )
            raise JobQueueUnavailableError() from None
        return _to_response(row)

    def get_job(self, job_id: UUID) -> RunJobResponse:
        """Read one job; ``404`` when it does not exist."""
        with self._session_factory() as db:
            row = db.get(RunJobRow, job_id)
            if row is None:
                raise RunJobNotFoundError(job_id)
            return _to_response(row)

    def list_jobs(self, session_id: UUID) -> list[RunJobResponse]:
        """The session's jobs, newest first. ``404`` for an unknown session."""
        self._sessions.get_session(session_id)
        with self._session_factory() as db:
            rows = db.scalars(
                select(RunJobRow)
                .where(RunJobRow.session_id == session_id)
                .order_by(RunJobRow.created_at.desc(), RunJobRow.id.desc())
            ).all()
            return [_to_response(row) for row in rows]

    def mark_running(self, job_id: UUID) -> RunJobResponse:
        """Record that a worker claimed the job. Safe to repeat after a redelivery."""
        with self._session_factory.begin() as db:
            row = db.get(RunJobRow, job_id)
            if row is None:
                raise RunJobNotFoundError(job_id)
            row.status = RunJobStatus.RUNNING
            if row.started_at is None:
                row.started_at = self._now()
            return _to_response(row)

    def mark_succeeded(
        self, job_id: UUID, response: AgentLoopResponse
    ) -> RunJobResponse:
        """Record the loop's stop reason and iteration count."""
        return self._update(
            job_id,
            status=RunJobStatus.SUCCEEDED,
            stop_reason=str(response.stop_reason),
            iterations=response.iterations,
            error=None,
            finished_at=self._now(),
        )

    def mark_failed(self, job_id: UUID, error: str) -> RunJobResponse:
        """Record a failed job with a short, capped error message."""
        message = error.strip()[:MAX_JOB_ERROR_LENGTH] or "The run job failed."
        return self._update(
            job_id,
            status=RunJobStatus.FAILED,
            error=message,
            finished_at=self._now(),
        )

    def _update(self, job_id: UUID, **fields: object) -> RunJobResponse:
        with self._session_factory.begin() as db:
            row = db.get(RunJobRow, job_id)
            if row is None:
                raise RunJobNotFoundError(job_id)
            for key, value in fields.items():
                setattr(row, key, value)
            return _to_response(row)


def _to_response(row: RunJobRow) -> RunJobResponse:
    return RunJobResponse(
        id=row.id,
        session_id=row.session_id,
        status=row.status,
        max_iterations=row.max_iterations,
        stop_reason=row.stop_reason,
        iterations=row.iterations,
        error=row.error,
        created_at=_as_utc(row.created_at),
        started_at=None if row.started_at is None else _as_utc(row.started_at),
        finished_at=None if row.finished_at is None else _as_utc(row.finished_at),
    )


def publish_run_job(job_id: UUID) -> None:
    """Hand one job id to Celery. Imported lazily so the API can load without Celery."""
    from app.workers.tasks import execute_run_job

    execute_run_job.delay(str(job_id))


_service = RunJobService(
    session_service=get_session_service(),
    session_factory=SessionFactory,
    publisher=publish_run_job,
)


def get_job_service() -> RunJobService:
    """FastAPI dependency, overridable in tests."""
    return _service
