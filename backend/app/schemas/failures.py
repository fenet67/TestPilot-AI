"""Schemas for analysing a failed case.

A failed verdict says a case was not met. It does not say *why*. That is what this
layer adds, and the split follows the project's rule that code decides and the model
explains:

* the **classification** is computed here, from the stored steps, by a pure function
  in ``app.services.failures`` — the model never chooses it;
* the **explanation** is written by the model from the evidence the run recorded, and
  is stored with the case so a report can quote it.

The classes are the three buckets the architecture has used since Day 1:

* ``application_bug`` — the site behaved incorrectly, for example a server error or an
  uncaught exception on the page;
* ``test_assumption`` — the plan expected something the page never showed, with no
  technical failure in the evidence;
* ``automation_error`` — the tooling could not carry out a step, for example a target
  that never became actionable.

Only ``application_bug`` can become a bug report later (Day 16), because the other two
are the test's problem, not the site's.
"""

from datetime import datetime
from enum import StrEnum
from uuid import UUID

from pydantic import BaseModel, Field

MAX_FAILURE_EXPLANATION_LENGTH = 500


class FailureClass(StrEnum):
    """Why a failed case failed."""

    APPLICATION_BUG = "application_bug"
    TEST_ASSUMPTION = "test_assumption"
    AUTOMATION_ERROR = "automation_error"


class CaseFailure(BaseModel):
    """One failed case, with the class the code chose and the model's explanation."""

    case_id: UUID
    position: int = Field(ge=0, description="Zero-based order inside the plan.")
    title: str
    classification: FailureClass
    explanation: str = Field(max_length=MAX_FAILURE_EXPLANATION_LENGTH)
    evidence_step_indexes: list[int] = Field(
        default_factory=list, description="Steps the verdict and the explanation rely on."
    )
    analyzed_at: datetime


class SessionFailuresResponse(BaseModel):
    """The result of analysing a plan's failed cases."""

    session_id: UUID
    plan_id: UUID
    version: int = Field(description="The plan version whose failures were analysed.")
    model: str = Field(description="The model that wrote the explanations.")
    failures: list[CaseFailure]
