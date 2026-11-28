"""Structured browser evidence.

What the agent reads instead of a raw DOM dump: a bounded, JSON-safe description of
the page plus the failures the browser reported while loading it.

Every list is capped in the engine, so a hostile page with ten thousand buttons or a
console-error flood cannot blow up a prompt, a log line or a database row.
"""

from typing import Literal

from pydantic import BaseModel, Field


class ConsoleEntry(BaseModel):
    """An error the page produced.

    ``console`` is an explicit ``console.error(...)``; ``pageerror`` is an uncaught
    exception. They are kept apart because they usually have different owners.
    """

    source: Literal["console", "pageerror"]
    text: str


class FailedRequest(BaseModel):
    """A request the browser could not complete, or that the server answered 4xx/5xx."""

    url: str
    method: str
    status: int | None = Field(
        default=None, description="HTTP status, when the server did answer."
    )
    failure: str | None = Field(
        default=None,
        description="Network-level error, e.g. net::ERR_CONNECTION_REFUSED.",
    )


class DomSnapshot(BaseModel):
    """Compact, model-readable summary of the rendered page."""

    title: str
    headings: list[str]
    buttons: list[str]
    links: list[str]
    inputs: list[str]
    text_excerpt: str = Field(description="Whitespace-collapsed visible text, truncated.")


class PageObservation(BaseModel):
    """Everything the browser reported for one navigation."""

    requested_url: str
    final_url: str = Field(description="URL after redirects; differs when the page moved.")
    status: int | None = Field(description="HTTP status of the main document, if any.")
    duration_ms: int
    dom: DomSnapshot
    console_errors: list[ConsoleEntry]
    failed_requests: list[FailedRequest]
