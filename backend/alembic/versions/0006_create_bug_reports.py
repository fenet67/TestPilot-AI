"""Create the bug_reports table.

Day 16 turns an analysed ``application_bug`` failure into a structured report.
Each report belongs to one case, so ``case_id`` is unique: regenerating a report
updates that row instead of adding a second one. The row is deleted when a new
evaluation replaces the verdict, because it would explain a result that no longer
exists.

Revision ID: 0006
Revises: 0005
Create Date: 2026-12-13
"""

from collections.abc import Sequence

import sqlalchemy as sa

from alembic import op

revision: str = "0006"
down_revision: str | None = "0005"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.create_table(
        "bug_reports",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("session_id", sa.Uuid(), nullable=False),
        sa.Column("plan_id", sa.Uuid(), nullable=False),
        sa.Column("case_id", sa.Uuid(), nullable=False),
        sa.Column("position", sa.Integer(), nullable=False),
        sa.Column("title", sa.String(length=120), nullable=False),
        sa.Column("severity", sa.String(length=10), nullable=False),
        sa.Column("expected_behavior", sa.String(length=1000), nullable=False),
        sa.Column("actual_behavior", sa.String(length=1000), nullable=False),
        sa.Column("reproduction_steps", sa.JSON(), nullable=False),
        sa.Column("evidence_step_indexes", sa.JSON(), nullable=False),
        sa.Column("analysis", sa.String(length=1000), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.ForeignKeyConstraint(
            ["session_id"], ["testing_sessions.id"], ondelete="CASCADE"
        ),
        sa.ForeignKeyConstraint(
            ["plan_id"], ["session_plans.id"], ondelete="CASCADE"
        ),
        sa.ForeignKeyConstraint(
            ["case_id"], ["session_test_cases.id"], ondelete="CASCADE"
        ),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("case_id", name="uq_bug_reports_case_id"),
    )
    op.create_index(
        op.f("ix_bug_reports_session_id"), "bug_reports", ["session_id"], unique=False
    )
    op.create_index(
        op.f("ix_bug_reports_plan_id"), "bug_reports", ["plan_id"], unique=False
    )


def downgrade() -> None:
    op.drop_index(op.f("ix_bug_reports_plan_id"), table_name="bug_reports")
    op.drop_index(op.f("ix_bug_reports_session_id"), table_name="bug_reports")
    op.drop_table("bug_reports")
