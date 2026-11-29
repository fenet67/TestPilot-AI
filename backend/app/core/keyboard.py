"""Validation for key names sent to the browser.

A key is not a free-text field. Playwright turns whatever it is given into real
keyboard events, so an unchecked string is a way to make the browser do something the
agent never intended. Only names from a fixed vocabulary are accepted here, with up to
two modifiers, and the result is canonicalised so ``control+Enter`` and
``Control+Enter`` mean the same thing.

Pure module: no Playwright import, so it is safe in a pydantic validator.
"""

MODIFIER_KEYS = frozenset({"Control", "Shift", "Alt", "Meta"})

NAMED_KEYS = frozenset(
    {
        "Enter",
        "Tab",
        "Escape",
        "Backspace",
        "Delete",
        "Insert",
        "Home",
        "End",
        "PageUp",
        "PageDown",
        "ArrowUp",
        "ArrowDown",
        "ArrowLeft",
        "ArrowRight",
        "Space",
    }
)

MAX_KEY_LENGTH = 40
MAX_MODIFIERS = 2


def parse_key(raw: str) -> str:
    """Return ``raw`` canonicalised (e.g. ``"shift+tab"`` → ``"Shift+Tab"``).

    Raises :class:`ValueError` for anything outside the vocabulary.
    """
    text = raw.strip()
    if not text:
        raise ValueError("A key is required, e.g. 'Enter'.")
    if len(text) > MAX_KEY_LENGTH:
        raise ValueError(f"A key may be at most {MAX_KEY_LENGTH} characters.")

    parts = [part.strip() for part in text.split("+")]
    if any(not part for part in parts):
        raise ValueError(f"Key '{raw}' has an empty part.")

    key, modifiers = parts[-1], parts[:-1]
    if len(modifiers) > MAX_MODIFIERS:
        raise ValueError(f"A key may have at most {MAX_MODIFIERS} modifiers.")

    canonical_modifiers: list[str] = []
    for modifier in modifiers:
        canonical = _canonical_modifier(modifier)
        if canonical is None:
            raise ValueError(
                f"'{modifier}' is not a modifier; use Control, Shift, Alt or Meta."
            )
        if canonical in canonical_modifiers:
            raise ValueError(f"Modifier '{canonical}' is repeated.")
        canonical_modifiers.append(canonical)

    return "+".join([*canonical_modifiers, _canonical_key(key, raw)])


def is_valid_key(raw: str) -> bool:
    """Non-raising form of :func:`parse_key`."""
    try:
        parse_key(raw)
    except ValueError:
        return False
    return True


def _canonical_modifier(modifier: str) -> str | None:
    for canonical in MODIFIER_KEYS:
        if canonical.lower() == modifier.lower():
            return canonical
    return None


def _canonical_key(key: str, raw: str) -> str:
    """A single printable character, or a named key in its canonical spelling."""
    if len(key) == 1:
        if key.isascii() and key.isalnum():
            # Case is preserved on purpose: "A" means Shift+A to the browser.
            return key
        raise ValueError(
            f"Key '{raw}' is not a letter, digit or named key; use one of "
            f"{', '.join(sorted(NAMED_KEYS))}, or a single character."
        )

    for named in NAMED_KEYS:
        if named.lower() == key.lower():
            return named

    raise ValueError(
        f"Unknown key '{key}'; use one of {', '.join(sorted(NAMED_KEYS))}, "
        "or a single character."
    )
