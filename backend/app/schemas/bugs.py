"""Schemas for a bug report.

A bug report is the last step of a failure: a case failed, its failure was
analysed, and the class was ``application_bug``. Only that class becomes a report,
because the other two describe the test or the tooling, not the site.

A report is assembled from stored evidence, never from a new model answer. The
title and the expected outcome come from the case, the analysis is the explanation
Day 14 stored, the severity is computed from the same evidence, and the
reproduction steps are the recorded actions. That is why a report can be rebuilt
without a key and after the session has finished.
"""

from datetime import datetime
from enum import StrEnum
from uuid import UUID

from pydantic import BaseModel, Field

MAX_BUG_TITLE_LENGTH = 120
MAX_BUG_TEXT_LENGTH = 1000
MAX_REPRODUCTION_STEPS = 20
MAX_REPRODUCTION_STEP_LENGTH = 200

# Severity is a property of the observed failure, not a promise about impact.
# ``critical`` needs a server error or an uncaught page exception; otherwise the
# case's own priority is the fallback.
class BugSeverity(StrEnum):
    """How serious the observed failure is."""

    CRITICAL = "critical"
    HIGH = "high"
    MEDIUM = "medium"
    LOW = "low"


class BugReport(BaseModel):
    """One application bug, as returned by the API."""

    id: UUID
    session_id: UUID
    plan_id: UUID
    case_id: UUID = Field(description="The planned case this report explains.")
    position: int = Field(ge=0, description="Zero-based order inside the plan.")
    title: str = Field(max_length=MAX_BUG_TITLE_LENGTH)
    severity: BugSeverity
    expected_behavior: str = Field(max_length=MAX_BUG_TEXT_LENGTH)
    actual_behavior: str = Field(
        max_length=MAX_BUG_TEXT_LENGTH,
        description="What the recorded observations showed, quoted from the steps.",
    )
    reproduction_steps: list[str] = Field(
        default_factory=list,
        max_length=MAX_REPRODUCTION_STEPS,
        description="The recorded actions that served the failed case, in order.",
    )
    evidence_step_indexes: list[int] = Field(
        default_factory=list, description="The steps this report is built from."
    )
    analysis: str = Field(
        max_length=MAX_BUG_TEXT_LENGTH,
        description="The explanation stored by the failure analysis.",
    )
    created_at: datetime


class SessionBugReportsResponse(BaseModel):
    """The bug reports generated from the latest plan's analysed application bugs."""

    session_id: UUID
    plan_id: UUID
    version: int = Field(description="The plan version the reports belong to.")
    reports: list[BugReport]
