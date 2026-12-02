"""Create the testing_sessions table.

Revision ID: 0001
Revises:
Create Date: 2026-12-02
"""

from collections.abc import Sequence

import sqlalchemy as sa

from alembic import op

revision: str = "0001"
down_revision: str | None = None
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.create_table(
        "testing_sessions",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("url", sa.String(length=2048), nullable=False),
        sa.Column("objective", sa.String(length=500), nullable=False),
        sa.Column(
            "status",
            sa.Enum(
                "created",
                "queued",
                "running",
                "completed",
                "failed",
                "cancelled",
                name="session_status",
                native_enum=False,
                length=20,
            ),
            nullable=False,
        ),
        sa.Column("max_steps", sa.Integer(), nullable=False),
        sa.Column("max_duration_seconds", sa.Integer(), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index(
        op.f("ix_testing_sessions_created_at"),
        "testing_sessions",
        ["created_at"],
        unique=False,
    )


def downgrade() -> None:
    op.drop_index(op.f("ix_testing_sessions_created_at"), table_name="testing_sessions")
    op.drop_table("testing_sessions")
