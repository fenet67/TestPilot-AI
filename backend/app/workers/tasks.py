"""Celery task for one run job (Day 20).

The task body composes the worker process's own services and calls
:func:`app.workers.runner.execute` inside ``asyncio.run`` — the loop is async
because it drives Playwright, while Celery tasks are synchronous.

Services are imported inside the task so that importing the Celery app stays cheap,
and so a prefork worker builds its database engine and browser after the fork.
"""

import asyncio
from uuid import UUID

from app.workers.celery_app import celery_app


@celery_app.task(name="app.workers.tasks.execute_run_job")
def execute_run_job(job_id: str) -> None:
    """Run one queued job by its stored id."""
    from app.browser.engine import get_browser_engine
    from app.services.agent_loop import get_agent_loop
    from app.services.jobs import get_job_service
    from app.services.runs import get_run_service
    from app.workers.runner import execute

    asyncio.run(
        execute(
            UUID(job_id),
            jobs=get_job_service(),
            loop=get_agent_loop(),
            runs=get_run_service(),
            engine=get_browser_engine(),
        )
    )
