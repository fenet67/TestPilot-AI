"""The ``session_plans`` and ``session_test_cases`` tables.

A plan used to be a value returned straight to the caller. It is now a row, because a
result is only useful if it can be read after the run that produced it: a client asks
for a plan once, drives the run, then asks for the same plan with verdicts attached.

Two tables, not one JSON column:

* a *case* is a first-class thing — it is evaluated, cited by step index, analysed
  when it fails and later reported on, so its fields and status are queried, not just
  read whole;
* a plan is versioned. Re-planning a session appends version *n + 1* instead of
  overwriting version *n*, so a verdict always belongs to the plan it was derived
  from. ``(session_id, version)`` and ``(plan_id, position)`` are unique, which makes
  both orders database facts rather than conventions.

Evidence is stored as the step indexes the model cited, not as copies of the steps.
The steps already live in ``session_steps``; copying their text into a case would let
the two drift apart.

Column types stay portable (``Uuid``, ``String``, ``JSON``, ``DateTime``) so the same
models run on PostgreSQL in development and SQLite in the test suite.
"""

from datetime import datetime
from uuid import UUID

from sqlalchemy import (
    JSON,
    DateTime,
    Enum,
    ForeignKey,
    Integer,
    String,
    UniqueConstraint,
    Uuid,
)
from sqlalchemy.orm import Mapped, mapped_column

from app.db.base import Base
from app.schemas.failures import FailureClass
from app.schemas.plans import PlanCaseStatus


class SessionPlan(Base):
    """One version of a session's test plan."""

    __tablename__ = "session_plans"
    __table_args__ = (
        UniqueConstraint("session_id", "version", name="uq_session_plans_session_version"),
    )
    # Without this, pytest warns that it cannot collect the class as a test suite.
    __test__ = False

    id: Mapped[UUID] = mapped_column(Uuid(as_uuid=True), primary_key=True)
    session_id: Mapped[UUID] = mapped_column(
        ForeignKey("testing_sessions.id", ondelete="CASCADE"), nullable=False, index=True
    )
    version: Mapped[int] = mapped_column(Integer, nullable=False)
    summary: Mapped[str] = mapped_column(String(600), nullable=False)
    model: Mapped[str] = mapped_column(String(100), nullable=False)
    # Null until an evaluation has run; the generation model stays on ``model``.
    evaluated_by_model: Mapped[str | None] = mapped_column(String(100), nullable=True)
    # Day 18: titles of the knowledge notes the plan prompt retrieved. Null when the
    # plan was made before the knowledge base existed, or when no note matched.
    knowledge_note_titles: Mapped[list[str] | None] = mapped_column(JSON, nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)

    def __repr__(self) -> str:
        return f"SessionPlan(session_id={self.session_id!r}, version={self.version!r})"


class SessionTestCase(Base):
    """One planned case, with its verdict once evidence exists."""

    __tablename__ = "session_test_cases"
    __table_args__ = (
        UniqueConstraint("plan_id", "position", name="uq_session_test_cases_plan_position"),
    )
    # Without this, pytest warns that it cannot collect the class as a test suite.
    __test__ = False

    id: Mapped[UUID] = mapped_column(Uuid(as_uuid=True), primary_key=True)
    plan_id: Mapped[UUID] = mapped_column(
        ForeignKey("session_plans.id", ondelete="CASCADE"), nullable=False, index=True
    )
    position: Mapped[int] = mapped_column(Integer, nullable=False)
    title: Mapped[str] = mapped_column(String(120), nullable=False)
    goal: Mapped[str] = mapped_column(String(300), nullable=False)
    expected_outcome: Mapped[str] = mapped_column(String(400), nullable=False)
    priority: Mapped[str] = mapped_column(String(10), nullable=False)
    status: Mapped[PlanCaseStatus] = mapped_column(
        Enum(
            PlanCaseStatus,
            name="plan_case_status",
            native_enum=False,
            length=20,
            values_callable=lambda enum: [member.value for member in enum],
        ),
        nullable=False,
    )
    evidence_step_indexes: Mapped[list[int] | None] = mapped_column(JSON, nullable=True)
    note: Mapped[str | None] = mapped_column(String(500), nullable=True)
    evaluated_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True
    )
    # Day 14: why the case failed. The class is computed from the steps; the
    # explanation is written by the model. Both are cleared when a new verdict makes
    # the old analysis stale.
    failure_class: Mapped[FailureClass | None] = mapped_column(
        Enum(
            FailureClass,
            name="failure_class",
            native_enum=False,
            length=20,
            values_callable=lambda enum: [member.value for member in enum],
        ),
        nullable=True,
    )
    failure_explanation: Mapped[str | None] = mapped_column(String(500), nullable=True)
    failure_analyzed_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True
    )
    failure_analysis_model: Mapped[str | None] = mapped_column(
        String(100), nullable=True
    )

    def __repr__(self) -> str:
        return (
            f"SessionTestCase(plan_id={self.plan_id!r}, position={self.position!r}, "
            f"status={self.status!r})"
        )
