"""The tool contract the model chooses from, and the parser for what it sends back.

Function calling is a security boundary, not a convenience. The model's arguments
are untrusted input: they are JSON produced by a remote service, and every field is
checked here before anything reaches the browser. Concretely:

* The model may only call one of five named tools. Anything else is refused.
* The model cannot set a timeout. Timeouts are server-owned (``_ActionBase``), so a
  model cannot extend its own deadline.
* ``target`` and ``key`` go through the same Pydantic validators the HTTP API uses,
  so the target grammar and key vocabulary are enforced once, in one place.
* Error messages name the offending *field*, never its value. A fill value can be a
  credential, and these messages reach the client and the logs.

The schemas below are written in the Responses API's function-tool shape rather than
generated from the action models, because the model-facing contract deliberately
differs: it needs a ``reason`` on every call and nullable fields where the browser
action has optional ones.
"""

from typing import Any

from pydantic import ValidationError

from app.core.exceptions import InvalidModelDecisionError
from app.schemas.actions import ClickAction, FillAction, PressAction
from app.schemas.decisions import (
    MAX_REASON_LENGTH,
    MAX_SUMMARY_LENGTH,
    AgentDecision,
)

CLICK = "click"
FILL = "fill"
PRESS = "press"
FINISH = "finish"
# Not a browser action: it only tells the loop that the current planned case is done.
NEXT_CASE = "next_case"

ACTION_TOOLS = frozenset({CLICK, FILL, PRESS})
TOOL_NAMES = ACTION_TOOLS | {FINISH, NEXT_CASE}

_TARGET_DESCRIPTION = (
    "Element to act on, as 'kind=value' with kind one of text, css, label or "
    "placeholder — e.g. 'text=Add to cart' or 'placeholder=Search products'. "
    "Use a value that appears in the page snapshot."
)

TOOLS: list[dict[str, Any]] = [
    {
        "type": "function",
        "name": CLICK,
        "strict": True,
        "description": "Click one element on the current page.",
        "parameters": {
            "type": "object",
            "properties": {
                "reason": {
                    "type": "string",
                    "description": "Why this click moves the test forward.",
                },
                "target": {"type": "string", "description": _TARGET_DESCRIPTION},
            },
            "required": ["reason", "target"],
            "additionalProperties": False,
        },
    },
    {
        "type": "function",
        "name": FILL,
        "strict": True,
        "description": (
            "Replace the value of one input, textarea or contenteditable element. "
            "Use it for search boxes, forms and filters."
        ),
        "parameters": {
            "type": "object",
            "properties": {
                "reason": {
                    "type": "string",
                    "description": "Why this value is the right one to enter.",
                },
                "target": {"type": "string", "description": _TARGET_DESCRIPTION},
                "value": {
                    "type": "string",
                    "description": (
                        "Text to enter. Use placeholder test data only; never a real "
                        "credential or personal data."
                    ),
                },
            },
            "required": ["reason", "target", "value"],
            "additionalProperties": False,
        },
    },
    {
        "type": "function",
        "name": PRESS,
        "strict": True,
        "description": (
            "Press one key, or a modifier chord, on an element or on the page body."
        ),
        "parameters": {
            "type": "object",
            "properties": {
                "reason": {
                    "type": "string",
                    "description": "Why this key press moves the test forward.",
                },
                "key": {
                    "type": "string",
                    "description": (
                        "A named key (Enter, Tab, Escape, ArrowDown…) with optional "
                        "Control/Shift/Alt/Meta modifiers, e.g. 'Enter' or 'Control+a'."
                    ),
                },
                "target": {
                    "type": ["string", "null"],
                    "description": (
                        "Element to focus first, or null to press the key on the page."
                    ),
                },
            },
            "required": ["reason", "key", "target"],
            "additionalProperties": False,
        },
    },
    {
        "type": "function",
        "name": NEXT_CASE,
        "strict": True,
        "description": (
            "Move on to the next case of the stored test plan. Use it when the "
            "current case is verified, or when it cannot be exercised with these "
            "tools. It does not end the run and it makes no verdict."
        ),
        "parameters": {
            "type": "object",
            "properties": {
                "reason": {
                    "type": "string",
                    "description": "Why this planned case is finished.",
                },
            },
            "required": ["reason"],
            "additionalProperties": False,
        },
    },
    {
        "type": "function",
        "name": FINISH,
        "strict": True,
        "description": (
            "End the run. Use it when the objective is verified, when it cannot be "
            "verified with the tools available, or when the remaining budget is too "
            "small for another meaningful step."
        ),
        "parameters": {
            "type": "object",
            "properties": {
                "reason": {
                    "type": "string",
                    "description": "Why the run should stop now.",
                },
                "status": {
                    "type": "string",
                    "enum": ["completed", "failed"],
                    "description": (
                        "'completed' when the objective was verified, 'failed' when "
                        "the evidence shows it is not met."
                    ),
                },
                "summary": {
                    "type": "string",
                    "description": "One or two sentences on what was observed.",
                },
            },
            "required": ["reason", "status", "summary"],
            "additionalProperties": False,
        },
    },
]


def parse_tool_call(name: str, arguments: Any) -> AgentDecision:
    """Turn one tool call into a validated decision.

    Raises :class:`InvalidModelDecisionError` — a ``502``, because the model failed
    to produce a usable decision — for an unknown tool, missing or wrongly typed
    arguments, or arguments the action schemas reject.
    """
    if name not in TOOL_NAMES:
        raise InvalidModelDecisionError(f"The model chose an unknown tool '{name}'.")

    if not isinstance(arguments, dict):
        raise InvalidModelDecisionError(
            f"The model's '{name}' call did not contain a JSON object."
        )

    reason = _optional_text(arguments.get("reason"), MAX_REASON_LENGTH) or (
        "(no reason given)"
    )

    if name == NEXT_CASE:
        # No arguments beyond the reason: which case is current is server state,
        # never something the model chooses.
        return AgentDecision(kind="next_case", reason=reason)

    if name == FINISH:
        status = arguments.get("status")
        if status not in ("completed", "failed"):
            raise InvalidModelDecisionError(
                "The model's 'finish' call had an invalid 'status'."
            )
        return AgentDecision(
            kind="finish",

            reason=reason,
            status=status,
            summary=_optional_text(arguments.get("summary"), MAX_SUMMARY_LENGTH),
        )

    try:
        action = _build_action(name, arguments)
    except ValidationError as exc:
        fields = ", ".join(
            str(error["loc"][0]) for error in exc.errors() if error.get("loc")
        )
        raise InvalidModelDecisionError(
            f"The model's '{name}' arguments were invalid ({fields})."
        ) from exc

    return AgentDecision(kind="action", reason=reason, action=action)


def _build_action(name: str, arguments: dict[str, Any]) -> ClickAction | FillAction | PressAction:
    """Validate a tool call's arguments into one of the three browser actions."""
    if name == PRESS:
        # Press is the one action whose target may be absent (a page-level key),
        # so it is handled before the shared required-target check.
        key = _required_text(arguments, "key", name)
        raw_target = arguments.get("target")
        if raw_target is not None and not isinstance(raw_target, str):
            raise InvalidModelDecisionError(
                "The model's 'press' call had an invalid 'target'."
            )
        return PressAction(key=key, target=(raw_target or "").strip() or None)

    target = _required_text(arguments, "target", name)

    if name == CLICK:
        return ClickAction(target=target)

    if name == FILL:
        value = arguments.get("value")
        if not isinstance(value, str):
            raise InvalidModelDecisionError(
                "The model's 'fill' call omitted its 'value'."
            )
        return FillAction(target=target, value=value)

    raise InvalidModelDecisionError(f"The model chose an unknown tool '{name}'.")


def _required_text(arguments: dict[str, Any], field: str, tool: str) -> str:
    value = arguments.get(field)
    if not isinstance(value, str) or not value.strip():
        raise InvalidModelDecisionError(
            f"The model's '{tool}' call omitted its '{field}'."
        )
    return value


def _optional_text(value: Any, limit: int) -> str | None:
    if not isinstance(value, str):
        return None
    cleaned = value.strip()
    return cleaned[:limit] if cleaned else None
