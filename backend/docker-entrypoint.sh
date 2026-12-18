#!/bin/sh
# Container entrypoint (Day 20).
# The API container runs migrations before starting (RUN_MIGRATIONS=1); the worker
# waits for the API to be healthy instead, so two processes never migrate at once.
set -e

if [ "${RUN_MIGRATIONS:-0}" = "1" ]; then
    python -m alembic upgrade head
fi

exec "$@"
