"""The ``bug_reports`` table.

One row per analysed ``application_bug`` case. A report is not a copy of the case
row: it freezes the facts a person needs to reproduce and triage the bug — title,
severity, expected and actual behaviour, reproduction steps and the steps it was
built from.

``case_id`` is unique: regenerating a report for the same case updates that row
instead of adding a second one. The row is deleted when a new evaluation replaces
the verdict, because a report explains a result that would no longer exist.

Column types stay portable (``Uuid``, ``String``, ``JSON``, ``DateTime``) so the
same model runs on PostgreSQL in development and SQLite in the test suite.
"""

from datetime import datetime
from uuid import UUID

from sqlalchemy import JSON, DateTime, Enum, ForeignKey, Integer, String, Uuid
from sqlalchemy.orm import Mapped, mapped_column

from app.db.base import Base
from app.schemas.bugs import BugSeverity


class BugReportRow(Base):
    """A stored bug report, built from one analysed application bug."""

    __tablename__ = "bug_reports"
    # Without this, pytest warns that it cannot collect the class as a test suite.
    __test__ = False

    id: Mapped[UUID] = mapped_column(Uuid(as_uuid=True), primary_key=True)
    session_id: Mapped[UUID] = mapped_column(
        ForeignKey("testing_sessions.id", ondelete="CASCADE"), nullable=False, index=True
    )
    plan_id: Mapped[UUID] = mapped_column(
        ForeignKey("session_plans.id", ondelete="CASCADE"), nullable=False, index=True
    )
    # One report per case; a regenerated report replaces the old one.
    case_id: Mapped[UUID] = mapped_column(
        ForeignKey("session_test_cases.id", ondelete="CASCADE"),
        nullable=False,
        unique=True,
    )
    position: Mapped[int] = mapped_column(Integer, nullable=False)
    title: Mapped[str] = mapped_column(String(120), nullable=False)
    severity: Mapped[BugSeverity] = mapped_column(
        Enum(
            BugSeverity,
            name="bug_severity",
            native_enum=False,
            length=10,
            values_callable=lambda enum: [member.value for member in enum],
        ),
        nullable=False,
    )
    expected_behavior: Mapped[str] = mapped_column(String(1000), nullable=False)
    actual_behavior: Mapped[str] = mapped_column(String(1000), nullable=False)
    reproduction_steps: Mapped[list[str]] = mapped_column(JSON, nullable=False)
    evidence_step_indexes: Mapped[list[int]] = mapped_column(JSON, nullable=False)
    analysis: Mapped[str] = mapped_column(String(1000), nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)

    def __repr__(self) -> str:
        return f"BugReportRow(case_id={self.case_id!r}, severity={self.severity!r})"
