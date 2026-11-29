"""The target grammar for browser actions.

An LLM (or a human filling in an API request) says *which* element to act on as a
short string, e.g. ``text=Add to cart`` or ``placeholder=Search products``. That string
is untrusted input, so it is parsed and validated here — before any browser work —
rather than being pasted into a selector engine and hoped for.

The grammar is deliberately tiny: one prefix, one ``=``, one value. Four kinds cover
everything the Day 3 DOM snapshot exposes:

======  ==========================================================================
``text``  Element whose visible text matches (buttons, links, table cells).
``css``   A raw CSS selector, for anything the snapshot lists without usable text.
``label`` A form control by its associated ``<label>``.
``placeholder`` An input by its placeholder text.
======  ==========================================================================

Parsing is pure: no Playwright import, no network, so it is safe to call from a
pydantic validator and cheap to unit-test.
"""

TARGET_KINDS = frozenset({"text", "css", "label", "placeholder"})
MAX_TARGET_LENGTH = 300


def parse_target(raw: str) -> tuple[str, str]:
    """Split ``kind=value`` into ``(kind, value)`` or raise :class:`ValueError`.

    Only the *first* ``=`` separates kind from value, so CSS selectors that contain
    their own ``=`` (``css=input[name="q"]``) parse correctly.
    """
    text = raw.strip()
    if not text:
        raise ValueError("An action target is required, e.g. 'text=Sign in'.")
    if len(text) > MAX_TARGET_LENGTH:
        raise ValueError(
            f"An action target may be at most {MAX_TARGET_LENGTH} characters."
        )

    kind, separator, value = text.partition("=")
    kind = kind.strip().lower()
    if not separator:
        raise ValueError(
            "An action target must be written 'kind=value' with kind one of "
            f"{_kinds()}; got '{text}'."
        )
    if kind not in TARGET_KINDS:
        raise ValueError(
            f"Unknown target kind '{kind}'; use one of {_kinds()}."
        )

    value = value.strip()
    if not value:
        raise ValueError(f"The target '{kind}=' has no value.")
    if any(ord(character) < 32 for character in value):
        raise ValueError("An action target may not contain control characters.")
    return kind, value


def is_valid_target(raw: str) -> bool:
    """Non-raising form of :func:`parse_target`."""
    try:
        parse_target(raw)
    except ValueError:
        return False
    return True


def _kinds() -> str:
    """Kinds as a readable list, sorted so the message is stable."""
    return ", ".join(sorted(TARGET_KINDS))
