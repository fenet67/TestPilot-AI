"""FastAPI application entry point.

Run from the ``backend/`` directory:

    .venv/Scripts/python -m uvicorn app.main:app --reload --host 127.0.0.1 --port 8000
"""

from collections.abc import AsyncIterator
from contextlib import asynccontextmanager

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware

from app.api.errors import register_exception_handlers
from app.api.router import api_router
from app.browser.engine import get_browser_engine
from app.core.config import settings
from app.db.session import engine
from app.services.runs import get_run_service


@asynccontextmanager
async def lifespan(_app: FastAPI) -> AsyncIterator[None]:
    """Startup/shutdown hooks.

    Nothing is started here on purpose: Chromium takes about a second to launch and
    a session-creation request never needs it, so the engine starts on first use.
    What must happen here is the shutdown side — a browser left running would keep
    the process and its child processes alive, and open database connections would
    keep the pool's sockets alive with it.
    """
    yield
    # Order matters: episodes hold contexts owned by the engine, so they are closed
    # first, then the browser that runs them, then the database pool.
    await get_run_service().close_all()
    await get_browser_engine().stop()
    engine.dispose()


def create_app() -> FastAPI:
    """Application factory.

    Using a factory keeps the app importable and testable: tests can build a
    fresh instance, and configuration is read explicitly instead of at import
    side-effect time.
    """
    application = FastAPI(
        title=settings.PROJECT_NAME,
        version=settings.VERSION,
        description="Autonomous AI-powered software testing agent.",
        lifespan=lifespan,
    )

    # The frontend runs on a different origin (port 5173), so the browser needs
    # explicit permission to call this API. Origins come from configuration,
    # never from a wildcard.
    application.add_middleware(
        CORSMiddleware,
        allow_origins=settings.cors_origins,
        allow_credentials=True,
        allow_methods=["*"],
        allow_headers=["*"],
    )

    # Domain errors (invalid target, missing session) become consistent JSON
    # responses instead of 500s. Registered before the routes are mounted.
    register_exception_handlers(application)

    application.include_router(api_router, prefix=settings.API_PREFIX)
    return application


app = create_app()
