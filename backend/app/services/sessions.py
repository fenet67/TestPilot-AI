"""Session service — the only place that creates or reads sessions.

Storage is PostgreSQL through a SQLAlchemy session factory. The service receives
the factory rather than importing the global engine so tests can bind it to their
own database, and so a future worker can use a different one if it ever needs to.

Nothing above this layer knows how a session is stored: routes and schemas only
see ``SessionResponse``. That is why Day 6 could replace the in-memory dict
without touching ``api/`` or ``schemas/``.
"""

from datetime import UTC, datetime
from uuid import UUID, uuid4

from sqlalchemy import select
from sqlalchemy.orm import Session, sessionmaker

from app.core.exceptions import SessionNotFoundError, SessionStateError
from app.core.url_policy import assert_target_is_allowed
from app.db.session import SessionFactory
from app.models.session import TestingSession
from app.schemas.session import SessionCreate, SessionLimits, SessionResponse, SessionStatus


class SessionService:
    """Creates, stores and retrieves testing sessions."""

    def __init__(self, session_factory: sessionmaker[Session]) -> None:
        self._session_factory = session_factory

    def create_session(self, payload: SessionCreate) -> SessionResponse:
        """Validate the target and persist a new session in the ``created`` state.

        The URL is checked here rather than in the schema because "not allowed by
        policy" is a refusal (400), not a malformed request (422). No network call
        happens yet — creating a session never touches the target.
        """
        assert_target_is_allowed(payload.url)

        now = datetime.now(UTC)
        record = TestingSession(
            id=uuid4(),
            url=str(payload.url),
            objective=payload.objective,
            status=SessionStatus.CREATED,
            max_steps=payload.limits.max_steps,
            max_duration_seconds=payload.limits.max_duration_seconds,
            created_at=now,
            updated_at=now,
        )

        # ``begin()`` commits on success and rolls back on any exception, so a
        # failed insert never leaves a half-written row behind.
        with self._session_factory.begin() as db:
            db.add(record)

        return _to_response(record)

    def set_status(self, session_id: UUID, status: SessionStatus) -> SessionResponse:
        """Move a session to ``status`` and return it.

        This is the only writer of ``status`` and ``updated_at``. A terminal session
        is final: re-opening a finished run would make its history a lie, so the
        transition is refused rather than silently applied.
        """
        with self._session_factory.begin() as db:
            record = db.get(TestingSession, session_id)
            if record is None:
                raise SessionNotFoundError(session_id)
            if record.status in _TERMINAL_STATUSES and status != record.status:
                raise SessionStateError(
                    f"Session '{session_id}' is already '{record.status}' and cannot "
                    f"become '{status}'."
                )
            record.status = status
            record.updated_at = datetime.now(UTC)
            db.flush()
            return _to_response(record)

    def get_session(self, session_id: UUID) -> SessionResponse:
        with self._session_factory() as db:
            record = db.get(TestingSession, session_id)
            if record is None:
                raise SessionNotFoundError(session_id)
            return _to_response(record)

    def list_sessions(self) -> list[SessionResponse]:
        """All sessions, newest first."""
        with self._session_factory() as db:
            records = db.scalars(
                select(TestingSession).order_by(TestingSession.created_at.desc())
            ).all()
            return [_to_response(record) for record in records]


# States from which a session can never move again.
_TERMINAL_STATUSES = frozenset(
    {SessionStatus.COMPLETED, SessionStatus.FAILED, SessionStatus.CANCELLED}
)


def _to_response(record: TestingSession) -> SessionResponse:
    """Map one row to the API contract.

    Keeping the mapping here — not on the model — means the ORM never imports
    schemas, and the database shape can change without leaking into responses.
    """
    return SessionResponse(
        id=record.id,
        url=record.url,
        objective=record.objective,
        status=record.status,
        limits=SessionLimits(
            max_steps=record.max_steps,
            max_duration_seconds=record.max_duration_seconds,
        ),
        created_at=_as_utc(record.created_at),
        updated_at=_as_utc(record.updated_at),
    )


def _as_utc(value: datetime) -> datetime:
    """Return a timezone-aware UTC datetime.

    PostgreSQL returns aware values for a ``timestamptz`` column, but SQLite (the
    test database) returns naive ones. Normalizing here — at the boundary — keeps
    the API contract identical on both, instead of letting a naive value become a
    timestamp without an offset in JSON.
    """
    if value.tzinfo is None:
        return value.replace(tzinfo=UTC)
    return value.astimezone(UTC)


_service = SessionService(session_factory=SessionFactory)


def get_session_service() -> SessionService:
    """FastAPI dependency.

    Indirection through a function lets tests override the dependency, and lets a
    future worker build a service bound to its own session factory.
    """
    return _service
