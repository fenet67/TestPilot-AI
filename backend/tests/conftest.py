"""Shared test fixtures.

The application is exercised in-process through Starlette's ``TestClient``: no
server, no ports and no network. Persistence is still real — every test gets its
own SQLite database, and the service under test is the same class that runs
against PostgreSQL. Only the session factory changes, which is exactly the seam
Day 6 introduced.
"""

from collections.abc import Iterator

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.orm import Session, sessionmaker
from sqlalchemy.pool import StaticPool

from app.db.base import Base
from app.main import app
from app.models import (  # noqa: F401  (registers tables)
    BugReportRow,
    KnowledgeDocumentRow,
    RunJobRow,
    SessionPlan,
    SessionStep,
    SessionTestCase,
    TestingSession,
)
from app.services.sessions import SessionService, get_session_service


@pytest.fixture
def anyio_backend() -> str:
    """Run ``@pytest.mark.anyio`` tests on asyncio only.

    anyio's pytest plugin defaults to asyncio *and* trio; the backend has no trio
    support, so only the asyncio loop should run.
    """
    return "asyncio"


@pytest.fixture
def session_factory() -> Iterator[sessionmaker[Session]]:
    """A real engine and schema, in memory, for one test.

    ``StaticPool`` keeps the single in-memory connection alive and shared, so the
    schema created here is the one the request's session sees. ``check_same_thread``
    is off because FastAPI runs sync endpoints in a worker thread.
    """
    engine = create_engine(
        "sqlite+pysqlite:///:memory:",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    Base.metadata.create_all(engine)
    factory = sessionmaker(bind=engine, autoflush=False, expire_on_commit=False)
    try:
        yield factory
    finally:
        engine.dispose()


@pytest.fixture
def client(session_factory: sessionmaker[Session]) -> Iterator[TestClient]:
    """A client whose session service writes to the test database."""
    app.dependency_overrides[get_session_service] = lambda: SessionService(session_factory)
    # Using TestClient as a context manager runs the app's lifespan hooks.
    with TestClient(app) as test_client:
        yield test_client
    app.dependency_overrides.clear()
