"""The ``session_steps`` table.

One row per thing the agent did to a session's page, in order. A step is written
*after* the browser has acted, so it is a record of what happened rather than an
intent: the first row is the observation of the target (``action = 'observe'``) and
every later row is one validated action plus the page it left behind.

Two deliberate choices:

* ``observation`` is a JSON document, not a separate normalised set of tables. The
  observation is evidence: it is written once, read whole, and never queried by
  field. Storing its shape as columns would freeze a schema that Day 8 still has to
  evolve, and the payload is already capped by the engine.
* ``step_index`` is unique per session. That makes the ordering a database fact
  instead of a convention, so two concurrent writes cannot produce an ambiguous
  history — the second one fails rather than silently interleaving.
* ``case_id`` (Day 12) says which planned case a step served. It is written by the
  loop, which knows the focus, rather than inferred later from the page — so the
  evidence for a case can be selected without guessing.

Column types stay portable (``Uuid``, ``String``, ``JSON``, ``DateTime``) so the same
model runs on PostgreSQL in development and SQLite in the test suite.
"""

from datetime import datetime
from typing import Any
from uuid import UUID

from sqlalchemy import JSON, DateTime, ForeignKey, Integer, String, UniqueConstraint, Uuid
from sqlalchemy.orm import Mapped, mapped_column

from app.db.base import Base


class SessionStep(Base):
    """One executed step of a testing session."""

    __tablename__ = "session_steps"
    __table_args__ = (
        UniqueConstraint("session_id", "step_index", name="uq_session_steps_session_index"),
    )
    # Without this, pytest warns that it cannot collect the class as a test suite.
    __test__ = False

    id: Mapped[UUID] = mapped_column(Uuid(as_uuid=True), primary_key=True)
    session_id: Mapped[UUID] = mapped_column(
        ForeignKey("testing_sessions.id", ondelete="CASCADE"), nullable=False, index=True
    )
    step_index: Mapped[int] = mapped_column(Integer, nullable=False)
    action: Mapped[str] = mapped_column(String(10), nullable=False)
    target: Mapped[str | None] = mapped_column(String(200), nullable=True)
    # Character count only: a filled password is never stored.
    value_length: Mapped[int | None] = mapped_column(Integer, nullable=True)
    duration_ms: Mapped[int] = mapped_column(Integer, nullable=False)
    observation: Mapped[dict[str, Any] | None] = mapped_column(JSON, nullable=True)
    error: Mapped[str | None] = mapped_column(String(500), nullable=True)
    # Which planned case this step served, when the run was driving a stored plan.
    # It is a plain nullable reference, not a foreign key: a plan row can only be
    # deleted together with its session, which deletes the steps too, so a dangling
    # id cannot happen — and a column without the constraint migrates on SQLite too.
    case_id: Mapped[UUID | None] = mapped_column(
        Uuid(as_uuid=True), nullable=True, index=True
    )
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)

    def __repr__(self) -> str:
        return f"SessionStep(session_id={self.session_id!r}, index={self.step_index!r})"
