"""Schemas for the stored-result evaluation summary (Day 19).

The evaluation reads only rows the run already stored: sessions, the latest plan of
each session, its case verdicts and analyses, recorded steps and bug reports. It
calls no model and touches no page, so it works with no API key and after every
session has finished.

Two kinds of numbers travel together:

* **Outcome totals** — how many cases passed, failed or were skipped, and how many
  failures were classified into each class. They describe what the agent found.
* **Consistency checks** — rules every stored result must satisfy (a verdict cites a
  real step, a stored failure class equals the class its evidence proves, only failed
  cases carry an analysis, a bug report describes an analysed application bug). They
  describe whether the stored results can be trusted.

``pass_rate`` is ``passed / (passed + failed)``: a skipped case was not exercised, so
it is a coverage gap rather than a failure. ``None`` means no case has been decided
yet.
"""

from datetime import datetime
from typing import Literal
from uuid import UUID

from pydantic import BaseModel, Field

from app.schemas.plans import PlanStatus
from app.schemas.session import SessionStatus

CheckStatus = Literal["passed", "failed", "not_applicable"]


class EvaluationCheck(BaseModel):
    """One consistency rule checked across the stored rows."""

    id: str = Field(description="Stable name of the rule.")
    title: str = Field(description="The rule in one sentence.")
    status: CheckStatus = Field(
        description=(
            "'not_applicable' when there was nothing to check, 'failed' when at least "
            "one stored item broke the rule, otherwise 'passed'."
        )
    )
    checked: int = Field(ge=0, description="How many stored items were examined.")
    failures: int = Field(ge=0, description="How many of them broke the rule.")
    detail: str = Field(description="A sentence saying what was checked and what broke.")


class SessionEvaluation(BaseModel):
    """One session's latest-plan results and consistency summary."""

    session_id: UUID
    url: str
    objective: str
    session_status: SessionStatus
    plan_status: PlanStatus | None = Field(
        default=None, description="Derived status of the latest plan; null if never planned."
    )
    plan_version: int | None = Field(
        default=None, description="Version of the latest plan; null if never planned."
    )
    cases: int = Field(ge=0)
    passed: int = Field(ge=0)
    failed: int = Field(ge=0)
    skipped: int = Field(ge=0)
    pending: int = Field(ge=0)
    pass_rate: float | None = Field(
        default=None, description="passed / (passed + failed); null when nothing is decided."
    )
    analysed_failures: int = Field(ge=0, description="Failed cases with a stored class.")
    bug_reports: int = Field(ge=0)
    steps: int = Field(ge=0)
    knowledge_notes: int = Field(
        ge=0, description="Knowledge notes the latest plan prompt retrieved."
    )
    check_failures: int = Field(
        ge=0, description="How many consistency rules this session's rows broke."
    )


class EvaluationTotals(BaseModel):
    """Outcome totals over every session's latest plan."""

    sessions: int = Field(ge=0)
    planned_sessions: int = Field(ge=0)
    evaluated_plans: int = Field(
        ge=0, description="Latest plans with at least one decided case."
    )
    grounded_plans: int = Field(
        ge=0, description="Latest plans that retrieved at least one knowledge note."
    )
    cases: int = Field(ge=0)
    passed: int = Field(ge=0)
    failed: int = Field(ge=0)
    skipped: int = Field(ge=0)
    pending: int = Field(ge=0)
    pass_rate: float | None = Field(
        default=None, description="passed / (passed + failed); null when nothing is decided."
    )
    application_bugs: int = Field(ge=0)
    test_assumptions: int = Field(ge=0)
    automation_errors: int = Field(ge=0)
    unanalysed_failures: int = Field(ge=0)
    bug_reports: int = Field(ge=0)
    steps: int = Field(ge=0)


class EvaluationSummary(BaseModel):
    """The whole evaluation: totals, consistency checks and one row per session."""

    generated_at: datetime
    totals: EvaluationTotals
    checks: list[EvaluationCheck]
    sessions: list[SessionEvaluation]
