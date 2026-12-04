"""Run endpoints: start a session, perform steps, finish it.

A run is deliberately explicit rather than "every action automatically starts a
session": starting is a separate, observable event (it opens a browser and records
the first observation), and a client should be able to see it fail on its own.

These routes are ``async def`` on purpose. The browser engine and the per-session
lock both live on the event loop; running them in a worker thread would risk touching
a live page from two threads.
"""

from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, Depends, status

from app.schemas.actions import BrowserAction
from app.schemas.session import SessionResponse
from app.schemas.steps import SessionFinish, SessionRunResponse, SessionStepResponse
from app.services.runs import SessionRunService, get_run_service

router = APIRouter(prefix="/sessions", tags=["runs"])

RunServiceDep = Annotated[SessionRunService, Depends(get_run_service)]

BUDGET_RESPONSES: dict[int | str, dict[str, str]] = {
    409: {"description": "Session is not running, or its step/duration budget is spent"}
}


@router.post(
    "/{session_id}/start",
    response_model=SessionRunResponse,
    status_code=status.HTTP_201_CREATED,
    summary="Start a run",
    description=(
        "Opens the session's target in a fresh browser context, records the first "
        "observation as step 0, and moves the session to 'running'. Only test sites "
        "you own or have permission to test."
    ),
    responses={409: {"description": "Session was already started"}},
)
async def start_run(session_id: UUID, service: RunServiceDep) -> SessionRunResponse:
    session, step = await service.start(session_id)
    return SessionRunResponse(session=session, step=step)


@router.post(
    "/{session_id}/steps",
    response_model=SessionStepResponse,
    summary="Perform one action",
    description=(
        "Performs one validated browser action on the session's live page and "
        "appends it to the history. Refused when the session is not running or a "
        "budget is spent."
    ),
    responses=BUDGET_RESPONSES,
)
async def perform_step(
    session_id: UUID, action: BrowserAction, service: RunServiceDep
) -> SessionStepResponse:
    return await service.perform(session_id, action)


@router.get(
    "/{session_id}/steps",
    response_model=list[SessionStepResponse],
    summary="List steps",
    description="Returns the session's execution history, oldest first.",
)
def list_steps(session_id: UUID, service: RunServiceDep) -> list[SessionStepResponse]:
    return service.list_steps(session_id)


@router.post(
    "/{session_id}/finish",
    response_model=SessionResponse,
    summary="Finish a run",
    description=(
        "Closes the live page and moves the session to completed, failed or "
        "cancelled. A finished session can no longer be started or stepped."
    ),
)
async def finish_run(
    session_id: UUID, payload: SessionFinish, service: RunServiceDep
) -> SessionResponse:
    return await service.finish(session_id, payload.status)
