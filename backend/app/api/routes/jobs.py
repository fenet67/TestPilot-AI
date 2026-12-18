"""Run job endpoints: enqueue a background run and read its state.

``POST /sessions/{id}/run-jobs`` returns ``202`` with a ``queued`` job; a Celery
worker runs the agent loop and updates the row. The client polls ``GET
/run-jobs/{id}`` (or lists a session's jobs) and reads the session, steps, plan and
reports from the endpoints that already own them.

These routes are synchronous on purpose: enqueueing writes one row and sends one
message, and reading is a plain query. The browser work happens in the worker.
"""

from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, Body, Depends, status

from app.schemas.jobs import RunJobRequest, RunJobResponse
from app.services.jobs import RunJobService, get_job_service

router = APIRouter(tags=["jobs"])

JobDep = Annotated[RunJobService, Depends(get_job_service)]


@router.post(
    "/sessions/{session_id}/run-jobs",
    response_model=RunJobResponse,
    status_code=status.HTTP_202_ACCEPTED,
    summary="Queue an agent-loop run",
    description=(
        "Stores a queued run job for a running session and sends its id to the "
        "Celery worker. The request returns before the loop starts; poll the job "
        "until its status is 'succeeded' or 'failed'. Only one queued or running "
        "job is allowed per session."
    ),
    responses={
        404: {"description": "Session was not found"},
        409: {
            "description": (
                "Session is not running, or already has a queued or running job"
            )
        },
        503: {"description": "The job broker (Redis) is unavailable"},
    },
)
def enqueue_run_job(
    session_id: UUID,
    service: JobDep,
    payload: Annotated[RunJobRequest | None, Body()] = None,
) -> RunJobResponse:
    max_iterations = (
        RunJobRequest().max_iterations if payload is None else payload.max_iterations
    )
    return service.enqueue(session_id, max_iterations=max_iterations)


@router.get(
    "/sessions/{session_id}/run-jobs",
    response_model=list[RunJobResponse],
    summary="List a session's run jobs",
    description="Returns the session's run jobs, newest first.",
    responses={404: {"description": "Session was not found"}},
)
def list_run_jobs(session_id: UUID, service: JobDep) -> list[RunJobResponse]:
    return service.list_jobs(session_id)


@router.get(
    "/run-jobs/{job_id}",
    response_model=RunJobResponse,
    summary="Read one run job",
    description=(
        "Returns the job's status, stop reason and iteration count once a worker "
        "has run it. The steps, plan and verdicts are read from the session's own "
        "endpoints."
    ),
    responses={404: {"description": "Run job was not found"}},
)
def get_run_job(job_id: UUID, service: JobDep) -> RunJobResponse:
    return service.get_job(job_id)
