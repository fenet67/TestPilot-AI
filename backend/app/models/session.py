"""The ``testing_sessions`` table.

One row per unit of work: "test this URL against this objective, under these
limits". Limits are stored as two columns rather than a JSON blob because they
are queried and bounded, and a session's budget is part of its identity.

The status is stored as its string value (``created``, ``running``…), not as a
PostgreSQL enum type: a string column keeps migrations and future status values
simple, while the Python enum still validates what can be written.

Column types are portable on purpose (``Uuid``, ``String``, ``Integer``,
``DateTime``), so the same model runs on PostgreSQL in development and on
SQLite in the test suite.
"""

from datetime import datetime
from uuid import UUID

from sqlalchemy import DateTime, Enum, Integer, String, Uuid
from sqlalchemy.orm import Mapped, mapped_column

from app.db.base import Base
from app.schemas.session import SessionStatus


class TestingSession(Base):
    """A persisted testing session."""

    __tablename__ = "testing_sessions"
    # Without this, pytest warns that it cannot collect the class as a test suite.
    __test__ = False

    id: Mapped[UUID] = mapped_column(Uuid(as_uuid=True), primary_key=True)
    url: Mapped[str] = mapped_column(String(2048), nullable=False)
    objective: Mapped[str] = mapped_column(String(500), nullable=False)
    status: Mapped[SessionStatus] = mapped_column(
        Enum(
            SessionStatus,
            name="session_status",
            native_enum=False,
            length=20,
            values_callable=lambda enum: [member.value for member in enum],
        ),
        nullable=False,
    )
    max_steps: Mapped[int] = mapped_column(Integer, nullable=False)
    max_duration_seconds: Mapped[int] = mapped_column(Integer, nullable=False)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, index=True
    )
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)

    def __repr__(self) -> str:
        # No url/objective text in logs by default; ids are enough to trace a row.
        return f"TestingSession(id={self.id!r}, status={self.status!r})"
