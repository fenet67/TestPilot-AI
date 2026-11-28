"""The Playwright browser engine.

One Chromium per application process, launched lazily on the first observation and
closed by the app's lifespan hook. Each observation gets a fresh browser context,
which is Playwright's cheap equivalent of a clean profile: no cookies, no storage and
no service workers leaking between targets.

Scope: this module opens a page and reports what happened. It does not click, type or
assert — those are Day 4's actions, each validated on its own. Observation staying
pure is what makes the evidence trustworthy.
"""

import asyncio
import contextlib
from collections.abc import Awaitable, Callable
from time import perf_counter
from urllib.parse import urljoin, urlsplit

from playwright import async_api
from playwright.async_api import (
    Browser,
    ConsoleMessage,
    Page,
    Playwright,
    Request,
    Response,
    Route,
    async_playwright,
)
from pydantic import HttpUrl

from app.browser.dom import DOM_SNAPSHOT_SCRIPT
from app.core.exceptions import (
    InvalidTargetError,
    NavigationFailedError,
    NavigationTimeoutError,
)
from app.core.url_policy import assert_navigation_allowed
from app.schemas.observation import ConsoleEntry, DomSnapshot, FailedRequest, PageObservation

MAX_CONSOLE_ERRORS = 20
MAX_FAILED_REQUESTS = 20
MAX_TEXT_LENGTH = 500
DEFAULT_TIMEOUT_MS = 15_000

REDIRECT_STATUSES = frozenset({301, 302, 303, 307, 308})

# A guard takes a URL and raises InvalidTargetError when it must not be fetched.
TargetGuard = Callable[[str], None]


class BrowserEngine:
    """Owns Chromium and turns a URL into a :class:`PageObservation`."""

    def __init__(
        self,
        *,
        target_guard: TargetGuard = assert_navigation_allowed,
        timeout_ms: int = DEFAULT_TIMEOUT_MS,
    ) -> None:
        self._target_guard = target_guard
        self._timeout_ms = timeout_ms
        self._playwright: Playwright | None = None
        self._browser: Browser | None = None
        self._start_lock = asyncio.Lock()

    @property
    def is_started(self) -> bool:
        """Whether a live browser is already running in this process."""
        browser = self._browser
        return browser is not None and browser.is_connected()

    async def observe(self, url: HttpUrl) -> PageObservation:
        """Open ``url``, wait for the document and its resources, report the result.

        Raises :class:`InvalidTargetError` for a forbidden target (including one
        reached by redirect), :class:`NavigationTimeoutError` when the page does not
        finish loading in time, and :class:`NavigationFailedError` for any other
        browser failure.
        """
        target = str(url)
        # Fail before launching a browser for a target the policy refuses.
        self._target_guard(target)

        browser = await self._ensure_browser()
        started = perf_counter()
        blocked: list[str] = []

        # A fresh context per observation isolates cookies and storage, and gives the
        # request guard a lifetime that ends with this navigation. Service workers are
        # blocked because their requests bypass routing, and routing is the SSRF guard.
        context = await browser.new_context(
            ignore_https_errors=False, service_workers="block"
        )
        try:
            await context.route("**/*", self._guarded_route(blocked))
            page = await context.new_page()
            console_errors = self._collect_console_errors(page)
            failed_requests = self._collect_failed_requests(page, blocked)

            response = await self._navigate(page, target, blocked)
            snapshot = await page.evaluate(DOM_SNAPSHOT_SCRIPT)

            return PageObservation(
                requested_url=target,
                final_url=page.url,
                status=response.status if response is not None else None,
                duration_ms=round((perf_counter() - started) * 1000),
                dom=DomSnapshot.model_validate(snapshot),
                console_errors=console_errors,
                failed_requests=failed_requests,
            )
        finally:
            await context.close()

    async def stop(self) -> None:
        """Close the browser and its driver. Safe to call when never started."""
        browser, self._browser = self._browser, None
        playwright, self._playwright = self._playwright, None

        if browser is not None:
            with contextlib.suppress(Exception):
                await browser.close()
        if playwright is not None:
            with contextlib.suppress(Exception):
                await playwright.stop()

    async def _ensure_browser(self) -> Browser:
        """Return the running browser, launching it once per process."""
        if self.is_started:
            return self._browser  # type: ignore[return-value]

        async with self._start_lock:
            if not self.is_started:
                if self._playwright is None:
                    self._playwright = await async_playwright().start()
                self._browser = await self._playwright.chromium.launch(headless=True)

        browser = self._browser
        if browser is None:
            raise NavigationFailedError("Chromium could not be launched.")
        return browser

    async def _navigate(
        self, page: Page, target: str, blocked: list[str]
    ) -> Response | None:
        """Navigate and translate Playwright failures into domain errors."""
        try:
            return await page.goto(target, wait_until="load", timeout=self._timeout_ms)
        except async_api.TimeoutError as exc:
            raise NavigationTimeoutError(
                f"'{target}' did not finish loading within {self._timeout_ms} ms."
            ) from exc
        except async_api.Error as exc:
            if blocked:
                raise InvalidTargetError(
                    f"'{target}' requested the disallowed address '{blocked[0]}'; "
                    "the request was blocked."
                ) from exc
            raise NavigationFailedError(f"'{target}' could not be loaded: {exc}") from exc

    def _guarded_route(self, blocked: list[str]) -> Callable[[Route], Awaitable[None]]:
        """Build a route handler that vets every request the context makes.

        This is the second SSRF layer: the initial URL is checked by ``observe``, and
        this catches redirects and subresources, which the first check cannot see.
        One approved origin is remembered per observation to avoid a DNS lookup per
        asset.
        """

        async def handler(route: Route) -> None:
            request = route.request
            request_url = request.url
            if request_url in blocked:
                await route.abort("blockedbyclient")
                return

            if _origin(request_url) not in approved:
                if not await self._request_is_allowed(request_url):
                    blocked.append(request_url)
                    await route.abort("blockedbyclient")
                    return
                approved.add(_origin(request_url))

            if request.is_navigation_request():
                await self._forward_document(route, blocked)
                return

            await route.continue_()

        approved: set[str] = set()
        return handler

    async def _forward_document(self, route: Route, blocked: list[str]) -> None:
        """Forward a document without following redirects, so each hop is vetted.

        ``route.continue_()`` hands the request to Chromium, which then follows a
        redirect internally and never reports the new hop to the guard — so a 302 to
        ``169.254.169.254`` would be fetched. Fetching with ``max_redirects=0`` keeps
        every hop visible: an unacceptable ``Location`` is refused before the browser
        connects to it.
        """
        try:
            response = await route.fetch(max_redirects=0)
        except async_api.Error:
            # Let Chromium do the request itself so its own network error is reported.
            await route.continue_()
            return

        location = response.headers.get("location")
        if response.status in REDIRECT_STATUSES and location:
            target = urljoin(route.request.url, location)
            if not await self._request_is_allowed(target):
                blocked.append(target)
                await route.abort("blockedbyclient")
                return

        await route.fulfill(response=response)

    async def _request_is_allowed(self, url: str) -> bool:
        """True when the guard approves ``url``. Fails closed on any guard error."""
        try:
            # getaddrinfo blocks, so keep it off the event loop.
            await asyncio.to_thread(self._target_guard, url)
        except Exception:
            return False
        return True

    def _collect_console_errors(self, page: Page) -> list[ConsoleEntry]:
        """Attach console/pageerror listeners; returned list fills as the page runs."""
        errors: list[ConsoleEntry] = []

        def on_console(message: ConsoleMessage) -> None:
            if message.type != "error" or len(errors) >= MAX_CONSOLE_ERRORS:
                return
            errors.append(
                ConsoleEntry(source="console", text=message.text[:MAX_TEXT_LENGTH])
            )

        def on_page_error(error: async_api.Error) -> None:
            if len(errors) >= MAX_CONSOLE_ERRORS:
                return
            errors.append(
                ConsoleEntry(source="pageerror", text=str(error)[:MAX_TEXT_LENGTH])
            )

        page.on("console", on_console)
        page.on("pageerror", on_page_error)
        return errors

    def _collect_failed_requests(
        self, page: Page, blocked: list[str]
    ) -> list[FailedRequest]:
        """Attach network listeners; requests we blocked ourselves are not evidence."""
        failures: list[FailedRequest] = []
        seen: set[tuple[str, str, int | None]] = set()

        def record(entry: FailedRequest) -> None:
            key = (entry.method, entry.url, entry.status)
            if key in seen or len(failures) >= MAX_FAILED_REQUESTS:
                return
            seen.add(key)
            failures.append(entry)

        def on_request_failed(request: Request) -> None:
            if request.url in blocked:
                return
            record(
                FailedRequest(
                    url=request.url,
                    method=request.method,
                    failure=(request.failure or "")[:MAX_TEXT_LENGTH] or None,
                )
            )

        def on_response(response: Response) -> None:
            if response.status >= 400:
                record(
                    FailedRequest(
                        url=response.url,
                        method=response.request.method,
                        status=response.status,
                    )
                )

        page.on("requestfailed", on_request_failed)
        page.on("response", on_response)
        return failures


def _origin(url: str) -> str:
    parts = urlsplit(url)
    return f"{parts.scheme}://{parts.netloc}"


_engine = BrowserEngine()


def get_browser_engine() -> BrowserEngine:
    """FastAPI dependency / app-wide accessor for the shared engine."""
    return _engine
