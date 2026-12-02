"""Engine and session factory — the app's single database entry point.

Creating an engine does not open a connection, so importing this module is cheap
and does not require PostgreSQL to be running. Connections are opened on first
use and recycled if the server dropped them (``pool_pre_ping``), which is the
usual failure mode for a long-running dev server.

The engine is built from ``DATABASE_URL``. Tests never touch it: they override
the service dependency with their own in-memory engine, so the suite does not
need a running database.
"""

from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker

from app.core.config import settings

engine = create_engine(
    settings.DATABASE_URL,
    pool_pre_ping=True,
    echo=settings.DB_ECHO,
)

# ``expire_on_commit=False`` keeps attribute values readable after a commit, so a
# service can build its response object without a second query. A request-scoped
# session is created with ``SessionFactory()`` and closed by the same context.
SessionFactory = sessionmaker(bind=engine, autoflush=False, expire_on_commit=False)
