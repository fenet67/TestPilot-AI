"""Validated browser actions.

The agent does not get "run this JavaScript" or "click whatever you find". It gets
exactly three capabilities, each a typed object with its own fields, its own bounded
timeout and a target drawn from the Day 3 snapshot:

* :class:`ClickAction` — one click on one element.
* :class:`FillAction` — replace one input's value with text.
* :class:`PressAction` — one key (optionally a chord) on an element, or on the page.

Two design rules matter:

1. **A closed union with a discriminator.** ``type`` is a literal, so an action that
   arrives from JSON parses to exactly one class or fails validation. There is no
   "anything else" branch a model could reach.
2. **The action does not record the filled value.** :class:`ActionResult` records how
   many characters were typed but never the text, because a password field is a normal
   thing to fill and evidence gets stored and later sent to an LLM. (If the page itself
   echoes the text into its DOM, that echo legitimately appears in the observation.)

Timeouts are per action and per request: an element that never becomes actionable
should fail one action in seconds, not hold a whole run hostage.
"""

from typing import Annotated, Literal

from pydantic import BaseModel, Field, field_validator

from app.core.keyboard import parse_key
from app.core.targets import MAX_TARGET_LENGTH, parse_target
from app.schemas.observation import PageObservation

DEFAULT_ACTION_TIMEOUT_MS = 5_000
MIN_ACTION_TIMEOUT_MS = 250
MAX_ACTION_TIMEOUT_MS = 15_000
MAX_FILL_LENGTH = 2_000

ActionType = Literal["click", "fill", "press"]

_TARGET_DESCRIPTION = (
    "Element to act on, as 'kind=value' with kind one of text, css, label or "
    "placeholder — e.g. 'text=Add to cart' or 'placeholder=Search products'."
)


def _validate_target(value: str) -> str:
    """Raise a readable error unless ``value`` follows the target grammar."""
    parse_target(value)  # raises ValueError with a message for the model to read
    return value


class _ActionBase(BaseModel):
    """Fields every action shares: an idempotent name and its own deadline."""

    timeout_ms: int = Field(
        default=DEFAULT_ACTION_TIMEOUT_MS,
        ge=MIN_ACTION_TIMEOUT_MS,
        le=MAX_ACTION_TIMEOUT_MS,
        description="How long this single action may wait for the element.",
    )


class ClickAction(_ActionBase):
    """Click one element once."""

    type: Literal["click"] = "click"
    target: str = Field(max_length=MAX_TARGET_LENGTH, description=_TARGET_DESCRIPTION)

    _check_target = field_validator("target")(_validate_target)


class FillAction(_ActionBase):
    """Replace the value of one input, textarea or contenteditable element."""

    type: Literal["fill"] = "fill"
    target: str = Field(max_length=MAX_TARGET_LENGTH, description=_TARGET_DESCRIPTION)
    value: str = Field(
        max_length=MAX_FILL_LENGTH,
        description="Text to enter. Never stored in the evidence that is returned.",
    )

    _check_target = field_validator("target")(_validate_target)


class PressAction(_ActionBase):
    """Press one key, or a modifier chord, on an element or on the page itself."""

    type: Literal["press"] = "press"
    key: str = Field(
        max_length=40,
        description="A named key (Enter, Tab, Escape, ArrowDown…) with optional "
        "Control/Shift/Alt/Meta modifiers, e.g. 'Enter' or 'Control+a'.",
    )
    target: str | None = Field(
        default=None,
        max_length=MAX_TARGET_LENGTH,
        description="Element to focus first. Omit to press the key on the page body.",
    )

    @field_validator("key")
    @classmethod
    def _check_key(cls, value: str) -> str:
        return parse_key(value)

    @field_validator("target")
    @classmethod
    def _check_target(cls, value: str | None) -> str | None:
        return None if value is None else _validate_target(value)


# The closed set of things the agent may do to a page. Pydantic picks the member from
# the ``type`` field, so a malformed action fails validation instead of reaching the
# browser.
BrowserAction = Annotated[
    ClickAction | FillAction | PressAction, Field(discriminator="type")
]


class ActionResult(BaseModel):
    """One performed action and the page it left behind.

    ``duration_ms`` covers the action and its settle time, not the initial page load:
    ``observation.duration_ms`` already reports the whole episode.
    """

    action: ActionType
    target: str | None = Field(
        default=None, description="The target string, or None for a page-level press."
    )
    value_length: int | None = Field(
        default=None,
        description="Characters entered by a fill. The value itself is never recorded.",
    )
    duration_ms: int
    observation: PageObservation
