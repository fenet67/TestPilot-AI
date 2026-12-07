"""Schemas for a structured test plan.

A *plan* is the strategy a session should follow: a small ordered set of test cases,
each stating what to exercise and what the browser can observe to call it verified.
It is deliberately not a script — a case has no selectors and no fixed click
sequence, because the loop still decides each action from the live page.

The bounds are enforced here rather than in the JSON Schema sent to the provider.
Strict Structured Outputs supports only a subset of JSON Schema, where an unsupported
keyword is a request error; a Pydantic bound, by contrast, is checked on every answer
and cannot be skipped by a model that ignores the schema.
"""

from typing import Literal
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field

MAX_PLAN_CASES = 7
MAX_SUMMARY_LENGTH = 600
MAX_TITLE_LENGTH = 120
MAX_GOAL_LENGTH = 300
MAX_OUTCOME_LENGTH = 400

TestPriority = Literal["high", "medium", "low"]


class TestCase(BaseModel):
    """One case in a plan: what to verify, and what proves it."""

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
    """The model's whole answer: a summary and a bounded list of cases."""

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


class SessionPlanResponse(BaseModel):
    """The result of asking the model for a plan."""

    session_id: UUID
    model: str = Field(description="The model that produced the plan.")
    plan: TestPlan
