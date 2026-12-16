"""Tests for Day 18: knowledge notes retrieved by similarity into the plan prompt.

No network and no key: ``FakeEmbedder`` turns text into a small keyword-count vector,
so retrieval is real (seeding, cosine ranking, limits) while the provider is
substituted. The plan integration test uses the real ``PlanService`` and the real
route with a fake structured model, exactly like the Day 10 tests.
"""

import contextlib
import json
from collections.abc import Callable, Iterator

import pytest
from fastapi.testclient import TestClient

from app.core.config import settings
from app.core.exceptions import (
    DuplicateKnowledgeNoteError,
    LLMRequestFailedError,
)
from app.llm.client import OpenAIResponsesClient
from app.llm.knowledge import MAX_PLAN_NOTES, SEED_NOTES
from app.main import app
from app.schemas.actions import ActionResult
from app.schemas.knowledge import KnowledgeNoteCreate
from app.schemas.observation import DomSnapshot, PageObservation
from app.services.knowledge import (
    KnowledgeService,
    _cosine,
    get_knowledge_service,
)
from app.services.planning import PlanService, get_plan_service
from app.services.runs import SessionRunService, get_run_service
from app.services.sessions import SessionService, get_session_service

KNOWLEDGE_URL = f"{settings.API_PREFIX}/knowledge"
SESSIONS_URL = f"{settings.API_PREFIX}/sessions"
TARGET = "https://example.com/shop"
OBJECTIVE = "A visitor can search for a product and see matching results"

# The dimensions the fake embedder counts. Only used to make similarity real
# without a provider; the real client returns the provider's vectors.
KEYWORDS = ("search", "form", "console", "navigation", "login", "empty", "disabled", "control")


def _vector(text: str) -> list[float]:
    lowered = text.lower()
    return [float(lowered.count(word)) for word in KEYWORDS]


class FakeEmbedder:
    """Deterministic keyword-count embeddings; records every batch it is given."""

    embedding_model = "fake-embedding"

    def __init__(self, failure: Exception | None = None) -> None:
        self._failure = failure
        self.calls: list[list[str]] = []

    async def embed(self, texts: list[str]) -> list[list[float]]:
        self.calls.append(list(texts))
        if self._failure is not None:
            raise self._failure
        return [_vector(text) for text in texts]


@pytest.fixture
def embedder() -> FakeEmbedder:
    return FakeEmbedder()


@pytest.fixture
def knowledge(session_factory, embedder) -> KnowledgeService:
    return KnowledgeService(session_factory=session_factory, client=embedder)


@pytest.mark.anyio
async def test_search_seeds_the_corpus_once_and_ranks_the_closest_note_first(
    knowledge: KnowledgeService, embedder: FakeEmbedder
) -> None:
    notes = await knowledge.search("Search for a product and see matching results")

    assert notes[0].title == "Search with and without results"
    assert len(notes) <= MAX_PLAN_NOTES
    assert all(note.source == "seed" for note in notes)
    # First call: one batch for the seed notes, one for the query.
    assert len(embedder.calls) == 2
    assert len(embedder.calls[0]) == len(SEED_NOTES)
    assert embedder.calls[1] == ["Search for a product and see matching results"]

    await knowledge.search("Search again")
    # Second call: the corpus is already stored, so only the query is embedded.
    assert len(embedder.calls) == 3
    assert embedder.calls[2] == ["Search again"]


@pytest.mark.anyio
async def test_search_returns_nothing_when_no_note_matches(
    knowledge: KnowledgeService,
) -> None:
    assert await knowledge.search("zzz qqq unrelated words") == []


@pytest.mark.anyio
async def test_search_with_a_failing_embedder_raises_502(
    session_factory,
) -> None:
    failing = FakeEmbedder(failure=LLMRequestFailedError("The embedding request failed."))
    service = KnowledgeService(session_factory=session_factory, client=failing)

    with pytest.raises(LLMRequestFailedError) as caught:
        await service.search("search products")

    assert caught.value.status_code == 502


@pytest.mark.anyio
async def test_list_notes_includes_the_seed_corpus_and_is_idempotent(
    knowledge: KnowledgeService, embedder: FakeEmbedder
) -> None:
    first = await knowledge.list_notes()
    second = await knowledge.list_notes()

    assert len(first) == len(SEED_NOTES)
    assert {note.title for note in first} == {title for title, _ in SEED_NOTES}
    assert len(second) == len(first)
    # Seeding embedded the corpus once; listing again made no embedding call.
    assert len(embedder.calls) == 1


@pytest.mark.anyio
async def test_operator_notes_are_stored_and_can_outrank_the_seed_notes(
    knowledge: KnowledgeService,
) -> None:
    note = await knowledge.add_note(
        KnowledgeNoteCreate(
            title="Checkout page help",
            content=(
                "A checkout form with an empty field should show a message near the field."
            ),
        )
    )

    assert note.source == "operator"
    assert note.embedding_model == "fake-embedding"
    listed = await knowledge.list_notes()
    assert len(listed) == len(SEED_NOTES) + 1

    notes = await knowledge.search("checkout form empty")
    assert notes[0].title == "Checkout page help"


@pytest.mark.anyio
async def test_a_duplicate_title_is_refused(knowledge: KnowledgeService) -> None:
    payload = KnowledgeNoteCreate(
        title=SEED_NOTES[0][0],
        content="A second note that reuses a title the corpus already stores.",
    )

    with pytest.raises(DuplicateKnowledgeNoteError) as caught:
        await knowledge.add_note(payload)

    assert caught.value.status_code == 409


@pytest.mark.anyio
async def test_a_note_embedded_by_another_model_is_not_ranked(
    session_factory, embedder: FakeEmbedder
) -> None:
    await embedder.embed(["seed"])
    service = KnowledgeService(session_factory=session_factory, client=embedder)
    # Seed with the fake model, then search with a client that names another model.
    await service.list_notes()

    class OtherModelEmbedder(FakeEmbedder):
        embedding_model = "other-embedding"

    other = OtherModelEmbedder()
    other_service = KnowledgeService(session_factory=session_factory, client=other)

    assert await other_service.search("search products") == []


def test_cosine_similarity_handles_edges() -> None:
    assert _cosine([1.0, 0.0], [1.0, 0.0]) == 1.0
    assert _cosine([1.0, 0.0], [0.0, 1.0]) == 0.0
    assert _cosine([], []) == 0.0
    assert _cosine([1.0, 0.0], [1.0, 0.0, 0.0]) == 0.0
    assert _cosine([0.0, 0.0], [1.0, 0.0]) == 0.0


@pytest.fixture
def api_client(
    session_factory, embedder: FakeEmbedder
) -> Iterator[tuple[TestClient, FakeEmbedder]]:
    with contextlib.ExitStack() as stack:
        service = KnowledgeService(session_factory=session_factory, client=embedder)
        app.dependency_overrides[get_knowledge_service] = lambda: service
        client = stack.enter_context(TestClient(app))
        yield client, embedder
    app.dependency_overrides.clear()


def test_post_stores_a_note_and_get_lists_it(api_client) -> None:
    client, _ = api_client

    created = client.post(
        KNOWLEDGE_URL,
        json={
            "title": "Slow spinners",
            "content": "A loading spinner that never ends on a short page is worth a finding.",
        },
    )

    assert created.status_code == 201
    body = created.json()
    assert body["title"] == "Slow spinners"
    assert body["source"] == "operator"
    assert body["embedding_model"] == "fake-embedding"
    assert "embedding" not in body

    listed = client.get(KNOWLEDGE_URL)
    assert listed.status_code == 200
    titles = [note["title"] for note in listed.json()]
    assert "Slow spinners" in titles


def test_post_refuses_a_duplicate_title_with_409(api_client) -> None:
    client, _ = api_client
    payload = {
        "title": SEED_NOTES[0][0],
        "content": "Trying to reuse a seed title should be refused by the API.",
    }

    response = client.post(KNOWLEDGE_URL, json=payload)

    assert response.status_code == 409


def test_post_refuses_a_too_short_content_with_422(api_client) -> None:
    client, _ = api_client

    response = client.post(KNOWLEDGE_URL, json={"title": "Too short", "content": "tiny"})

    assert response.status_code == 422


def test_the_api_answers_503_without_a_key(session_factory) -> None:
    unconfigured = OpenAIResponsesClient(api_key="")
    service = KnowledgeService(session_factory=session_factory, client=unconfigured)
    app.dependency_overrides[get_knowledge_service] = lambda: service
    try:
        with TestClient(app) as client:
            response = client.get(KNOWLEDGE_URL)
    finally:
        app.dependency_overrides.clear()

    assert response.status_code == 503


# -- the plan call receives the retrieved notes ------------------------------------


def _observation() -> PageObservation:
    return PageObservation(
        requested_url=TARGET,
        final_url=TARGET,
        status=200,
        duration_ms=12,
        dom=DomSnapshot(
            title="Fixture shop",
            headings=["Fixture shop"],
            buttons=["Search"],
            links=[],
            inputs=['input[text] "Search products"'],
            text_excerpt="Fixture page body",
        ),
        console_errors=[],
        failed_requests=[],
    )


class FakeEpisode:
    async def observe(self) -> PageObservation:
        return _observation()

    async def perform(self, action):
        return ActionResult(
            action=action.type,
            target=action.target,
            value_length=None,
            duration_ms=5,
            observation=_observation(),
        )

    async def close(self) -> None:
        pass


class FakeEngine:
    async def open_episode(self, url):
        return FakeEpisode()

    async def stop(self) -> None:
        pass


VALID_PLAN = {
    "summary": "Verify that a visitor can search the catalogue and see matching results.",
    "test_cases": [
        {
            "title": "Case 1",
            "goal": "Exercise the search box on the fixture page.",
            "expected_outcome": "The page shows the matching results.",
            "priority": "high",
        }
    ],
}


class FakeStructuredClient:
    model = "fake-model"

    def __init__(self, result: str) -> None:
        self._result = result
        self.requests: list[dict[str, object]] = []

    async def generate_structured(
        self, *, instructions, content, schema, schema_name
    ) -> str:
        self.requests.append(
            {
                "instructions": instructions,
                "content": content,
                "schema": schema,
                "schema_name": schema_name,
            }
        )
        return self._result


@pytest.fixture
def make_plan_client(
    session_factory,
) -> Iterator[Callable[..., tuple[TestClient, FakeStructuredClient]]]:
    with contextlib.ExitStack() as stack:

        def _make(
            *, with_knowledge: bool = True
        ) -> tuple[TestClient, FakeStructuredClient]:
            sessions = SessionService(session_factory)
            runs = SessionRunService(
                session_service=sessions,
                session_factory=session_factory,
                engine=FakeEngine(),  # type: ignore[arg-type]
            )
            fake = FakeStructuredClient(json.dumps(VALID_PLAN))
            plan_service = PlanService(
                session_service=sessions,
                run_service=runs,
                client=fake,  # type: ignore[arg-type]
                session_factory=session_factory,
                knowledge=(
                    KnowledgeService(
                        session_factory=session_factory, client=FakeEmbedder()
                    )
                    if with_knowledge
                    else None
                ),
            )
            app.dependency_overrides[get_session_service] = lambda: sessions
            app.dependency_overrides[get_run_service] = lambda: runs
            app.dependency_overrides[get_plan_service] = lambda: plan_service
            client = stack.enter_context(TestClient(app))
            return client, fake

        yield _make

    app.dependency_overrides.clear()


def _started_session(client: TestClient) -> str:
    created = client.post(SESSIONS_URL, json={"url": TARGET, "objective": OBJECTIVE})
    assert created.status_code == 201
    session_id = created.json()["id"]
    started = client.post(f"{SESSIONS_URL}/{session_id}/start")
    assert started.status_code == 201
    return session_id


def test_the_plan_prompt_receives_the_retrieved_notes_and_records_their_titles(
    make_plan_client,
) -> None:
    client, fake = make_plan_client()
    session_id = _started_session(client)

    response = client.post(f"{SESSIONS_URL}/{session_id}/plan")

    assert response.status_code == 200
    body = response.json()
    assert body["knowledge_note_titles"][0] == "Search with and without results"
    assert len(body["knowledge_note_titles"]) <= MAX_PLAN_NOTES

    payload = json.loads(fake.requests[0]["content"])
    assert payload["reference_notes"][0]["title"] == "Search with and without results"
    assert "search" in payload["reference_notes"][0]["content"].lower()

    # The stored plan keeps the same titles when it is read back.
    fetched = client.get(f"{SESSIONS_URL}/{session_id}/plan").json()
    assert fetched["knowledge_note_titles"] == body["knowledge_note_titles"]


def test_a_plan_without_knowledge_has_no_reference_notes(make_plan_client) -> None:
    client, fake = make_plan_client(with_knowledge=False)
    session_id = _started_session(client)

    response = client.post(f"{SESSIONS_URL}/{session_id}/plan")

    assert response.status_code == 200
    assert response.json()["knowledge_note_titles"] == []
    payload = json.loads(fake.requests[0]["content"])
    assert payload["reference_notes"] == []
