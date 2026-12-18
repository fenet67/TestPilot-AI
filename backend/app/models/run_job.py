"""The ``run_jobs`` table.

Day 20 moves long agent-loop calls off the HTTP request. Each ``POST
/sessions/{id}/run-jobs`` writes one row here and puts its id on the Redis queue;
a Celery worker picks the id up, runs the loop and updates the same row.

The job state lives in PostgreSQL, not in Redis, for the same reason every other
result does: it is queried beside the session it belongs to, it survives a Redis
restart, and there is one source of truth for "did this run finish". Redis carries
only the job id.

A partial unique index on ``session_id`` where the job is still active makes "one
queued or running job per session" a database fact, not just a service check.

Column types stay portable (``Uuid``, ``String``, ``DateTime``) so the same model
runs on PostgreSQL in development and SQLite in the test suite.
"""

from datetime import datetime
from uuid import UUID

from sqlalchemy import (
    DateTime,
    Enum,
    ForeignKey,
    Index,
    Integer,
    String,
    Uuid,
    text,
)
from sqlalchemy.orm import Mapped, mapped_column

from app.db.base import Base
from app.schemas.jobs import RunJobStatus

ACTIVE_JOB_STATUSES = (RunJobStatus.QUEUED, RunJobStatus.RUNNING)
_ACTIVE_WHERE = text("status IN ('queued', 'running')")


class RunJobRow(Base):
    """One queued or finished agent-loop job."""

    __tablename__ = "run_jobs"
    __table_args__ = (
        Index(
            "uq_run_jobs_active_session",
            "session_id",
            unique=True,
            sqlite_where=_ACTIVE_WHERE,
            postgresql_where=_ACTIVE_WHERE,
        ),
    )
    # Without this, pytest warns that it cannot collect the class as a test suite.
    __test__ = False

    id: Mapped[UUID] = mapped_column(Uuid(as_uuid=True), primary_key=True)
    session_id: Mapped[UUID] = mapped_column(
        ForeignKey("testing_sessions.id", ondelete="CASCADE"), nullable=False, index=True
    )
    status: Mapped[RunJobStatus] = mapped_column(
        Enum(
            RunJobStatus,
            name="run_job_status",
            native_enum=False,
            length=20,
            values_callable=lambda enum: [member.value for member in enum],
        ),
        nullable=False,
        index=True,
    )
    max_iterations: Mapped[int] = mapped_column(Integer, nullable=False)
    stop_reason: Mapped[str | None] = mapped_column(String(20), nullable=True)
    iterations: Mapped[int | None] = mapped_column(Integer, nullable=True)
    error: Mapped[str | None] = mapped_column(String(500), nullable=True)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, index=True
    )
    started_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True
    )
    finished_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True
    )

    def __repr__(self) -> str:
        return f"RunJobRow(id={self.id!r}, status={self.status!r})"
