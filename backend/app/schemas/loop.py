"""Schemas for one agent-loop invocation.

The loop is a *report of what happened*, not just a final session: an operator needs
to see which decisions were taken, what each one produced, and why the loop stopped.
That is why the response carries one entry per decision with its step, plus a closed
``stop_reason`` instead of leaving the client to infer the ending from the status.

``finished`` differs from the other three reasons: only the model's own ``finish``
yields a verdict (``completed``/``failed``). ``max_iterations`` and the two budgets
end a run that was neither verified nor disproved, so the loop closes it as
``cancelled``.
"""

from typing import Literal

from pydantic import BaseModel, ConfigDict, Field

from app.schemas.decisions import AgentDecision
from app.schemas.session import SessionResponse
from app.schemas.steps import SessionStepResponse

DEFAULT_MAX_ITERATIONS = 10
MAX_MAX_ITERATIONS = 50

StopReason = Literal["finished", "max_iterations", "step_budget", "duration_budget"]


class AgentLoopRequest(BaseModel):
    """Body of ``POST /api/v1/sessions/{id}/run``. The body may be omitted."""

    model_config = ConfigDict(extra="forbid")

    max_iterations: int = Field(
        default=DEFAULT_MAX_ITERATIONS,
        ge=1,
        le=MAX_MAX_ITERATIONS,
        description=(
            "Maximum model decisions this call may take, independent of max_steps. "
            "A safety bound on requests, not on browser work."
        ),
    )


class AgentLoopIteration(BaseModel):
    """One decision the loop took and the step it produced."""

    iteration: int = Field(description="1-based position of this decision in the call.")
    decision: AgentDecision
    step: SessionStepResponse | None = Field(
        default=None,
        description="The step the action produced; None for a finish decision.",
    )


class AgentLoopResponse(BaseModel):
    """What the loop did, and why it stopped."""

    session: SessionResponse = Field(description="The session's state after the loop.")
    iterations: int = Field(description="How many decisions were taken.")
    stop_reason: StopReason
    decisions: list[AgentLoopIteration]
