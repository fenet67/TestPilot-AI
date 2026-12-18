"""Create the run_jobs table.

Day 20 queues agent-loop calls for a Celery worker. One row per enqueued run: its
status (queued, running, succeeded, failed), the iteration cap it was asked for,
and how it ended. A partial unique index on ``session_id`` where the job is still
active keeps "one queued or running job per session" a database fact.

Revision ID: 0008
Revises: 0007
Create Date: 2026-12-18
"""

from collections.abc import Sequence

import sqlalchemy as sa

from alembic import op

revision: str = "0008"
down_revision: str | None = "0007"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

_ACTIVE_WHERE = sa.text("status IN ('queued', 'running')")


def upgrade() -> None:
    op.create_table(
        "run_jobs",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("session_id", sa.Uuid(), nullable=False),
        sa.Column("status", sa.String(length=20), nullable=False),
        sa.Column("max_iterations", sa.Integer(), nullable=False),
        sa.Column("stop_reason", sa.String(length=20), nullable=True),
        sa.Column("iterations", sa.Integer(), nullable=True),
        sa.Column("error", sa.String(length=500), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("started_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("finished_at", sa.DateTime(timezone=True), nullable=True),
        sa.ForeignKeyConstraint(
            ["session_id"], ["testing_sessions.id"], ondelete="CASCADE"
        ),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index(
        op.f("ix_run_jobs_session_id"), "run_jobs", ["session_id"], unique=False
    )
    op.create_index(op.f("ix_run_jobs_status"), "run_jobs", ["status"], unique=False)
    op.create_index(
        op.f("ix_run_jobs_created_at"), "run_jobs", ["created_at"], unique=False
    )
    op.create_index(
        "uq_run_jobs_active_session",
        "run_jobs",
        ["session_id"],
        unique=True,
        sqlite_where=_ACTIVE_WHERE,
        postgresql_where=_ACTIVE_WHERE,
    )


def downgrade() -> None:
    op.drop_index("uq_run_jobs_active_session", table_name="run_jobs")
    op.drop_index(op.f("ix_run_jobs_created_at"), table_name="run_jobs")
    op.drop_index(op.f("ix_run_jobs_status"), table_name="run_jobs")
    op.drop_index(op.f("ix_run_jobs_session_id"), table_name="run_jobs")
    op.drop_table("run_jobs")
