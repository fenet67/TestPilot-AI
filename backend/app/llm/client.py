"""The one module that talks to OpenAI.

``DecisionClient`` is the seam the planner depends on, and it has a deliberately tiny
surface: send instructions, a user payload and a list of tools; get back one tool call.
That is all the loop needs, and it is enough to substitute a fake in tests without a
network, an API key or a cent of spend. ``StructuredClient`` is the second, equally
small seam: ask for one JSON object in a declared schema (Day 10's test plan) and get
back its text, validated by the caller.

``OpenAIResponsesClient`` implements it with the Responses API and ``store=False``:
the objective and page text are the user's data, so the request is not retained
server-side beyond the call. Function calling is used rather than free-form text, so
the model's output is arguments to one of four declared tools instead of prose a
parser would have to interpret. Those arguments are still treated as untrusted and
validated by ``app/llm/tools.py``.

No key is hard-coded and none is needed to import the app or run the tests: the client
raises :class:`LLMNotConfiguredError` (503) the first time it is used without one.
"""

import json
from dataclasses import dataclass
from typing import Any, Protocol

from openai import AsyncOpenAI, OpenAIError
from pydantic import SecretStr

from app.core.config import settings
from app.core.exceptions import (
    InvalidModelDecisionError,
    LLMNotConfiguredError,
    LLMRequestFailedError,
)


@dataclass(frozen=True)
class ToolCall:
    """One function call the model chose, still unvalidated."""

    name: str
    arguments: dict[str, Any]


class DecisionClient(Protocol):
    """What the planner needs from a model. Implemented by the OpenAI client and fakes."""

    @property
    def model(self) -> str: ...

    async def choose_tool(
        self,
        *,
        instructions: str,
        content: str,
        tools: list[dict[str, Any]],
    ) -> ToolCall: ...


class StructuredClient(Protocol):
    """What the plan service needs: one JSON answer in a declared shape.

    The raw text is returned rather than a parsed object so validation stays in
    ``app/llm/plans.py``, where it can be tested without a provider.
    """

    @property
    def model(self) -> str: ...

    async def generate_structured(
        self,
        *,
        instructions: str,
        content: str,
        schema: dict[str, object],
        schema_name: str,
    ) -> str: ...


class EmbeddingClient(Protocol):
    """What the knowledge service needs: one vector per text (Day 18).

    ``embedding_model`` travels with every stored vector: two models produce
    vectors that cannot be compared, so the retrieval skips a note embedded by a
    different model instead of scoring it silently.
    """

    @property
    def embedding_model(self) -> str: ...

    async def embed(self, texts: list[str]) -> list[list[float]]: ...


class OpenAIResponsesClient:
    """A Responses API client that always answers with one function call."""

    def __init__(
        self,
        *,
        api_key: SecretStr | str | None = None,
        model: str | None = None,
        timeout_seconds: float | None = None,
        max_output_tokens: int | None = None,
    ) -> None:
        self._api_key = (
            api_key if api_key is not None else settings.OPENAI_API_KEY
        )
        self._model = model or settings.OPENAI_MODEL
        self._timeout = (
            timeout_seconds
            if timeout_seconds is not None
            else settings.OPENAI_TIMEOUT_SECONDS
        )
        self._max_output_tokens = (
            max_output_tokens
            if max_output_tokens is not None
            else settings.OPENAI_MAX_OUTPUT_TOKENS
        )
        # A plan is several cases of prose, so it needs its own, larger cap.
        self._plan_max_output_tokens = settings.OPENAI_PLAN_MAX_OUTPUT_TOKENS
        self._embedding_model = settings.OPENAI_EMBEDDING_MODEL
        self._client: AsyncOpenAI | None = None

    @property
    def model(self) -> str:
        return self._model

    @property
    def embedding_model(self) -> str:
        return self._embedding_model

    async def choose_tool(
        self,
        *,
        instructions: str,
        content: str,
        tools: list[dict[str, Any]],
    ) -> ToolCall:
        response = await self._create(instructions, content, tools)

        for item in response.output:
            if getattr(item, "type", None) != "function_call":
                continue
            return ToolCall(
                name=item.name,
                arguments=loads_arguments(item.arguments),
            )

        raise LLMRequestFailedError("The model returned no tool call.")

    async def generate_structured(
        self,
        *,
        instructions: str,
        content: str,
        schema: dict[str, object],
        schema_name: str,
    ) -> str:
        """Ask for one JSON object constrained by ``schema`` and return its text."""
        client = self._ensure_client()
        try:
            response = await client.responses.create(
                model=self._model,
                instructions=instructions,
                input=content,
                text={
                    "format": {
                        "type": "json_schema",
                        "name": schema_name,
                        "schema": schema,
                        "strict": True,
                    }
                },
                max_output_tokens=self._plan_max_output_tokens,
                store=False,
            )
        except OpenAIError as exc:
            raise LLMRequestFailedError(
                f"The model request failed ({type(exc).__name__})."
            ) from exc

        output = response.output_text
        if not output:
            raise LLMRequestFailedError("The model returned no structured output.")
        return output

    async def embed(self, texts: list[str]) -> list[list[float]]:
        """Embed ``texts`` and return one vector per text, in input order."""
        if not texts:
            return []
        client = self._ensure_client()
        try:
            response = await client.embeddings.create(
                model=self._embedding_model, input=texts
            )
        except OpenAIError as exc:
            raise LLMRequestFailedError(
                f"The embedding request failed ({type(exc).__name__})."
            ) from exc

        # The provider returns the items with an index; sort so the order is ours.
        ordered = sorted(response.data, key=lambda item: item.index)
        vectors = [list(item.embedding) for item in ordered]
        if len(vectors) != len(texts) or any(not vector for vector in vectors):
            raise LLMRequestFailedError(
                "The embedding response did not match the request."
            )
        return vectors

    def _ensure_client(self) -> AsyncOpenAI:
        """Build the SDK client on first use, or refuse with a clear 503."""
        if self._client is not None:
            return self._client

        key = self._api_key
        if isinstance(key, SecretStr):
            key = key.get_secret_value()
        key = (key or "").strip()
        if not key:
            raise LLMNotConfiguredError(
                "OPENAI_API_KEY is not set; the decision model is not configured."
            )

        # max_retries=1 bounds the cost of a flaky request; the SDK's default of 2
        # would quietly triple a failed call's spend.
        self._client = AsyncOpenAI(api_key=key, timeout=self._timeout, max_retries=1)
        return self._client

    async def _create(
        self, instructions: str, content: str, tools: list[dict[str, Any]]
    ):
        client = self._ensure_client()
        try:
            return await client.responses.create(
                model=self._model,
                instructions=instructions,
                input=content,
                tools=tools,
                tool_choice="required",
                parallel_tool_calls=False,
                max_output_tokens=self._max_output_tokens,
                store=False,
            )
        except OpenAIError as exc:
            # The exception's text can quote the request, and the request contains
            # page text. Report the failure class only.
            raise LLMRequestFailedError(
                f"The model request failed ({type(exc).__name__})."
            ) from exc


def loads_arguments(raw: str | None) -> dict[str, Any]:
    """Parse a function call's JSON arguments; refuse anything but an object."""
    if not raw:
        raise InvalidModelDecisionError("The model's tool call had no arguments.")
    try:
        parsed = json.loads(raw)
    except json.JSONDecodeError as exc:
        raise InvalidModelDecisionError(
            "The model's tool call arguments were not valid JSON."
        ) from exc
    if not isinstance(parsed, dict):
        raise InvalidModelDecisionError(
            "The model's tool call arguments were not a JSON object."
        )
    return parsed
