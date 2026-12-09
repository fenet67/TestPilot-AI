"""Create the session_plans and session_test_cases tables.

Revision ID: 0003
Revises: 0002
Create Date: 2026-12-09
"""

from collections.abc import Sequence

import sqlalchemy as sa

from alembic import op

revision: str = "0003"
down_revision: str | None = "0002"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.create_table(
        "session_plans",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("session_id", sa.Uuid(), nullable=False),
        sa.Column("version", sa.Integer(), nullable=False),
        sa.Column("summary", sa.String(length=600), nullable=False),
        sa.Column("model", sa.String(length=100), nullable=False),
        sa.Column("evaluated_by_model", sa.String(length=100), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.ForeignKeyConstraint(
            ["session_id"], ["testing_sessions.id"], ondelete="CASCADE"
        ),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint(
            "session_id", "version", name="uq_session_plans_session_version"
        ),
    )
    op.create_index(
        op.f("ix_session_plans_session_id"),
        "session_plans",
        ["session_id"],
        unique=False,
    )

    op.create_table(
        "session_test_cases",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("plan_id", sa.Uuid(), nullable=False),
        sa.Column("position", sa.Integer(), nullable=False),
        sa.Column("title", sa.String(length=120), nullable=False),
        sa.Column("goal", sa.String(length=300), nullable=False),
        sa.Column("expected_outcome", sa.String(length=400), nullable=False),
        sa.Column("priority", sa.String(length=10), nullable=False),
        sa.Column("status", sa.String(length=20), nullable=False),
        sa.Column("evidence_step_indexes", sa.JSON(), nullable=True),
        sa.Column("note", sa.String(length=500), nullable=True),
        sa.Column("evaluated_at", sa.DateTime(timezone=True), nullable=True),
        sa.ForeignKeyConstraint(["plan_id"], ["session_plans.id"], ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint(
            "plan_id", "position", name="uq_session_test_cases_plan_position"
        ),
    )
    op.create_index(
        op.f("ix_session_test_cases_plan_id"),
        "session_test_cases",
        ["plan_id"],
        unique=False,
    )


def downgrade() -> None:
    op.drop_index(
        op.f("ix_session_test_cases_plan_id"), table_name="session_test_cases"
    )
    op.drop_table("session_test_cases")
    op.drop_index(op.f("ix_session_plans_session_id"), table_name="session_plans")
    op.drop_table("session_plans")
