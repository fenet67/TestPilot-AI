"""Turn a validated target into a Playwright locator.

The grammar itself is validated in :mod:`app.core.targets`; this module only maps an
already-parsed kind onto Playwright's role- and text-based lookups.

Every locator ends in ``.first``. Two identical "Save" buttons are a real page, and
strict mode would turn that into an error the agent cannot resolve on its own. Picking
the first match keeps the action deterministic, and the post-action observation is
what shows whether the intended element was the one that changed.
"""

from playwright.async_api import Locator, Page

from app.core.targets import parse_target


def build_locator(page: Page, target: str) -> Locator:
    """Resolve ``target`` (``kind=value``) to the first matching element.

    Raises :class:`ValueError` if the target does not match the grammar; the action
    schemas validate the same string before the browser starts, so this is a
    defensive check rather than the usual path.
    """
    kind, value = parse_target(target)

    if kind == "css":
        locator = page.locator(value)
    elif kind == "text":
        locator = page.get_by_text(value)
    elif kind == "label":
        locator = page.get_by_label(value)
    else:  # "placeholder" — the only remaining kind
        locator = page.get_by_placeholder(value)

    return locator.first
