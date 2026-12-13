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

from fastapi import APIRouter, Body, Depends, status

from app.schemas.actions import BrowserAction
from app.schemas.bugs import SessionBugReportsResponse
from app.schemas.decisions import SessionDecisionResponse
from app.schemas.failures import SessionFailuresResponse
from app.schemas.loop import (
    DEFAULT_MAX_ITERATIONS,
    AgentLoopRequest,
    AgentLoopResponse,
)
from app.schemas.plans import SessionPlanResponse
from app.schemas.session import SessionResponse
from app.schemas.steps import SessionFinish, SessionRunResponse, SessionStepResponse
from app.services.agent_loop import AgentLoopService, get_agent_loop
from app.services.bugs import BugReportService, get_bug_service
from app.services.failures import FailureService, get_failure_service
from app.services.planner import PlannerService, get_planner
from app.services.planning import PlanService, get_plan_service
from app.services.runs import SessionRunService, get_run_service

router = APIRouter(prefix="/sessions", tags=["runs"])

RunServiceDep = Annotated[SessionRunService, Depends(get_run_service)]
PlannerDep = Annotated[PlannerService, Depends(get_planner)]
AgentLoopDep = Annotated[AgentLoopService, Depends(get_agent_loop)]
PlanDep = Annotated[PlanService, Depends(get_plan_service)]
FailureDep = Annotated[FailureService, Depends(get_failure_service)]
BugDep = Annotated[BugReportService, Depends(get_bug_service)]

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
    "/{session_id}/decide",
    response_model=SessionDecisionResponse,
    summary="Ask the model what to do next",
    description=(
        "Sends the objective, the stored step history and the latest page "
        "observation to the decision model, and returns one validated action or a "
        "finish decision. Nothing is performed on the page; executing a decision is "
        "a separate `steps` call."
    ),
    responses={
        **BUDGET_RESPONSES,
        502: {"description": "The model failed, or returned an invalid decision"},
        503: {"description": "No model API key is configured"},
    },
)
async def decide_next_step(
    session_id: UUID, planner: PlannerDep
) -> SessionDecisionResponse:
    return await planner.decide(session_id)


@router.post(
    "/{session_id}/plan",
    response_model=SessionPlanResponse,
    summary="Ask the model for a test plan",
    description=(
        "Sends the objective and the latest page observation to the model, validates "
        "the answer and stores it as a new plan version (1, then 2, …). Nothing is "
        "performed on the page; the plan describes what the run should verify."
    ),
    responses={
        **BUDGET_RESPONSES,
        502: {"description": "The model failed, or returned an invalid plan"},
        503: {"description": "No model API key is configured"},
    },
)
async def plan_session(
    session_id: UUID, service: PlanDep
) -> SessionPlanResponse:
    return await service.plan(session_id)


@router.get(
    "/{session_id}/plan",
    response_model=SessionPlanResponse,
    summary="Read the stored test plan",
    description=(
        "Returns the session's latest stored plan and its case verdicts, if they have "
        "been evaluated. A session that was never planned is a 404."
    ),
    responses={404: {"description": "The session has no stored plan"}},
)
def get_plan(session_id: UUID, service: PlanDep) -> SessionPlanResponse:
    return service.get_plan(session_id)


@router.post(
    "/{session_id}/plan/evaluate",
    response_model=SessionPlanResponse,
    summary="Judge the plan's cases from evidence",
    description=(
        "Sends the latest plan and the recorded steps to the model and stores one "
        "verdict per case: passed, failed or skipped, plus the step indexes that "
        "support it. A verdict may only cite steps that exist; the plan's overall "
        "status is derived from the verdicts. The page is not touched."
    ),
    responses={
        404: {"description": "The session has no stored plan"},
        409: {"description": "The session has no performed step to judge yet"},
        502: {"description": "The model failed, or returned an invalid evaluation"},
        503: {"description": "No model API key is configured"},
    },
)
async def evaluate_plan(
    session_id: UUID, service: PlanDep
) -> SessionPlanResponse:
    return await service.evaluate(session_id)


@router.post(
    "/{session_id}/plan/failures",
    response_model=SessionFailuresResponse,
    summary="Explain why the plan's failed cases failed",
    description=(
        "Reads the latest plan's failed cases and the stored steps behind them. "
        "Each cycle is classified by code as an application bug, a wrong test "
        "assumption or an automation error, and the model writes a short explanation "
        "about the cited evidence. Nothing is executed and the page is not touched."
    ),
    responses={
        404: {"description": "The session has no stored plan"},
        409: {"description": "The plan has no failed case to analyse"},
        502: {"description": "The model failed, or returned an invalid analysis"},
        503: {"description": "No model API key is configured"},
    },
)
async def analyze_failures(
    session_id: UUID, service: FailureDep
) -> SessionFailuresResponse:
    return await service.analyze(session_id)


@router.post(
    "/{session_id}/plan/bug-reports",
    response_model=SessionBugReportsResponse,
    summary="Build bug reports from the analysed application bugs",
    description=(
        "Reads the latest plan's analysed application-bug failures and stores one "
        "report per case: title, severity, expected and actual behaviour, "
        "reproduction steps and the evidence steps. Every value comes from stored "
        "rows, so no model is called, no page is touched, and the session may be "
        "finished. Generating again updates the same report."
    ),
    responses={
        404: {"description": "The session has no stored plan"},
        409: {"description": "The plan has no analysed application bug to report"},
    },
)
def generate_bug_reports(
    session_id: UUID, service: BugDep
) -> SessionBugReportsResponse:
    return service.generate(session_id)


@router.get(
    "/{session_id}/plan/bug-reports",
    response_model=SessionBugReportsResponse,
    summary="Read the stored bug reports",
    description=(
        "Returns the bug reports stored for the session's latest plan. An empty "
        "list means no report has been generated yet. A session that was never "
        "planned is a 404."
    ),
    responses={404: {"description": "The session has no stored plan"}},
)
def list_bug_reports(
    session_id: UUID, service: BugDep
) -> SessionBugReportsResponse:
    return service.get_reports(session_id)


@router.post(
    "/{session_id}/run",
    response_model=AgentLoopResponse,
    summary="Run the agent loop",
    description=(
        "Drives the session until the model calls finish or a limit stops it: one "
        "decision, one performed step, repeat, following the stored plan's cases. "
        "A case that spends its allowance triggers one revised plan version. Each "
        "action still passes the run service's state and budget checks. A limit ends "
        "the session as 'cancelled'; a model failure leaves it 'running' so the loop "
        "can be retried."
    ),
    responses={
        **BUDGET_RESPONSES,
        502: {"description": "The model failed, or returned an invalid decision"},
        503: {"description": "No model API key is configured"},
    },
)
async def run_agent_loop(
    session_id: UUID,
    loop: AgentLoopDep,
    payload: Annotated[AgentLoopRequest | None, Body()] = None,
) -> AgentLoopResponse:
    max_iterations = (
        DEFAULT_MAX_ITERATIONS if payload is None else payload.max_iterations
    )
    return await loop.run(session_id, max_iterations=max_iterations)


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
