"""Knowledge notes — the retrieval side of planning (Day 18).

Day 18 adds a small knowledge base of web-testing notes and asks the plan service to
retrieve the notes most similar to the objective and the observed page. The model
sees them as ``reference_notes`` next to the page, so a plan can lean on lessons this
project already wrote down instead of improvising every time.

Three choices keep it honest and small:

* **The corpus is code plus operator notes.** ``SEED_NOTES`` is reviewed in the
  repository; ``POST /knowledge`` adds a note. Both are embedded the same way, and the
  seed notes are inserted once, on first search or list.
* **Ranking is cosine similarity over stored vectors, computed here.** The table is
  small, so a Python score over rows is easier to test than a vector index, and it
  runs on SQLite as well as PostgreSQL.
* **Each note stores the model that embedded it.** Vectors from different models are
  not comparable, so a row embedded by another model is skipped in the ranking and
  keeps its text. Changing the embedding model means re-ingesting the corpus.
"""

import math
from collections.abc import Callable
from datetime import UTC, datetime
from uuid import uuid4

from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session, sessionmaker

from app.core.exceptions import DuplicateKnowledgeNoteError, LLMRequestFailedError
from app.db.session import SessionFactory
from app.llm.client import EmbeddingClient, OpenAIResponsesClient
from app.llm.knowledge import MAX_PLAN_NOTES, SEED_NOTES
from app.models.knowledge import KnowledgeDocumentRow
from app.schemas.knowledge import KnowledgeNote, KnowledgeNoteCreate
from app.services.sessions import _as_utc


class KnowledgeService:
    """Stores notes with their embeddings, and retrieves the closest ones."""

    def __init__(
        self,
        *,
        session_factory: sessionmaker[Session],
        client: EmbeddingClient,
        now: Callable[[], datetime] | None = None,
    ) -> None:
        self._session_factory = session_factory
        self._client = client
        self._now = now or (lambda: datetime.now(UTC))

    async def list_notes(self) -> list[KnowledgeNote]:
        """Every stored note, seed notes included, ordered by title."""
        await self._ensure_seeded()
        with self._session_factory() as db:
            rows = db.scalars(
                select(KnowledgeDocumentRow).order_by(KnowledgeDocumentRow.title)
            ).all()
            return [_to_note(row) for row in rows]

    async def add_note(self, payload: KnowledgeNoteCreate) -> KnowledgeNote:
        """Embed and store one operator note. A duplicate title is a 409.

        Seed titles count as taken even before the corpus has been seeded: otherwise an
        operator note could take a seed title and the seed note would never be stored.
        """
        if payload.title in {title for title, _ in SEED_NOTES}:
            raise DuplicateKnowledgeNoteError(payload.title)
        with self._session_factory() as db:
            existing = db.scalar(
                select(KnowledgeDocumentRow.id).where(
                    KnowledgeDocumentRow.title == payload.title
                )
            )
        if existing is not None:
            raise DuplicateKnowledgeNoteError(payload.title)

        vectors = await self._embed([_embedding_text(payload.title, payload.content)])
        row = KnowledgeDocumentRow(
            id=uuid4(),
            title=payload.title,
            content=payload.content,
            source="operator",
            embedding=vectors[0],
            embedding_model=self._client.embedding_model,
            created_at=self._now(),
        )
        try:
            with self._session_factory.begin() as db:
                db.add(row)
        except IntegrityError as exc:
            # Another request stored the same title between the check and the insert.
            raise DuplicateKnowledgeNoteError(payload.title) from exc
        return _to_note(row)

    async def search(self, query: str, *, limit: int = MAX_PLAN_NOTES) -> list[KnowledgeNote]:
        """The notes most similar to ``query``, best first; at most ``limit``.

        A note embedded by a different model is skipped, and so is a note whose
        cosine score is zero: no overlap means no evidence that it helps.
        """
        await self._ensure_seeded()
        if not query.strip():
            return []

        with self._session_factory() as db:
            rows = db.scalars(select(KnowledgeDocumentRow)).all()
        comparable = [
            row for row in rows if row.embedding_model == self._client.embedding_model
        ]
        if not comparable:
            return []

        query_vector = (await self._embed([query]))[0]
        scored = [
            (_cosine(query_vector, row.embedding), row) for row in comparable
        ]
        ranked = sorted(
            (item for item in scored if item[0] > 0),
            key=lambda item: (-item[0], item[1].title),
        )
        return [_to_note(row) for _, row in ranked[:limit]]

    async def _ensure_seeded(self) -> int:
        """Insert the seed notes that are not stored yet; return how many.

        Idempotent and cheap after the first call: existing titles take no embedding
        request. A concurrent first call that loses the unique-title race is harmless,
        so its ``IntegrityError`` is ignored.
        """
        with self._session_factory() as db:
            titles = set(db.scalars(select(KnowledgeDocumentRow.title)).all())
        missing = [(title, content) for title, content in SEED_NOTES if title not in titles]
        if not missing:
            return 0

        vectors = await self._embed(
            [_embedding_text(title, content) for title, content in missing]
        )
        now = self._now()
        model = self._client.embedding_model
        try:
            with self._session_factory.begin() as db:
                for (title, content), vector in zip(missing, vectors, strict=True):
                    db.add(
                        KnowledgeDocumentRow(
                            id=uuid4(),
                            title=title,
                            content=content,
                            source="seed",
                            embedding=vector,
                            embedding_model=model,
                            created_at=now,
                        )
                    )
        except IntegrityError:
            # Another request seeded the same titles first; the rows exist either way.
            pass
        return len(missing)

    async def _embed(self, texts: list[str]) -> list[list[float]]:
        """Embed ``texts`` and check that one non-empty vector came back for each."""
        vectors = await self._client.embed(texts)
        if len(vectors) != len(texts) or any(not vector for vector in vectors):
            raise LLMRequestFailedError(
                "The embedding response did not match the request."
            )
        return vectors


def _embedding_text(title: str, content: str) -> str:
    """The text a note is embedded as: its title and its content."""
    return f"{title}\n{content}"


def _cosine(a: list[float], b: list[float]) -> float:
    """Cosine similarity of two vectors; 0.0 when they cannot be compared."""
    if not a or len(a) != len(b):
        return 0.0
    dot = sum(x * y for x, y in zip(a, b, strict=True))
    norm_a = math.sqrt(sum(x * x for x in a))
    norm_b = math.sqrt(sum(y * y for y in b))
    if norm_a == 0 or norm_b == 0:
        return 0.0
    return dot / (norm_a * norm_b)


def _to_note(row: KnowledgeDocumentRow) -> KnowledgeNote:
    return KnowledgeNote(
        id=row.id,
        title=row.title,
        content=row.content,
        source=row.source,  # type: ignore[arg-type]  # bounded by the write paths
        embedding_model=row.embedding_model,
        created_at=_as_utc(row.created_at),
    )


_embedding_client = OpenAIResponsesClient()

_knowledge_service = KnowledgeService(
    session_factory=SessionFactory,
    client=_embedding_client,
)


def get_knowledge_service() -> KnowledgeService:
    """FastAPI dependency, overridable in tests."""
    return _knowledge_service
