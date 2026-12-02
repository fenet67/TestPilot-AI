"""Tests for the persistence seam itself.

The endpoint tests in ``test_sessions.py`` prove the API contract; these prove
that the contract is backed by rows, not by process memory. The fixture supplies
SQLite, but the service, the model and the queries are the same code that runs
against PostgreSQL — only the connection differs.
"""

from uuid import uuid4

import pytest
from sqlalchemy import func, select
from sqlalchemy.orm import Session, sessionmaker

from app.core.exceptions import InvalidTargetError, SessionNotFoundError
from app.models import TestingSession
from app.schemas.session import SessionCreate, SessionStatus
from app.services.sessions import SessionService

OBJECTIVE = "A visitor can open the pricing page and see the plans"


def _service(factory: sessionmaker[Session]) -> SessionService:
    return SessionService(factory)


def test_create_session_writes_a_row(session_factory: sessionmaker[Session]) -> None:
    created = _service(session_factory).create_session(
        SessionCreate(url="https://example.com/pricing", objective=OBJECTIVE)
    )

    with session_factory() as db:
        rows = db.scalars(select(TestingSession)).all()

    assert len(rows) == 1
    assert rows[0].id == created.id
    assert rows[0].status is SessionStatus.CREATED
    assert rows[0].max_steps == created.limits.max_steps


def test_session_survives_a_new_service_instance(
    session_factory: sessionmaker[Session],
) -> None:
    """A second service, as after a restart, reads the row the first one wrote."""
    created = _service(session_factory).create_session(
        SessionCreate(url="https://example.com/", objective=OBJECTIVE)
    )

    reopened = _service(session_factory).get_session(created.id)

    assert reopened == created


def test_list_sessions_returns_persisted_rows_newest_first(
    session_factory: sessionmaker[Session],
) -> None:
    service = _service(session_factory)
    first = service.create_session(
        SessionCreate(url="https://example.com/one", objective=OBJECTIVE)
    )
    second = service.create_session(
        SessionCreate(url="https://example.com/two", objective=OBJECTIVE)
    )

    with session_factory() as db:
        count = db.scalar(select(func.count()).select_from(TestingSession))

    assert count == 2
    assert [item.id for item in service.list_sessions()] == [second.id, first.id]


def test_missing_row_raises_not_found(session_factory: sessionmaker[Session]) -> None:
    with pytest.raises(SessionNotFoundError):
        _service(session_factory).get_session(uuid4())


def test_target_policy_runs_before_any_row_is_written(
    session_factory: sessionmaker[Session],
) -> None:
    """A refused target must not leave a row behind on a failed insert path."""
    with pytest.raises(InvalidTargetError):
        _service(session_factory).create_session(
            SessionCreate(url="http://192.168.1.5/", objective=OBJECTIVE)
        )

    with session_factory() as db:
        assert db.scalar(select(func.count()).select_from(TestingSession)) == 0
