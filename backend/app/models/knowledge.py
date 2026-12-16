"""The ``knowledge_documents`` table (Day 18).

A small knowledge base of black-box web-testing notes. ``/plan`` retrieves the notes
most similar to the objective and the observed page, so a plan can lean on lessons
this project already wrote down.

The embedding is stored as JSON, not a vector column: the corpus is small (the seed
notes plus operator notes), so ranking is a cosine score over the rows, and the same
model runs on PostgreSQL and on the SQLite test database. A vector index is the right
upgrade once the corpus is large enough to need one.
"""

from datetime import datetime
from uuid import UUID

from sqlalchemy import JSON, DateTime, String, Uuid
from sqlalchemy.orm import Mapped, mapped_column

from app.db.base import Base


class KnowledgeDocumentRow(Base):
    """One stored knowledge note and the embedding of its text."""

    __tablename__ = "knowledge_documents"

    id: Mapped[UUID] = mapped_column(Uuid(as_uuid=True), primary_key=True)
    title: Mapped[str] = mapped_column(String(120), nullable=False, unique=True)
    content: Mapped[str] = mapped_column(String(1200), nullable=False)
    # "seed" for the notes reviewed in app/llm/knowledge.py, "operator" for POST /knowledge.
    source: Mapped[str] = mapped_column(String(20), nullable=False)
    embedding: Mapped[list[float]] = mapped_column(JSON, nullable=False)
    embedding_model: Mapped[str] = mapped_column(String(100), nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)

    def __repr__(self) -> str:
        return f"KnowledgeDocumentRow(title={self.title!r}, source={self.source!r})"
