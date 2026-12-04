"""The Playwright browser engine.

One Chromium per application process, launched lazily on the first navigation and
closed by the app's lifespan hook. Each navigation gets a fresh browser context, which
is Playwright's cheap equivalent of a clean profile: no cookies, no storage and no
service workers leaking between targets.

Two capabilities live here and nowhere else:

* :meth:`BrowserEngine.observe` opens a URL and reports what happened. It changes
  nothing, so its evidence is trustworthy on its own.
* :meth:`BrowserEngine.perform` carries out exactly one schema-validated action —
  click, fill or key press — and then reports the page as it is *afterwards*.

Keeping "what happened" apart from "what we did" is what makes a failure attributable:
Day 8's report has to be able to say which of the two broke. That is also why an action
never receives free text for a selector or a key — both are validated in ``core``
before a browser is even launched.
"""

from __future__ import annotations

import asyncio
import contextlib
from collections.abc import AsyncIterator, Awaitable, Callable
from contextlib import AsyncExitStack, asynccontextmanager
from dataclasses import dataclass, field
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
from app.browser.locators import build_locator
from app.core.exceptions import (
    ActionFailedError,
    ActionTimeoutError,
    InvalidTargetError,
    NavigationFailedError,
    NavigationTimeoutError,
)
from app.core.url_policy import assert_navigation_allowed
from app.schemas.actions import ActionResult, BrowserAction, ClickAction, FillAction, PressAction
from app.schemas.observation import ConsoleEntry, DomSnapshot, FailedRequest, PageObservation

MAX_CONSOLE_ERRORS = 20
MAX_FAILED_REQUESTS = 20
MAX_TEXT_LENGTH = 500
DEFAULT_TIMEOUT_MS = 15_000

# How long an action's aftermath may take to finish loading before we report anyway.
# Best-effort on purpose: a page that polls forever is not a failed action.
SETTLE_TIMEOUT_MS = 3_000

REDIRECT_STATUSES = frozenset({301, 302, 303, 307, 308})

# A guard takes a URL and raises InvalidTargetError when it must not be fetched.
TargetGuard = Callable[[str], None]


@dataclass
class _Evidence:
    """Lists the page listeners fill in while the page runs.

    Attached before the first navigation so the main document's own response and its
    console output are captured, not just what happens after an action.
    """

    console_errors: list[ConsoleEntry] = field(default_factory=list)
    failed_requests: list[FailedRequest] = field(default_factory=list)
    main_status: list[int | None] = field(default_factory=list)


class BrowserEngine:
    """Owns Chromium, turns a URL into evidence, and applies validated actions."""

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

        async with self._open_page(browser, blocked) as (page, evidence):
            response = await self._navigate(page, target, blocked)
            return await self._snapshot(
                page,
                evidence,
                requested_url=target,
                started=started,
                status=response.status if response is not None else None,
            )

    async def perform(self, url: HttpUrl, action: BrowserAction) -> ActionResult:
        """Open ``url``, perform ``action`` once, and report the resulting page.

        The returned observation describes the page *after* the action (including any
        navigation it caused), so a caller can compare it with a prior
        :meth:`observe` to see what changed.

        Raises the same target and navigation errors as :meth:`observe`, plus
        :class:`ActionTimeoutError` when the element never becomes actionable and
        :class:`ActionFailedError` when the action cannot be performed at all.
        """
        target = str(url)
        self._target_guard(target)

        browser = await self._ensure_browser()
        started = perf_counter()
        blocked: list[str] = []

        async with self._open_page(browser, blocked) as (page, evidence):
            # An action is only meaningful on a loaded page, so the episode always
            # begins with the same navigation `observe` would do.
            await self._navigate(page, target, blocked)

            action_started = perf_counter()
            await self._apply(page, action, blocked)
            action_ms = round((perf_counter() - action_started) * 1000)

            observation = await self._snapshot(
                page,
                evidence,
                requested_url=target,
                started=started,
                status=evidence.main_status[-1] if evidence.main_status else None,
            )

        return ActionResult(
            action=action.type,
            target=action.target,
            value_length=len(action.value) if isinstance(action, FillAction) else None,
            duration_ms=action_ms,
            observation=observation,
        )

    async def open_episode(self, url: HttpUrl) -> BrowserEpisode:
        """Open ``url`` once and hand back a page that stays open across steps.

        This is the stateful counterpart to :meth:`observe` and :meth:`perform`. A
        run needs it: a fill followed by a click only means anything if the click
        lands on the page the fill left behind. The caller owns the episode and must
        ``await episode.close()`` — a leaked episode is a leaked Chromium context.

        Raises the same target and navigation errors as :meth:`observe`, and closes
        the context itself if the first navigation fails.
        """
        target = str(url)
        self._target_guard(target)

        browser = await self._ensure_browser()
        blocked: list[str] = []
        stack = AsyncExitStack()
        try:
            page, evidence = await stack.enter_async_context(self._open_page(browser, blocked))
            response = await self._navigate(page, target, blocked)
        except BaseException:
            with contextlib.suppress(Exception):
                await stack.aclose()
            raise

        return BrowserEpisode(
            self,
            stack=stack,
            page=page,
            evidence=evidence,
            blocked=blocked,
            requested_url=target,
            initial_status=response.status if response is not None else None,
        )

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

    @asynccontextmanager
    async def _open_page(
        self, browser: Browser, blocked: list[str]
    ) -> AsyncIterator[tuple[Page, _Evidence]]:
        """A fresh context and page whose every request passes the guard.

        A fresh context per episode isolates cookies and storage, and gives the request
        guard a lifetime that ends with this navigation. Service workers are blocked
        because their requests bypass routing, and routing is the SSRF guard.
        """
        context = await browser.new_context(
            ignore_https_errors=False, service_workers="block"
        )
        try:
            await context.route("**/*", self._guarded_route(blocked))
            page = await context.new_page()
            # Attach before navigating so the main document is already being watched.
            evidence = self._attach_evidence(page, blocked)
            yield page, evidence
        finally:
            await context.close()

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

    async def _apply(
        self, page: Page, action: BrowserAction, blocked: list[str]
    ) -> None:
        """Perform one validated action, then let the page settle.

        Nothing here parses free text: the target grammar and the key name were checked
        by the action's schema, so the only strings that reach Playwright are ones this
        codebase has already accepted.
        """
        timeout = action.timeout_ms
        label = action.target or "the page"

        try:
            if isinstance(action, FillAction):
                await build_locator(page, action.target).fill(action.value, timeout=timeout)
            elif isinstance(action, PressAction):
                # A page-level press focuses the body, which is where an Escape or an
                # arrow key is usually meant to go.
                locator = (
                    build_locator(page, action.target)
                    if action.target is not None
                    else page.locator("body")
                )
                await locator.press(action.key, timeout=timeout)
            elif isinstance(action, ClickAction):
                await build_locator(page, action.target).click(timeout=timeout)
            else:  # pragma: no cover - BrowserAction is a closed union
                raise ActionFailedError(f"Unsupported action '{action.type}'.")
        except async_api.TimeoutError as exc:
            raise ActionTimeoutError(
                f"'{action.type}' on '{label}' did not complete within {timeout} ms; "
                "the element never became actionable."
            ) from exc
        except async_api.Error as exc:
            if blocked:
                raise InvalidTargetError(
                    f"'{action.type}' requested the disallowed address '{blocked[0]}'; "
                    "the request was blocked."
                ) from exc
            raise ActionFailedError(
                f"'{action.type}' on '{label}' could not be performed: {exc}"
            ) from exc

        await self._settle(page)
        # A click can navigate, and that request goes through the same guard. Refusing
        # after the fact still fails the call, so a blocked hop is never silently kept.
        if blocked:
            raise InvalidTargetError(
                f"'{action.type}' requested the disallowed address '{blocked[0]}'; "
                "the request was blocked."
            )

    async def _settle(self, page: Page) -> None:
        """Give the page a moment to react to the action, without demanding it.

        Both waits are best-effort: a page that never goes quiet is a page that polls,
        not a failed action, and its evidence is still worth reporting.
        """
        with contextlib.suppress(async_api.TimeoutError):
            await page.wait_for_load_state("load", timeout=SETTLE_TIMEOUT_MS)
        with contextlib.suppress(async_api.TimeoutError):
            await page.wait_for_load_state("networkidle", timeout=SETTLE_TIMEOUT_MS)

    def _guarded_route(self, blocked: list[str]) -> Callable[[Route], Awaitable[None]]:
        """Build a route handler that vets every request the context makes.

        This is the second SSRF layer: the initial URL is checked by ``observe``, and
        this catches redirects and subresources, which the first check cannot see.
        One approved origin is remembered per episode to avoid a DNS lookup per asset.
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

    async def _snapshot(
        self,
        page: Page,
        evidence: _Evidence,
        *,
        requested_url: str,
        started: float,
        status: int | None,
    ) -> PageObservation:
        """Read the page and assemble the observation every caller returns."""
        snapshot = await page.evaluate(DOM_SNAPSHOT_SCRIPT)
        return PageObservation(
            requested_url=requested_url,
            final_url=page.url,
            status=status,
            duration_ms=round((perf_counter() - started) * 1000),
            dom=DomSnapshot.model_validate(snapshot),
            console_errors=evidence.console_errors,
            failed_requests=evidence.failed_requests,
        )

    def _attach_evidence(self, page: Page, blocked: list[str]) -> _Evidence:
        """Attach every listener that turns page activity into evidence."""
        evidence = _Evidence()
        self._collect_console_errors(page, evidence.console_errors)
        self._collect_failed_requests(page, blocked, evidence.failed_requests)
        self._track_main_status(page, evidence.main_status)
        return evidence

    def _track_main_status(self, page: Page, statuses: list[int | None]) -> None:
        """Remember the status of each main-frame document, in order.

        The last entry is the page's current status, which is what matters after a
        click that navigated somewhere.
        """
        main_frame = page.main_frame

        def on_response(response: Response) -> None:
            request = response.request
            if request.is_navigation_request() and request.frame == main_frame:
                statuses.append(response.status)

        page.on("response", on_response)

    def _collect_console_errors(self, page: Page, errors: list[ConsoleEntry]) -> None:
        """Attach console/pageerror listeners; ``errors`` fills as the page runs."""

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

    def _collect_failed_requests(
        self, page: Page, blocked: list[str], failures: list[FailedRequest]
    ) -> None:
        """Attach network listeners; requests we blocked ourselves are not evidence."""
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


class BrowserEpisode:
    """A live page that survives across steps.

    One context, one page, many steps: this is what makes a run a run rather than a
    series of unrelated visits. It keeps the same request guard as a one-shot
    navigation, so a redirect or subresource a step triggers is still vetted.

    Stateful and single-owner by design. It is not safe to drive one episode from two
    tasks at once, which is why the run service serialises steps per session.
    """

    def __init__(
        self,
        engine: BrowserEngine,
        *,
        stack: AsyncExitStack,
        page: Page,
        evidence: _Evidence,
        blocked: list[str],
        requested_url: str,
        initial_status: int | None,
    ) -> None:
        self._engine = engine
        self._stack = stack
        self._page = page
        self._evidence = evidence
        self._blocked = blocked
        self._requested_url = requested_url
        self._initial_status = initial_status
        self._started = perf_counter()
        self._open = True

    @property
    def is_open(self) -> bool:
        return self._open

    @property
    def current_url(self) -> str:
        return self._page.url

    async def observe(self) -> PageObservation:
        """Describe the page as it is right now, without changing it."""
        self._ensure_open()
        return await self._engine._snapshot(
            self._page,
            self._evidence,
            requested_url=self._requested_url,
            started=self._started,
            status=self._current_status(),
        )

    async def perform(self, action: BrowserAction) -> ActionResult:
        """Perform one validated action on this page, then describe the result."""
        self._ensure_open()
        self._blocked.clear()

        action_started = perf_counter()
        await self._engine._apply(self._page, action, self._blocked)
        action_ms = round((perf_counter() - action_started) * 1000)

        observation = await self.observe()
        return ActionResult(
            action=action.type,
            target=action.target,
            value_length=len(action.value) if isinstance(action, FillAction) else None,
            duration_ms=action_ms,
            observation=observation,
        )

    async def close(self) -> None:
        """Close the page and its context. Idempotent."""
        if not self._open:
            return
        self._open = False
        with contextlib.suppress(Exception):
            await self._stack.aclose()

    def _current_status(self) -> int | None:
        statuses = self._evidence.main_status
        return statuses[-1] if statuses else self._initial_status

    def _ensure_open(self) -> None:
        if not self._open:
            raise NavigationFailedError("This browser episode has already been closed.")


def _origin(url: str) -> str:
    parts = urlsplit(url)
    return f"{parts.scheme}://{parts.netloc}"


_engine = BrowserEngine()


def get_browser_engine() -> BrowserEngine:
    """FastAPI dependency / app-wide accessor for the shared engine."""
    return _engine
