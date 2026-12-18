"""The Celery application the worker process serves (Day 20).

Redis is the broker only: no task results are stored there, because a job's state
lives in the ``run_jobs`` table. A worker claims one job at a time
(``worker_prefetch_multiplier=1``) and acknowledges it only after the task returns
(``task_acks_late``), so a worker that dies mid-run leaves the job row ``running``
for an operator to see, instead of silently losing it.

Importing this module needs no running Redis: Celery connects lazily.

Run the worker from ``backend/``:

    celery -A app.workers.celery_app:celery_app worker --loglevel=info --concurrency=1
"""

from celery import Celery

from app.core.config import settings

celery_app = Celery(
    "testpilot",
    broker=settings.REDIS_URL,
    include=["app.workers.tasks"],
)

celery_app.conf.update(
    task_default_queue="runs",
    task_serializer="json",
    accept_content=["json"],
    task_acks_late=True,
    worker_prefetch_multiplier=1,
    broker_connection_retry_on_startup=True,
    timezone="UTC",
    enable_utc=True,
)
