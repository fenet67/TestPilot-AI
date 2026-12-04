"""Integration tests for the browser engine.

These launch a real Chromium against a throwaway HTTP server on 127.0.0.1, so they
exercise the same code path production uses: real navigation, real console events,
real failed requests, real redirects. The one substitution is the target guard — it
must allow the loopback fixture server, since the production policy refuses loopback
by design.

The guard in the redirect test composes with the real policy, so it proves the
per-request layer blocks a redirect into the link-local range rather than trusting
its initial target.
"""

import socket
import threading
from collections.abc import AsyncIterator, Iterator
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import urlsplit

import pytest
from pydantic import HttpUrl

from app.browser.engine import BrowserEngine
from app.core.exceptions import InvalidTargetError
from app.core.url_policy import assert_navigation_allowed
from app.schemas.actions import ClickAction, FillAction

# Link-local address: the cloud metadata endpoint every SSRF attempt tries first.
METADATA_URL = "http://169.254.169.254/latest/meta-data/"


def _find_closed_port() -> int:
    """A loopback port nothing is listening on, so a request to it is refused."""
    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        return sock.getsockname()[1]


DEAD_PORT = _find_closed_port()

PAGE = f"""<!doctype html>
<html>
  <head><title>Fixture Shop</title></head>
  <body>
    <h1>Fixture Shop</h1>
    <h2>Cart</h2>
    <a href="/checkout">Checkout</a>
    <button>Add to cart</button>
    <input name="q" placeholder="Search products">
    <input id="name" placeholder="Your name">
    <button id="go" onclick="document.title = document.getElementById('name').value">
      Greet
    </button>
    <img src="/missing.png" alt="">
    <img src="http://127.0.0.1:{DEAD_PORT}/gone.png" alt="">
    <script>console.error("widget: cart total failed to render");</script>
    <script>throw new Error("uncaught: cart crashed");</script>
  </body>
</html>
"""


class _FixtureHandler(BaseHTTPRequestHandler):
    """Serves the fixture page, a redirect into the metadata endpoint, and 404s."""

    def do_GET(self) -> None:  # noqa: N802 - BaseHTTPRequestHandler's naming
        if self.path == "/redirect":
            self.send_response(302)
            self.send_header("Location", METADATA_URL)
            self.send_header("Content-Length", "0")
            self.end_headers()
            return

        if self.path == "/":
            body = PAGE.encode("utf-8")
            self.send_response(200)
            self.send_header("Content-Type", "text/html; charset=utf-8")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)
            return

        self.send_response(404)
        self.send_header("Content-Length", "0")
        self.end_headers()

    def log_message(self, *args: object) -> None:
        """Silence the default stderr access log."""


@pytest.fixture(scope="module")
def site() -> Iterator[tuple[str, str]]:
    """(page URL, redirect URL) on a loopback-only HTTP server."""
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
async def test_observe_reports_the_page(site: tuple[str, str], engine: BrowserEngine) -> None:
    page_url, _ = site

    observation = await engine.observe(HttpUrl(page_url))

    assert observation.requested_url == page_url
    assert observation.final_url == page_url
    assert observation.status == 200
    assert observation.duration_ms >= 0
    assert observation.dom.title == "Fixture Shop"
    assert "Cart" in observation.dom.headings
    assert "Add to cart" in observation.dom.buttons
    assert "Checkout -> /checkout" in observation.dom.links
    assert any("Search products" in field for field in observation.dom.inputs)
    assert "Add to cart" in observation.dom.text_excerpt


@pytest.mark.anyio
async def test_observe_captures_console_and_page_errors(
    site: tuple[str, str], engine: BrowserEngine
) -> None:
    page_url, _ = site

    observation = await engine.observe(HttpUrl(page_url))

    console = [entry.text for entry in observation.console_errors if entry.source == "console"]
    page_errors = [
        entry.text for entry in observation.console_errors if entry.source == "pageerror"
    ]
    assert any("cart total failed to render" in text for text in console)
    assert any("uncaught: cart crashed" in text for text in page_errors)


@pytest.mark.anyio
async def test_observe_captures_failed_requests(
    site: tuple[str, str], engine: BrowserEngine
) -> None:
    page_url, _ = site

    observation = await engine.observe(HttpUrl(page_url))

    statuses = {request.url: request.status for request in observation.failed_requests}
    assert statuses.get(f"{page_url}missing.png") == 404

    refused = [
        request
        for request in observation.failed_requests
        if request.url == f"http://127.0.0.1:{DEAD_PORT}/gone.png"
    ]
    assert refused, "the refused connection was not reported"
    assert refused[0].failure
    assert "ERR_" in refused[0].failure


@pytest.mark.anyio
async def test_episode_keeps_page_state_between_steps(
    site: tuple[str, str], engine: BrowserEngine
) -> None:
    """The point of an episode: a later step sees what an earlier step did.

    A fill followed by a click only proves this if the click's handler reads the
    value the fill left behind — otherwise both steps could be independent visits
    to the target URL and still pass.
    """
    page_url, _ = site

    episode = await engine.open_episode(HttpUrl(page_url))
    try:
        first = await episode.observe()
        assert first.dom.title == "Fixture Shop"

        await episode.perform(FillAction(target="css=#name", value="Ada"))
        result = await episode.perform(ClickAction(target="css=#go"))

        assert result.observation.dom.title == "Ada"
        assert result.observation.final_url == page_url
        assert episode.is_open is True
    finally:
        await episode.close()

    assert episode.is_open is False
    await episode.close()  # idempotent: the lifespan hook may close it too


@pytest.mark.anyio
async def test_engine_refuses_a_forbidden_target_without_launching() -> None:
    engine = BrowserEngine()  # production policy

    with pytest.raises(InvalidTargetError):
        await engine.observe(HttpUrl("http://127.0.0.1:8000/docs"))

    assert engine.is_started is False


@pytest.mark.anyio
async def test_redirect_into_private_network_is_blocked(
    site: tuple[str, str], engine: BrowserEngine
) -> None:
    _, redirect_url = site

    with pytest.raises(InvalidTargetError) as excinfo:
        await engine.observe(HttpUrl(redirect_url))

    assert "169.254.169.254" in str(excinfo.value)


@pytest.mark.anyio
async def test_browser_is_reused_and_stopped(
    site: tuple[str, str], engine: BrowserEngine
) -> None:
    page_url, _ = site

    await engine.observe(HttpUrl(page_url))
    assert engine.is_started is True

    second = await engine.observe(HttpUrl(page_url))
    assert second.dom.title == "Fixture Shop"

    await engine.stop()
    assert engine.is_started is False
    await engine.stop()  # idempotent: the lifespan hook may call it too
