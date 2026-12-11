"""Schemas for one agent-loop invocation.

The loop is a *report of what happened*, not just a final session: an operator needs
to see which decisions were taken, what each one produced, and why the loop stopped.
That is why the response carries one entry per decision with its step, plus a closed
``stop_reason`` instead of leaving the client to infer the ending from the status.

``finished`` differs from the other three reasons: only the model's own ``finish``
yields a verdict (``completed``/``failed``). ``max_iterations`` and the two budgets
end a run that was neither verified nor disproved, so the loop closes it as
``cancelled``.

Day 12 adds ``cases``: the planned cases the loop worked through, in order, with how
many steps each one used and what moved the loop on. A case closed by ``step_cap`` was
not abandoned by the model — the loop took it away, so one case cannot eat the run.

Day 13 adds ``plan_version`` to each case and ``replans`` to the response. A case that
spends its allowance makes the loop ask for a revised plan, so one response can contain
cases from more than one version; saying which version each case came from keeps the
report readable without merging the two plans into a fiction.
"""

from typing import Literal
from uuid import UUID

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


class AgentLoopCase(BaseModel):
    """One planned case the loop worked through."""

    case_id: UUID
    position: int = Field(description="Zero-based order inside the plan.")
    title: str
    steps: int = Field(description="Performed steps attributed to this case.")
    plan_version: int = Field(
        description="The stored plan version this case belongs to."
    )
    closed_by: Literal["model", "step_cap"] = Field(
        description=(
            "'model' when the model called next_case, 'step_cap' when the loop moved "
            "on because the case had spent its own step allowance."
        )
    )


class AgentLoopResponse(BaseModel):
    """What the loop did, and why it stopped."""

    session: SessionResponse = Field(description="The session's state after the loop.")
    iterations: int = Field(description="How many decisions were taken.")
    stop_reason: StopReason
    plan_version: int | None = Field(
        default=None,
        description=(
            "The stored plan the loop ended on; null when the session has none. After "
            "a re-plan this is the new version, and each case says which one it came "
            "from."
        ),
    )
    replans: int = Field(
        default=0, description="How many times the loop asked for a revised plan."
    )
    cases: list[AgentLoopCase] = Field(
        default_factory=list, description="The planned cases that were closed, in order."
    )
    decisions: list[AgentLoopIteration]
