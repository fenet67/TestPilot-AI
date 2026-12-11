"""Add failure analysis columns to session_test_cases.

Day 14 answers *why* a failed case failed. The class is computed from the stored
steps, and the explanation is written by the model; both belong to the case row, so
`GET /plan` can show them without a second model call.

The columns are nullable: a case that passed, is pending, or has not been analysed
has no failure analysis. A new evaluation clears them, because an explanation of a
verdict that no longer exists would be misleading.

Revision ID: 0005
Revises: 0004
Create Date: 2026-12-11
"""

from collections.abc import Sequence

import sqlalchemy as sa

from alembic import op

revision: str = "0005"
down_revision: str | None = "0004"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.add_column(
        "session_test_cases", sa.Column("failure_class", sa.String(length=20), nullable=True)
    )
    op.add_column(
        "session_test_cases",
        sa.Column("failure_explanation", sa.String(length=500), nullable=True),
    )
    op.add_column(
        "session_test_cases",
        sa.Column("failure_analyzed_at", sa.DateTime(timezone=True), nullable=True),
    )
    op.add_column(
        "session_test_cases",
        sa.Column("failure_analysis_model", sa.String(length=100), nullable=True),
    )


def downgrade() -> None:
    op.drop_column("session_test_cases", "failure_analysis_model")
    op.drop_column("session_test_cases", "failure_analyzed_at")
    op.drop_column("session_test_cases", "failure_explanation")
    op.drop_column("session_test_cases", "failure_class")
