"""Add session_steps.case_id.

Day 12 lets the loop follow a stored plan. Each performed step records which planned
case it served, so a case's evidence can be selected later without inferring it from
the page. The column is nullable: a step taken before a plan existed, or by a
manually stepped run, has no case.

No foreign key on purpose. A plan row can only disappear together with its session,
which cascades to the steps too, so the value cannot dangle; and a plain column is
one statement on both PostgreSQL and SQLite.

Revision ID: 0004
Revises: 0003
Create Date: 2026-12-09
"""

from collections.abc import Sequence

import sqlalchemy as sa

from alembic import op

revision: str = "0004"
down_revision: str | None = "0003"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.add_column(
        "session_steps", sa.Column("case_id", sa.Uuid(), nullable=True)
    )
    op.create_index(
        op.f("ix_session_steps_case_id"),
        "session_steps",
        ["case_id"],
        unique=False,
    )


def downgrade() -> None:
    op.drop_index(op.f("ix_session_steps_case_id"), table_name="session_steps")
    op.drop_column("session_steps", "case_id")
