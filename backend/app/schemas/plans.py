"""Schemas for a structured test plan and its results.

A *plan* is the strategy a session should follow: a small ordered set of test cases,
each stating what to exercise and what the browser can observe to call it verified.
It is deliberately not a script — a case has no selectors and no fixed click
sequence, because the loop still decides each action from the live page.

``TestCase`` and ``TestPlan`` are the shape the *model* must produce. ``PlannedCase``
and ``PlanDetail`` are the shape the *API* returns: the same fields plus a stored case
id, its position, its verdict and the steps that support that verdict. Keeping the two
apart means a verdict can never be smuggled in as part of the model's plan.

The bounds are enforced here rather than in the JSON Schema sent to the provider.
Strict Structured Outputs supports only a subset of JSON Schema, where an unsupported
keyword is a request error; a Pydantic bound, by contrast, is checked on every answer
and cannot be skipped by a model that ignores the schema.
"""

from datetime import datetime
from enum import StrEnum
from typing import Literal
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field

from app.schemas.failures import FailureClass

MAX_PLAN_CASES = 7
MAX_SUMMARY_LENGTH = 600
MAX_TITLE_LENGTH = 120
MAX_GOAL_LENGTH = 300
MAX_OUTCOME_LENGTH = 400
MAX_NOTE_LENGTH = 500

TestPriority = Literal["high", "medium", "low"]

# The verdicts the model may return. ``pending`` is a stored state, never a model
# answer: a case starts pending and only an evaluation moves it.
CASE_VERDICTS: tuple[str, ...] = ("passed", "failed", "skipped")
CaseVerdict = Literal["passed", "failed", "skipped"]


class PlanCaseStatus(StrEnum):
    """Where a planned case stands."""

    PENDING = "pending"
    PASSED = "passed"
    FAILED = "failed"
    SKIPPED = "skipped"


class PlanStatus(StrEnum):
    """The derived state of a whole plan.

    It is never stored: it is computed from the case verdicts, so it cannot disagree
    with them.
    """

    PENDING = "pending"
    PARTIAL = "partial"
    PASSED = "passed"
    FAILED = "failed"


class TestCase(BaseModel):
    """One case in a plan: what to verify, and what proves it (model output)."""

    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)

    title: str = Field(
        min_length=3,
        max_length=MAX_TITLE_LENGTH,
        description="Short name for the case.",
    )
    goal: str = Field(
        min_length=5,
        max_length=MAX_GOAL_LENGTH,
        description="What the case exercises on the page.",
    )
    expected_outcome: str = Field(
        min_length=5,
        max_length=MAX_OUTCOME_LENGTH,
        description="The observable result that proves the case passed.",
    )
    priority: TestPriority = Field(
        description="'high' for the objective's core behaviour, 'low' for edge cases."
    )


class TestPlan(BaseModel):
    """The model's whole plan answer: a summary and a bounded list of cases."""

    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)

    summary: str = Field(
        min_length=5,
        max_length=MAX_SUMMARY_LENGTH,
        description="One or two sentences on the strategy.",
    )
    test_cases: list[TestCase] = Field(
        min_length=1,
        max_length=MAX_PLAN_CASES,
        description="Ordered from the most fundamental case to the most specific.",
    )


class PlannedCase(TestCase):
    """A stored case, with its identity and its verdict once evidence exists."""

    case_id: UUID
    position: int = Field(ge=0, description="Zero-based order inside the plan.")
    status: PlanCaseStatus
    evidence_step_indexes: list[int] = Field(
        default_factory=list, description="Steps the verdict relies on."
    )
    note: str | None = Field(default=None, max_length=MAX_NOTE_LENGTH)
    evaluated_at: datetime | None = None
    # Day 14: present once a failed case has been analysed. ``None`` means the case
    # was not failed, or has not been analysed yet.
    failure_class: FailureClass | None = None
    failure_explanation: str | None = None
    failure_analyzed_at: datetime | None = None


class PlanDetail(BaseModel):
    """A plan as returned by the API: its summary and its cases."""

    summary: str
    test_cases: list[PlannedCase]


class SessionPlanResponse(BaseModel):
    """The result of asking for a plan, or for the verdicts on one."""

    session_id: UUID
    plan_id: UUID
    version: int = Field(description="1 for the first plan, +1 for each re-plan.")
    status: PlanStatus = Field(description="Derived from the case verdicts.")
    model: str = Field(description="The model that produced the plan.")
    evaluated_by_model: str | None = Field(
        default=None, description="The model that judged the cases, if any."
    )
    plan: PlanDetail
    knowledge_note_titles: list[str] = Field(
        default_factory=list,
        description=(
            "Titles of the knowledge notes the plan prompt retrieved, best match first."
        ),
    )
    created_at: datetime
