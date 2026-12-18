"""Schemas for queued run jobs (Day 20).

A run job is the scheduling record for one agent-loop call executed by a Celery
worker. It stores only what the queue owns — which session, the iteration cap, and
how the call ended — because the steps, verdicts and decisions already live in the
tables that own them. The client polls the job row and reads the results from the
existing endpoints.
"""

from datetime import datetime
from enum import StrEnum
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field

from app.schemas.loop import DEFAULT_MAX_ITERATIONS, MAX_MAX_ITERATIONS, StopReason


class RunJobStatus(StrEnum):
    """Lifecycle of one queued run job."""

    QUEUED = "queued"
    RUNNING = "running"
    SUCCEEDED = "succeeded"
    FAILED = "failed"


class RunJobRequest(BaseModel):
    """Body of ``POST /api/v1/sessions/{id}/run-jobs``. The body may be omitted."""

    model_config = ConfigDict(extra="forbid")

    max_iterations: int = Field(
        default=DEFAULT_MAX_ITERATIONS,
        ge=1,
        le=MAX_MAX_ITERATIONS,
        description=(
            "Maximum model decisions the worker's loop may take, independent of "
            "max_steps. Same bound as the synchronous /run call."
        ),
    )


class RunJobResponse(BaseModel):
    """One stored run job, as the API reports it."""

    id: UUID
    session_id: UUID
    status: RunJobStatus
    max_iterations: int
    stop_reason: StopReason | None = Field(
        default=None,
        description="Why the loop stopped; null until the job succeeds.",
    )
    iterations: int | None = Field(
        default=None,
        description="How many decisions the loop took; null until the job succeeds.",
    )
    error: str | None = Field(
        default=None,
        description="Short reason the job failed; null unless status is 'failed'.",
    )
    created_at: datetime
    started_at: datetime | None = Field(
        default=None, description="When a worker claimed the job."
    )
    finished_at: datetime | None = Field(
        default=None, description="When the job succeeded or failed."
    )
