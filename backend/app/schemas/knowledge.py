"""Schemas for the knowledge notes and the retrieval result.

A note is a short piece of testing guidance. ``KnowledgeNoteCreate`` is what an
operator sends to ``POST /knowledge``; ``KnowledgeNote`` is what the API returns. The
embedding vector is never part of the response: it is an internal detail and can be
long.

``RetrievedNote`` is the small shape the plan prompt receives: a title and the
content trimmed to the prompt budget.
"""

from datetime import datetime
from typing import Literal
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field

MAX_NOTE_TITLE_LENGTH = 120
MAX_NOTE_CONTENT_LENGTH = 1200
MIN_NOTE_TITLE_LENGTH = 3
MIN_NOTE_CONTENT_LENGTH = 20

NoteSource = Literal["seed", "operator"]


class KnowledgeNoteCreate(BaseModel):
    """An operator-supplied note to embed and store."""

    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)

    title: str = Field(
        min_length=MIN_NOTE_TITLE_LENGTH,
        max_length=MAX_NOTE_TITLE_LENGTH,
        description="Short, unique name for the note.",
    )
    content: str = Field(
        min_length=MIN_NOTE_CONTENT_LENGTH,
        max_length=MAX_NOTE_CONTENT_LENGTH,
        description="The guidance itself, a few sentences.",
    )


class KnowledgeNote(BaseModel):
    """A stored note as the API returns it (without its embedding)."""

    id: UUID
    title: str
    content: str
    source: NoteSource
    embedding_model: str = Field(description="The model that embedded this note.")
    created_at: datetime
