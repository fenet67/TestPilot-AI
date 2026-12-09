"""Schemas for one model decision.

A decision is the model's *proposal*, not an executed step: ``kind="action"`` carries
one already-validated :data:`BrowserAction`, ``kind="finish"`` carries the status the
run should end with, and ``kind="next_case"`` says the current planned case is done.
Keeping them apart means a decision can be shown, logged and tested without touching
the page — and Day 9 can execute it only after the same checks the HTTP API applies.

``next_case`` is not a verdict: the model says "move on", this process records it, and
the case's passed/failed/skipped status still comes from evidence in Day 11's evaluator.

``reason`` is required on both kinds because a proposal without a rationale is not
reviewable. It is capped rather than rejected: a long rationale is harmless and
truncating it beats failing a whole decision over prose.
"""

from typing import Literal
from uuid import UUID

from pydantic import BaseModel, Field

from app.schemas.actions import BrowserAction
from app.schemas.steps import TerminalStatus

MAX_REASON_LENGTH = 500
MAX_SUMMARY_LENGTH = 1_000

DecisionKind = Literal["action", "finish", "next_case"]


class AgentDecision(BaseModel):
    """What the model wants to do next, in the API's own vocabulary."""

    kind: DecisionKind = Field(
        description="'action' to perform a browser action, 'finish' to end the run."
    )
    reason: str = Field(
        max_length=MAX_REASON_LENGTH,
        description="The model's rationale for this decision.",
    )
    action: BrowserAction | None = Field(
        default=None, description="The validated action; present only when kind='action'."
    )
    status: TerminalStatus | None = Field(
        default=None,
        description="The status to finish with; present only when kind='finish'.",
    )
    summary: str | None = Field(
        default=None, max_length=MAX_SUMMARY_LENGTH, description="What was observed."
    )


class SessionDecisionResponse(BaseModel):
    """The result of asking the model for one decision."""

    session_id: UUID
    model: str = Field(description="The model that produced the decision.")
    steps_considered: int = Field(
        description="How many stored steps were available when the decision was made."
    )
    decision: AgentDecision
