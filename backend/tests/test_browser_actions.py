"""Integration tests for the validated browser actions.

Same approach as the Day 3 engine tests: a real Chromium against a throwaway loopback
HTTP server, so a click really clicks and a fill really types. The target guard is
injected only to allow the fixture server — every other URL still goes through the
production policy, which is what makes the redirect test meaningful.

Each test asserts on the *post-action observation*, because that is the evidence the
rest of the system will reason from. A click that returns 200 but changed nothing is a
failure, not a success.
"""

import threading
from collections.abc import AsyncIterator, Iterator
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import urlsplit

import pytest
from pydantic import HttpUrl, ValidationError

from app.browser.engine import BrowserEngine
from app.core.exceptions import ActionTimeoutError, InvalidTargetError
from app.core.url_policy import assert_navigation_allowed
from app.schemas.actions import ClickAction, FillAction, PressAction

# Link-local address: the cloud metadata endpoint every SSRF attempt tries first.
METADATA_URL = "http://169.254.169.254/latest/meta-data/"

INDEX = """<!doctype html>
<html>
  <head><title>Fixture Shop</title></head>
  <body>
    <h1>Fixture Shop</h1>
    <div id="status">Total: 0 items</div>
    <button onclick="document.getElementById('status').textContent = 'Total: 1 item'">
      Add to cart
    </button>
    <a href="/next">Go to next page</a>
    <a href="/redirect">Continue</a>
    <input name="q" placeholder="Search products"
           oninput="document.getElementById('echo').textContent = 'Typed: ' + this.value">
    <input name="email" placeholder="Email"
           onkeydown="if (event.key === 'Enter') {
             document.getElementById('echo').textContent = 'Submitted';
           }">
    <div id="echo"></div>
  </body>
</html>
"""

NEXT = """<!doctype html>
<html>
  <head><title>Next Page</title></head>
  <body><h1>Next Page</h1><p>You are on the next page.</p></body>
</html>
"""

PAGES = {"/": INDEX, "/next": NEXT}


class _FixtureHandler(BaseHTTPRequestHandler):
    """Serves the fixture pages, a redirect into the metadata endpoint, and 404s."""

    def do_GET(self) -> None:  # noqa: N802 - BaseHTTPRequestHandler's naming
        if self.path == "/redirect":
            self.send_response(302)
            self.send_header("Location", METADATA_URL)
            self.send_header("Content-Length", "0")
            self.end_headers()
            return

        body = PAGES.get(self.path)
        if body is None:
            self.send_response(404)
            self.send_header("Content-Length", "0")
            self.end_headers()
            return

        encoded = body.encode("utf-8")
        self.send_response(200)
        self.send_header("Content-Type", "text/html; charset=utf-8")
        self.send_header("Content-Length", str(len(encoded)))
        self.end_headers()
        self.wfile.write(encoded)

    def log_message(self, *args: object) -> None:
        """Silence the default stderr access log."""


@pytest.fixture(scope="module")
def site() -> Iterator[tuple[str, str]]:
    """(index URL, redirect URL) on a loopback-only HTTP server."""
    server = ThreadingHTTPServer(("127.0.0.1", 0), _FixtureHandler)
    server.daemon_threads = True
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    port = server.server_address[1]
    try:
        yield f"http://127.0.0.1:{port}/", f"http://127.0.0.1:{port}/redirect"
    finally:
        server.shutdown()
        server.server_close()
        thread.join(timeout=5)


def _loopback_guard(url: str) -> None:
    """Allow the fixture server; apply the real policy to every other URL."""
    if urlsplit(url).hostname == "127.0.0.1":
        return
    assert_navigation_allowed(url)


@pytest.fixture
async def engine() -> AsyncIterator[BrowserEngine]:
    instance = BrowserEngine(target_guard=_loopback_guard)
    try:
        yield instance
    finally:
        await instance.stop()


@pytest.mark.anyio
async def test_click_reports_the_page_it_changed(
    site: tuple[str, str], engine: BrowserEngine
) -> None:
    page_url, _ = site

    result = await engine.perform(HttpUrl(page_url), ClickAction(target="text=Add to cart"))

    assert result.action == "click"
    assert result.target == "text=Add to cart"
    assert result.value_length is None
    assert result.duration_ms >= 0
    assert "Total: 1 item" in result.observation.dom.text_excerpt
    # The action did not navigate, so the observation still describes the same page.
    assert result.observation.final_url == page_url
    assert result.observation.status == 200


@pytest.mark.anyio
async def test_click_follows_a_navigation(
    site: tuple[str, str], engine: BrowserEngine
) -> None:
    page_url, _ = site

    result = await engine.perform(
        HttpUrl(page_url), ClickAction(target="text=Go to next page")
    )

    assert result.observation.final_url.endswith("/next")
    assert result.observation.dom.title == "Next Page"
    assert result.observation.status == 200
    assert "You are on the next page." in result.observation.dom.text_excerpt


@pytest.mark.anyio
async def test_fill_enters_text_and_records_only_its_length(
    site: tuple[str, str], engine: BrowserEngine
) -> None:
    page_url, _ = site

    result = await engine.perform(
        HttpUrl(page_url),
        FillAction(target="placeholder=Search products", value="pilot"),
    )

    assert result.action == "fill"
    assert result.value_length == 5
    assert "Typed: pilot" in result.observation.dom.text_excerpt
    # The action payload carries the length, never the text itself.
    assert "pilot" not in result.model_dump_json(exclude={"observation"})


@pytest.mark.anyio
async def test_press_sends_one_key_to_a_target(
    site: tuple[str, str], engine: BrowserEngine
) -> None:
    page_url, _ = site

    result = await engine.perform(
        HttpUrl(page_url), PressAction(target="placeholder=Email", key="Enter")
    )

    assert result.action == "press"
    assert "Submitted" in result.observation.dom.text_excerpt


@pytest.mark.anyio
async def test_missing_element_is_a_timeout_not_a_crash(
    site: tuple[str, str], engine: BrowserEngine
) -> None:
    page_url, _ = site

    with pytest.raises(ActionTimeoutError) as excinfo:
        await engine.perform(
            HttpUrl(page_url),
            ClickAction(target="text=Nothing like this exists", timeout_ms=500),
        )

    assert "Nothing like this exists" in str(excinfo.value)
    assert excinfo.value.status_code == 504


@pytest.mark.anyio
async def test_action_that_navigates_off_policy_is_blocked(
    site: tuple[str, str], engine: BrowserEngine
) -> None:
    page_url, _ = site

    with pytest.raises(InvalidTargetError) as excinfo:
        await engine.perform(HttpUrl(page_url), ClickAction(target="text=Continue"))

    assert "169.254.169.254" in str(excinfo.value)


@pytest.mark.anyio
async def test_action_refuses_a_forbidden_target_without_launching() -> None:
    engine = BrowserEngine()  # production policy

    with pytest.raises(InvalidTargetError):
        await engine.perform(
            HttpUrl("http://127.0.0.1:8000/docs"), ClickAction(target="text=Try it out")
        )

    assert engine.is_started is False


def test_click_action_rejects_a_target_without_a_kind() -> None:
    with pytest.raises(ValidationError) as excinfo:
        ClickAction(target="Add to cart")

    assert "kind=value" in str(excinfo.value)


def test_fill_action_rejects_an_overlong_value() -> None:
    with pytest.raises(ValidationError):
        FillAction(target="text=Search", value="x" * 2_001)


def test_press_action_rejects_an_unknown_key() -> None:
    with pytest.raises(ValidationError) as excinfo:
        PressAction(key="Control+Unicorn")

    assert "Unknown key" in str(excinfo.value)
