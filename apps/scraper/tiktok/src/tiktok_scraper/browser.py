"""Manage persistent browsers, automated CAPTCHA solving and bounded human recovery."""

import ctypes
import fcntl
import gc
import logging
import re
import threading
import time
from concurrent.futures import ThreadPoolExecutor
from contextlib import contextmanager
from contextvars import copy_context
from typing import Any, Callable, Iterator, TypeVar
from urllib.parse import urlsplit

from playwright.sync_api import Page
from scraper_shared.diagnostics import failure_scope, log_failure
from scraper_shared.logging import log_event
from trend_contracts import Source

from tiktok_scraper.captcha import api_from_settings, solve_challenge
from tiktok_scraper.config import ScraperSettings
from tiktok_scraper.engine import (
    PlaywrightError,
    PlaywrightTimeoutError,
    sync_playwright,
)
from tiktok_scraper.errors import (
    AccessDeniedError,
    AuthRequiredError,
    BrowserError,
    ChallengeRequiredError,
    CrawlTimeoutError,
    RateLimitedError,
    TargetUnavailableError,
)
from tiktok_scraper.pacing import wait_with_jitter
from tiktok_scraper.responses import retry_after_seconds
from tiktok_scraper.timeouts import Deadline

# Window size of a Patchright browser: it shows the real window instead of an emulated viewport, so
# the page keeps about the 1280x900 area the scroll and pointer coordinates were written for.
PATCHRIGHT_WINDOW_SIZE = "--window-size=1280,1000"
# Google Chrome no longer falls back to software WebGL on a GPU-less display (Xvfb), so the page sees
# no WebGL at all, a stronger bot signal than the SwiftShader renderer Playwright's Chromium reports.
PATCHRIGHT_SOFTWARE_WEBGL = "--enable-unsafe-swiftshader"
CHALLENGE_MARKERS = ("drag the slider", "slide to verify", "verify to continue", "complete the puzzle", "kéo thanh trượt", "trượt để xác minh", "verify that you are human")
ResultT = TypeVar("ResultT")


def trusted_url(url: str) -> bool:
    """Accept only credential-free HTTPS URLs on TikTok's public web origins."""

    parsed = urlsplit(url)
    try:
        return parsed.scheme == "https" and parsed.hostname in {"www.tiktok.com", "tiktok.com"} and parsed.port in (None, 443) and parsed.username is None and parsed.password is None
    except ValueError:
        return False


def navigate(page: Page, url: str, settings: ScraperSettings, budget: Deadline) -> None:
    """Navigate within budget or raise a sanitized HTTP, redirect, or browser failure."""

    if not trusted_url(url):
        raise ValueError("Only public TikTok navigation URLs are allowed")
    try:
        response = page.goto(url, wait_until="domcontentloaded", timeout=budget.timeout(settings.browser_timeout_seconds) * 1000)
    except PlaywrightError as failure:
        log_failure(failure, source="tiktok", stage="navigation", page=page, timeout_seconds=settings.browser_timeout_seconds)
        try:
            budget.remaining()
        except CrawlTimeoutError as error:
            raise error from None
        match = re.search(r"net::(ERR_[A-Z_]+)", str(failure))
        if match and match[1] == "ERR_HTTP_RESPONSE_CODE_FAILURE":
            raise AccessDeniedError(
                "TikTok denied navigation before exposing an HTTP response",
                code="ACCESS_DENIED_HTTP_RESPONSE_FAILURE",
            ) from None
        code = f"NAVIGATION_{match[1]}" if match else "NAVIGATION_FAILED"
        raise TargetUnavailableError("TikTok navigation did not complete", code=code) from None
    if not trusted_url(page.url):
        raise BrowserError("TikTok redirected to an unexpected origin", code="UNEXPECTED_ORIGIN")
    if response is None:
        raise TargetUnavailableError("TikTok navigation returned no response")
    if response.status == 429:
        raise RateLimitedError("TikTok rate limited this poll",
                               retry_after_seconds=retry_after_seconds(response.headers.get("retry-after")))
    if response.status == 403:
        raise AccessDeniedError("TikTok denied detail access with HTTP 403")
    if response.status >= 400:
        raise TargetUnavailableError(
            "TikTok returned an unsuccessful HTTP status", code=f"HTTP_{response.status}",
        )


def visible_element(page: Page, selector: str, timeout: float) -> bool:
    """Probe a visible element with a bounded wait instead of an unbounded DOM count."""

    try:
        page.locator(selector).first.wait_for(state="visible", timeout=timeout * 1000)
    except PlaywrightTimeoutError:
        return False
    return True


def page_has_challenge(page: Page, timeout: float) -> bool:
    """Inspect visible challenge elements and experiment-proven verification phrases."""

    body = page.locator("body").inner_text(timeout=timeout * 1000).lower()
    if any(marker in body for marker in CHALLENGE_MARKERS):
        return True
    selectors = 'iframe[src*="captcha"]:visible, iframe[src*="verify"]:visible, [id*="captcha"]:visible, [class*="captcha-verify"]:visible'
    return visible_element(page, selectors, min(timeout, 0.25))


def solve_automatically(page: Page, settings: ScraperSettings, budget: Deadline) -> bool:
    """Let the configured solver clear the visible challenge; False when it is off or fails."""

    api = api_from_settings(settings, page)
    if api is None:
        return False
    return solve_challenge(
        page, api, budget, settings.captcha_max_attempts,
        lambda: page_has_challenge(page, budget.timeout(settings.browser_timeout_seconds)),
        reload=lambda: navigate(page, page.url, settings, budget),
        reload_rounds=settings.captcha_reload_rounds,
    )


def wait_for_manual_verification(page: Page, settings: ScraperSettings, budget: Deadline, until: float) -> None:
    """Wait for external verification within the shared recovery and collection deadlines.

    Args:
        page: Existing visible browser page; no challenge controls are operated.
        settings: Manual-wait and browser timeout configuration.
        budget: Target or poll deadline, including cancellation checkpoints.
        until: Monotonic deadline shared by every challenge in this recovery episode.
    Raises:
        ChallengeRequiredError: Manual verification is disabled or its deadline expires.
        CrawlTimeoutError: The target or poll deadline expires first.
    """

    if settings.headless or not settings.challenge_wait_seconds:
        raise ChallengeRequiredError("TikTok requires manual verification in a visible session")
    budget.remaining()
    if time.monotonic() >= until:
        raise ChallengeRequiredError("TikTok verification was not completed within its wait budget")
    page.bring_to_front()
    while True:
        budget.remaining()
        remaining = until - time.monotonic()
        if remaining <= 0:
            raise ChallengeRequiredError("TikTok verification was not completed within its wait budget")
        try:
            pending = page_has_challenge(page, min(remaining, budget.timeout(settings.browser_timeout_seconds)))
        except PlaywrightTimeoutError as error:
            # A stalled observation cannot confirm that external verification succeeded.
            log_failure(error, source="tiktok", stage="manual_verification", page=page)
            budget.remaining()
            if time.monotonic() >= until:
                raise ChallengeRequiredError("TikTok verification was not completed within its wait budget") from None
            pending = True
        if not pending:
            log_event(logging.getLogger("scraper.tiktok"), logging.INFO, "manual_verification_completed", source=Source.TIKTOK)
            return
        budget.wait(page, min(0.5, max(0.001, until - time.monotonic())))


def check_page_access(page: Page, settings: ScraperSettings, budget: Deadline) -> None:
    """Recover access with a bounded manual fallback, including repeated challenges.

    Args:
        page: Existing trusted source page.
        settings: Browser, recovery and manual-wait configuration.
        budget: Current target or poll deadline.
    Raises:
        BrowserError: The origin is untrusted or access cannot be recovered in budget.
    """

    with failure_scope("tiktok", "auth", page=page):
        if not trusted_url(page.url):
            raise BrowserError("TikTok page origin is not trusted", code="UNEXPECTED_ORIGIN")
        if page_has_challenge(page, budget.timeout(settings.browser_timeout_seconds)):
            until = time.monotonic() + settings.challenge_wait_seconds
            # Preserve the existing initial and post-recovery solver opportunities;
            # repeated manual challenges must not grant additional automatic attempts.
            automatic_checks = 2
            while True:
                budget.remaining()
                solved = False
                if automatic_checks:
                    automatic_checks -= 1
                    log_event(logging.getLogger("scraper.tiktok"), logging.INFO, "challenge_detected", source=Source.TIKTOK)
                    solved = solve_automatically(page, settings, budget)
                if solved:
                    log_event(logging.getLogger("scraper.tiktok"), logging.INFO, "automatic_verification_completed", source=Source.TIKTOK)
                else:
                    log_event(logging.getLogger("scraper.tiktok"), logging.WARNING, "manual_verification_required", source=Source.TIKTOK, error_code="CHALLENGE_REQUIRED")
                    wait_for_manual_verification(page, settings, budget, until)
                if settings.challenge_pause_max_seconds <= 0:
                    break
                # Rest after any cleared challenge, with or without crawl pacing: an immediate burst re-triggers it.
                wait_with_jitter(page, budget, settings.challenge_pause_min_seconds, settings.challenge_pause_max_seconds)
                if not page_has_challenge(page, budget.timeout(settings.browser_timeout_seconds)):
                    break
        if "/login" in urlsplit(page.url).path.lower() or visible_element(page, 'input[type="password"]:visible', budget.timeout(0.25)):
            raise AuthRequiredError("TikTok requires manual login in the persistent session")


def launch_options(settings: ScraperSettings, timeout_seconds: float) -> dict[str, Any]:
    """Build the persistent-context launch keywords of the configured engine.

    The upstream engine keeps its historical emulated 1280x900 viewport. Patchright follows its own
    guidance for an undetected session: no emulated viewport (a real window whose inner and outer
    sizes agree), plus software WebGL so Google Chrome on a GPU-less display still exposes WebGL.

    @param settings: Browser engine, channel, locale, time zone and GPU workaround to apply.
    @param timeout_seconds: Launch timeout already bounded by the caller's deadline.
    @returns: Keyword arguments for ``chromium.launch_persistent_context``.
    """

    args = ["--disable-gpu"] if settings.disable_gpu else []
    options: dict[str, Any] = {
        "headless": settings.headless, "locale": "vi-VN", "timezone_id": settings.timezone_id,
        "timeout": timeout_seconds * 1000,
    }
    if settings.browser_channel:
        options["channel"] = settings.browser_channel
    if settings.browser_engine == "patchright":
        options["no_viewport"] = True
        args = [*args, PATCHRIGHT_WINDOW_SIZE, PATCHRIGHT_SOFTWARE_WEBGL]
    else:
        options["viewport"] = {"width": 1280, "height": 900}
    options["args"] = args
    return options


@contextmanager
def open_browser(settings: ScraperSettings, budget: Deadline) -> Iterator[Page]:
    """Lock one profile across processes and close its browser after the bounded poll."""

    settings.session_dir.mkdir(mode=0o700, parents=True, exist_ok=True)
    stage, page = "launch", None
    started_at = time.monotonic()
    with (settings.session_dir / ".scraper.lock").open("a") as lock:
        try:
            fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError as failure:
            log_failure(failure, source="tiktok", stage="launch", error_code="SESSION_IN_USE")
            raise BrowserError("TikTok session is already in use", code="SESSION_IN_USE") from None
        try:
            with sync_playwright(settings.browser_engine) as playwright:
                context = playwright.chromium.launch_persistent_context(
                    str(settings.session_dir), **launch_options(settings, budget.timeout(settings.browser_timeout_seconds)),
                )
                try:
                    context.set_default_timeout(settings.browser_timeout_seconds * 1000)
                    page = context.pages[0] if context.pages else context.new_page()
                    stage = "collection"
                    started_at = time.monotonic()
                    yield page
                finally:
                    try:
                        context.close()
                    except PlaywrightError:
                        stage = "cleanup"
                        raise
        except PlaywrightError as failure:
            log_failure(failure, source="tiktok", stage=stage, page=page, started_at=started_at,
                        timeout_seconds=settings.browser_timeout_seconds)
            try:
                budget.remaining()
            except CrawlTimeoutError as error:
                raise error from None
            raise BrowserError("TikTok browser operation failed; inspect the persistent session manually") from None


class PersistentBrowserRuntime:
    """Own one persistent Chromium context on one dedicated thread until service shutdown."""

    def __init__(self, settings: ScraperSettings, logger: logging.Logger) -> None:
        """Initialize a single-thread executor without launching Chromium yet."""

        self._settings = settings
        self._logger = logger
        self._executor = ThreadPoolExecutor(max_workers=1, thread_name_prefix="tiktok-browser")
        self._playwright = None
        self._context = None
        self._page: Page | None = None
        self._lock_file = None
        self._closed = False
        self._owner_thread_id: int | None = None

    def start(self) -> None:
        """Mark the runtime ready; Chromium launches lazily on each run() to avoid idle RAM bloat."""

        if self._closed:
            raise RuntimeError("TikTok browser runtime is closed")

    def run(self, budget: Deadline, operation: Callable[[Page], ResultT]) -> ResultT:
        """Execute one poll operation on the persistent context's owner thread."""

        if self._closed:
            raise BrowserError("TikTok browser runtime is stopped", code="BROWSER_RUNTIME_STOPPED")
        return self._executor.submit(copy_context().run, self._execute, budget, operation).result()

    def close(self) -> None:
        """Close Chromium and release the profile only when the service shuts down."""

        if self._closed:
            return
        self._closed = True
        self._executor.submit(self._close_resources).result()
        self._executor.shutdown(wait=True)

    def replace_page(self, page: Page, budget: Deadline, *, discard_challenge: bool = False) -> Page:
        """Replace only the owned page on its Playwright thread, preserving the context.

        Args:
            page: Owned page to close.
            budget: Poll deadline.
            discard_challenge: Close the page even when it shows a challenge.
        Raises:
            BrowserError: The caller runs on another thread or the page is not owned.
            ChallengeRequiredError: The page shows a challenge and ``discard_challenge`` is off.
        """

        if threading.get_ident() != self._owner_thread_id:
            raise BrowserError("TikTok page replacement requires its owner thread", code="BROWSER_OWNER_THREAD_REQUIRED")
        if page is not self._page or self._context is None:
            raise BrowserError("TikTok page is not owned by this runtime", code="UNOWNED_BROWSER_PAGE")
        budget.remaining()
        if not discard_challenge and page_has_challenge(page, budget.timeout(self._settings.browser_timeout_seconds)):
            raise ChallengeRequiredError("Complete verification before replacing the owned page")
        replacement = self._context.new_page()
        self._page = replacement
        page.close()
        log_event(self._logger, logging.INFO, "browser_page_replaced", source=Source.TIKTOK)
        return replacement

    def _ensure_started(self, budget: Deadline) -> None:
        """Create Playwright, profile lock, context, and page once on the owner thread."""

        self._owner_thread_id = threading.get_ident()
        if self._page is not None:
            try:
                if not self._page.is_closed():
                    # A crashed renderer still reports is_closed() == False; probe JS execution.
                    self._page.evaluate("1")
                    return
            except PlaywrightError as failure:
                log_failure(failure, source="tiktok", stage="launch", page=self._page)
        self._close_resources()
        self._settings.session_dir.mkdir(mode=0o700, parents=True, exist_ok=True)
        lock_file = (self._settings.session_dir / ".scraper.lock").open("a")
        try:
            fcntl.flock(lock_file, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError as failure:
            log_failure(failure, source="tiktok", stage="launch", error_code="SESSION_IN_USE")
            lock_file.close()
            raise BrowserError("TikTok session is already in use", code="SESSION_IN_USE") from None
        self._lock_file = lock_file
        try:
            playwright = sync_playwright(self._settings.browser_engine).start()
            context = playwright.chromium.launch_persistent_context(
                str(self._settings.session_dir),
                **launch_options(self._settings, budget.timeout(self._settings.browser_timeout_seconds)),
            )
            context.set_default_timeout(self._settings.browser_timeout_seconds * 1000)
            self._playwright = playwright
            self._context = context
            self._page = context.pages[0] if context.pages else context.new_page()
        except PlaywrightError as failure:
            log_failure(failure, source="tiktok", stage="launch", page=self._page, timeout_seconds=self._settings.browser_timeout_seconds)
            self._close_resources()
            raise BrowserError("TikTok persistent browser could not start") from None

    def _execute(self, budget: Deadline, operation: Callable[[Page], ResultT]) -> ResultT:
        """Launch Chromium for one operation and release it afterwards unless a challenge needs manual action."""

        self._ensure_started(budget)
        keep_open = False
        try:
            return operation(self._page)
        except ChallengeRequiredError:
            keep_open = True
            raise
        except PlaywrightError as failure:
            log_failure(failure, source="tiktok", stage="collection", page=self._page)
            raise BrowserError("TikTok browser disconnected during collection") from None
        finally:
            if not keep_open:
                self._close_resources()
                _trim_heap()

    def _close_resources(self) -> None:
        """Best-effort close owned resources while always releasing the filesystem lock."""

        if self._context is not None:
            try:
                self._context.close()
            except PlaywrightError as failure:
                log_failure(failure, source="tiktok", stage="cleanup", page=self._page)
                log_event(
                    self._logger, logging.WARNING, "browser_close_failed",
                    source=Source.TIKTOK, error_code="BROWSER_CLOSE_FAILED",
                )
        if self._playwright is not None:
            try:
                self._playwright.stop()
            except PlaywrightError as failure:
                log_failure(failure, source="tiktok", stage="cleanup", page=self._page)
                log_event(
                    self._logger, logging.WARNING, "playwright_stop_failed",
                    source=Source.TIKTOK, error_code="BROWSER_CLOSE_FAILED",
                )
        if self._lock_file is not None:
            fcntl.flock(self._lock_file, fcntl.LOCK_UN)
            self._lock_file.close()
        self._page = None
        self._context = None
        self._playwright = None
        self._lock_file = None


def _trim_heap() -> None:
    """Collect Python garbage and ask glibc to return freed heap arenas to the OS."""

    gc.collect()
    try:
        ctypes.CDLL("libc.so.6").malloc_trim(0)
    except OSError:
        return


def setup_session(settings: ScraperSettings) -> None:
    """Open a time-bounded manual login/verification window without asserting authentication."""

    if settings.headless:
        raise ValueError("Manual session setup requires TIKTOK_HEADLESS=false and a display")
    budget = Deadline.after(settings.session_setup_timeout_seconds)
    with open_browser(settings, budget) as page:
        navigate(page, "https://www.tiktok.com/", settings, budget)
        log_event(logging.getLogger("scraper.tiktok"), logging.INFO, "manual_session_opened", source=Source.TIKTOK)
        while budget.expires_at - time.monotonic() > 0:
            if page.is_closed():
                break
            try:
                budget.wait(page, min(0.5, budget.remaining()))
            except CrawlTimeoutError:
                break
            except PlaywrightError:
                if page.is_closed():
                    break
                raise
    log_event(logging.getLogger("scraper.tiktok"), logging.INFO, "manual_session_closed", source=Source.TIKTOK)
