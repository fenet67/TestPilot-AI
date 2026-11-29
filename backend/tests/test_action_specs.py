"""Unit tests for the action grammar.

Pure string checks: no browser, no network, milliseconds to run. They exist because the
grammar is the first line of defence — a target or a key that survives parsing is
something the browser will actually act on, so the accepted set has to be exact.
"""

import pytest
from pydantic import TypeAdapter, ValidationError

from app.core.keyboard import parse_key
from app.core.targets import parse_target
from app.schemas.actions import (
    DEFAULT_ACTION_TIMEOUT_MS,
    BrowserAction,
    ClickAction,
    PressAction,
)


@pytest.mark.parametrize(
    ("raw", "expected"),
    [
        ("text=Add to cart", ("text", "Add to cart")),
        ("css=#submit", ("css", "#submit")),
        # Only the first '=' separates kind from value, so CSS attributes survive.
        ('css=input[name="q"]', ("css", 'input[name="q"]')),
        ("label=Email address", ("label", "Email address")),
        ("  PLACEHOLDER=Search products  ", ("placeholder", "Search products")),
    ],
)
def test_parse_target_accepts_the_grammar(raw: str, expected: tuple[str, str]) -> None:
    assert parse_target(raw) == expected


@pytest.mark.parametrize(
    "raw",
    [
        "",
        "   ",
        "Add to cart",  # no kind
        "xpath=//button",  # unknown kind
        "text=",  # no value
        "text=" + "a" * 300,  # longer than the limit
        "text=line\nbreak",  # control character
    ],
)
def test_parse_target_rejects(raw: str) -> None:
    with pytest.raises(ValueError):
        parse_target(raw)


@pytest.mark.parametrize(
    ("raw", "expected"),
    [
        ("Enter", "Enter"),
        ("enter", "Enter"),
        ("pagedown", "PageDown"),
        ("Control+a", "Control+a"),
        ("control+SHIFT+Tab", "Control+Shift+Tab"),
        ("Meta+Enter", "Meta+Enter"),
        ("A", "A"),  # case is meaningful: Shift+A is not the same key as 'a'
    ],
)
def test_parse_key_canonicalises(raw: str, expected: str) -> None:
    assert parse_key(raw) == expected


@pytest.mark.parametrize(
    "raw",
    [
        "",
        "Nope",
        "Control+",  # empty part
        "Control+Control+a",  # repeated modifier
        "Control+Shift+Alt+a",  # more than two modifiers
        "command+a",  # not one of our modifier names
    ],
)
def test_parse_key_rejects(raw: str) -> None:
    with pytest.raises(ValueError):
        parse_key(raw)


def test_action_timeout_defaults_and_bounds() -> None:
    assert ClickAction(target="text=Save").timeout_ms == DEFAULT_ACTION_TIMEOUT_MS
    with pytest.raises(ValidationError):
        ClickAction(target="text=Save", timeout_ms=0)
    with pytest.raises(ValidationError):
        ClickAction(target="text=Save", timeout_ms=60_000)


def test_discriminated_union_parses_the_right_class_from_json() -> None:
    action = TypeAdapter(BrowserAction).validate_python({"type": "press", "key": "enter"})

    assert isinstance(action, PressAction)
    assert action.key == "Enter"
    assert action.target is None


def test_discriminated_union_rejects_an_unknown_type() -> None:
    with pytest.raises(ValidationError):
        TypeAdapter(BrowserAction).validate_python({"type": "evaluate", "target": "body"})
