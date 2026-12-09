"""Schemas for a session's execution history.

A *step* is the unit the agent loop will work in: one observed page, or one action and
its result. ``StepAction`` includes ``observe`` alongside the three browser actions
because the run's first step is a plain look at the target — it is history, but it is
not something the model "did".

``observation`` is optional because a step that failed may have no page left to
describe (a crashed renderer, a navigation the policy blocked). An absent
observation is itself evidence: it says the page was not readable.
"""

from datetime import datetime
from typing import Literal
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field

from app.schemas.observation import PageObservation
from app.schemas.session import SessionResponse

StepAction = Literal["observe", "click", "fill", "press"]

TerminalStatus = Literal["completed", "failed", "cancelled"]


class SessionStepResponse(BaseModel):
    """One stored step, as returned by the API."""

    index: int
    action: StepAction
    target: str | None = None
    value_length: int | None = None
    duration_ms: int
    observation: PageObservation | None = None
    error: str | None = None
    case_id: UUID | None = Field(
        default=None,
        description=(
            "The planned case this step served, when the run was driving a stored plan."
        ),
    )
    created_at: datetime


class SessionRunResponse(BaseModel):
    """The result of starting a run: the session's new state and its first step."""

    session: SessionResponse
    step: SessionStepResponse


class SessionFinish(BaseModel):
    """Body of ``POST /api/v1/sessions/{id}/finish``."""

    model_config = ConfigDict(extra="forbid")

    status: TerminalStatus
