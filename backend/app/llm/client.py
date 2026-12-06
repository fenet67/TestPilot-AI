"""The one module that talks to OpenAI.

``DecisionClient`` is the seam the planner depends on, and it has a deliberately tiny
surface: send instructions, a user payload and a list of tools; get back one tool call.
That is all the loop needs, and it is enough to substitute a fake in tests without a
network, an API key or a cent of spend.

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
        self._client: AsyncOpenAI | None = None

    @property
    def model(self) -> str:
        return self._model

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
