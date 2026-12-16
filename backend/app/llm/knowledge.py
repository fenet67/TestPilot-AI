"""The seed knowledge base and its prompt bounds (Day 18).

``SEED_NOTES`` is a short, reviewed corpus of black-box web-testing guidance. Each
note describes one observable pattern a tester should look for. The notes are
embedded into ``knowledge_documents`` on first use, next to any operator notes added
through ``POST /knowledge``, and ``/plan`` retrieves the closest ones for the current
objective and page.

The text lives in code, not in a file read at runtime, so it is reviewed like any
other prompt and needs no packaging step. Bounds keep the retrieved text small: at
most ``MAX_PLAN_NOTES`` notes, each cut to ``MAX_PROMPT_NOTE_CHARS`` characters in the
plan prompt.
"""

MAX_PLAN_NOTES = 3
MAX_PROMPT_NOTE_CHARS = 500

SEED_NOTES: tuple[tuple[str, str], ...] = (
    (
        "Form validation errors",
        "Submitting a form with an empty or invalid field should show a visible, specific "
        "error near the field or in a summary. Check that the error text names the "
        "problem, that the page stays on the form, and that the field is not silently "
        "cleared. A form that accepts nothing without saying why is a finding.",
    ),
    (
        "Search with and without results",
        "Fill a search box with a term that should match the page's own content and expect "
        "a list of results or a clear empty state. Fill a term that cannot match and "
        "expect plain text that says no results were found, not a blank area, a spinner "
        "that never ends or a raw error. A blank search should not crash the page.",
    ),
    (
        "Console errors and failed requests",
        "A 5xx document, a failed network request or an uncaught page error during the "
        "main flow is evidence of an application bug, not a test problem. Note which "
        "action caused it and which request failed, and judge the case from that "
        "evidence rather than from how the page looks.",
    ),
    (
        "Disabled and read-only controls",
        "A button that cannot be used yet should be visibly disabled until its "
        "prerequisites are met, and become enabled once a required field is filled. "
        "Clicking a disabled control should do nothing. A button that looks enabled but "
        "does nothing, or stays disabled after a valid fill, is a finding.",
    ),
    (
        "Navigation and redirects",
        "After a link or a submit, the URL and the visible heading should match the "
        "destination the control promised. A redirect to a login page, an error page or "
        "an unrelated screen is worth confirming with the final URL and the HTTP status.",
    ),
    (
        "Empty states and pagination",
        "A list with no items should say so in plain text and keep its navigation usable. "
        "When a list is paged, the next page should change the visible items while the "
        "pager stays on screen. Check the first and the last page when the controls allow "
        "it.",
    ),
    (
        "Reachable targets on the page",
        "Act only on controls the page snapshot lists. If a case needs a control the page "
        "does not offer, skip the case instead of guessing a selector; an invented "
        "selector produces an automation error, not a test result.",
    ),
    (
        "Authentication boundaries",
        "Never plan real credentials or personal data. On a login page, test only public "
        "error states such as an empty submit or a malformed email message. Never try to "
        "reach another user's data, a paid area or an admin page.",
    ),
)
