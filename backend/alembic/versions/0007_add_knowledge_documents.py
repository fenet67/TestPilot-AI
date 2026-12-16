"""Create the knowledge_documents table and store retrieved note titles on plans.

Day 18 adds a small knowledge base of web-testing notes. Each note stores its text
and the embedding of that text as JSON; the corpus is small, so the ranking is a
cosine score computed by the service. ``session_plans.knowledge_note_titles`` records
which notes the plan prompt retrieved, so the plan says what it was grounded on.

Revision ID: 0007
Revises: 0006
Create Date: 2026-12-16
"""

from collections.abc import Sequence

import sqlalchemy as sa

from alembic import op

revision: str = "0007"
down_revision: str | None = "0006"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.create_table(
        "knowledge_documents",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("title", sa.String(length=120), nullable=False),
        sa.Column("content", sa.String(length=1200), nullable=False),
        sa.Column("source", sa.String(length=20), nullable=False),
        sa.Column("embedding", sa.JSON(), nullable=False),
        sa.Column("embedding_model", sa.String(length=100), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("title", name="uq_knowledge_documents_title"),
    )
    op.add_column(
        "session_plans",
        sa.Column("knowledge_note_titles", sa.JSON(), nullable=True),
    )


def downgrade() -> None:
    op.drop_column("session_plans", "knowledge_note_titles")
    op.drop_table("knowledge_documents")
