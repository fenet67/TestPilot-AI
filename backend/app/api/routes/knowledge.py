"""Knowledge note endpoints (Day 18).

Two thin routes over ``KnowledgeService``: list the notes (the seed corpus included)
and store one operator note. Storing embeds the text with the configured embedding
model, so it needs an API key and answers 503 without one.
"""

from typing import Annotated

from fastapi import APIRouter, Depends, status

from app.schemas.knowledge import KnowledgeNote, KnowledgeNoteCreate
from app.services.knowledge import KnowledgeService, get_knowledge_service

router = APIRouter(prefix="/knowledge", tags=["knowledge"])

KnowledgeDep = Annotated[KnowledgeService, Depends(get_knowledge_service)]


@router.get(
    "",
    response_model=list[KnowledgeNote],
    summary="List knowledge notes",
    description=(
        "Returns every stored knowledge note, ordered by title. The reviewed seed notes "
        "are embedded and stored on the first call."
    ),
    responses={
        502: {"description": "The embedding model failed"},
        503: {"description": "No model API key is configured"},
    },
)
async def list_notes(service: KnowledgeDep) -> list[KnowledgeNote]:
    return await service.list_notes()


@router.post(
    "",
    response_model=KnowledgeNote,
    status_code=status.HTTP_201_CREATED,
    summary="Add a knowledge note",
    description=(
        "Embeds the note with the configured embedding model and stores it. The plan "
        "call can then retrieve it as reference guidance."
    ),
    responses={
        409: {"description": "A note with this title already exists"},
        502: {"description": "The embedding model failed"},
        503: {"description": "No model API key is configured"},
    },
)
async def add_note(payload: KnowledgeNoteCreate, service: KnowledgeDep) -> KnowledgeNote:
    return await service.add_note(payload)
