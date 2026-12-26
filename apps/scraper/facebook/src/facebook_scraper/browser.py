"""Own one persistent logged-out Chrome profile and classify what Facebook shows a visitor.

The profile lives for the whole service so Facebook sees a returning visitor (its ``datr`` cookie)
instead of a brand-new one on every poll. The scraper never logs in: a login or checkpoint redirect
stops the poll instead of being worked around.
"""

import ctypes
import fcntl
import gc
import logging
import re
import threading
from concurrent.futures import ThreadPoolExecutor
from contextvars import copy_context
from dataclasses import dataclass
from enum import StrEnum
from typing import Any, Callable, Protocol, TypeVar
from urllib.parse import urlsplit

import patchright.sync_api as patchright_api
from patchright.sync_api import Page
from scraper_shared.diagnostics import failure_scope, log_failure
from scraper_shared.logging import log_event
from trend_contracts import Source

from facebook_scraper.config import ScraperSettings
from facebook_scraper.errors import (
    AccountRestrictedError,
    AuthRequiredError,
    BrowserError,
    CrawlTimeoutError,
    RateLimitedError,
    TargetUnavailableError,
)
from facebook_scraper.timeouts import Deadline

PlaywrightError = patchright_api.Error
# A real window instead of an emulated viewport, as Patchright recommends for an undetected session.
WINDOW_SIZE = "--window-size=1280,1000"
# Chrome on a GPU-less display (Xvfb) disables WebGL entirely, a stronger bot signal than SwiftShader.
SOFTWARE_WEBGL = "--enable-unsafe-swiftshader"
# Facebook's per-IP throttle page ("This page isn't available right now ... Reload page").
THROTTLE_MARKERS = ("trang này hiện không hiển thị", "this page isn't available right now",
                    "this page isn't available at the moment")
# A removed, private or mistyped target.
UNAVAILABLE_MARKERS = ("bạn hiện không xem được nội dung này", "this content isn't available",
                       "nội dung này hiện không khả dụng", "this page isn't available",
                       # A Page Facebook withholds in this country at the authorities' request.
                       "tài khoản không hiển thị tại")
CLOSE_LABELS = ("Đóng", "Close")
ACCOUNT_RESTRICTION_MARKERS = (
    "we've added restrictions to your account", "we have added restrictions to your account",
    "we suspect automated behavior", "we suspect automated behaviour",
    "chúng tôi đã thêm biện pháp hạn chế đối với tài khoản của bạn",
    "chúng tôi nghi là tài khoản của bạn có hành vi tự động",
)
NOTICE_MARKERS = ("turn on notifications", "get notifications from facebook", "bật thông báo", "nhận thông báo từ facebook")
NOTICE_PATTERN = re.compile("|".join(re.escape(marker) for marker in NOTICE_MARKERS), re.IGNORECASE)
VERIFICATION_MARKERS = ("confirm your identity", "verify your identity", "xác nhận danh tính của bạn", "xác minh danh tính của bạn")
_STATE_SCRIPT = """() => {
  const labels = %s;
  const visible = e => getComputedStyle(e).visibility !== 'hidden' && getComputedStyle(e).display !== 'none' && e.getClientRects().length > 0;
  const dialogs = [...document.querySelectorAll('[role="dialog"]')].filter(visible);
  return {
    text: (document.body ? document.body.innerText : '').slice(0, 4000),
    dialogs: dialogs.map(d => ({
      text: d.innerText.slice(0, 4000),
      closable: [...d.querySelectorAll('[aria-label]')].some(e => visible(e) && labels.includes(e.getAttribute('aria-label'))),
      login_required: [...d.querySelectorAll('input[type="password"], form[action*="/login"], a[href*="/login/"]')].some(visible)
        || [...d.querySelectorAll('button, [role="button"], input[type="submit"]')].some(e => visible(e)
          && ['log in', 'login', 'đăng nhập'].includes((e.innerText || e.value || e.getAttribute('aria-label') || '').trim().toLowerCase())),
    })),
  };
}"""
# Images, video, audio and fonts by file extension. Chrome drops matching requests itself, so unlike a
# Playwright route no request waits for Python while a poll sleeps between targets.
BLOCKED_MEDIA = tuple(f"*.{extension}*" for extension in (
    "jpg", "jpeg", "png", "webp", "gif", "avif", "mp4", "webm", "m4a", "mp3", "woff", "ttf"))
ResultT = TypeVar("ResultT")


class PageState(StrEnum):
    """Describe what a logged-out visitor currently sees."""

    OK = "OK"
    LOGIN_PROMPT = "LOGIN_PROMPT"
    WALLED = "WALLED"
    THROTTLED = "THROTTLED"
    UNAVAILABLE = "UNAVAILABLE"
    AUTH_REQUIRED = "AUTH_REQUIRED"
    VERIFICATION_REQUIRED = "VERIFICATION_REQUIRED"
    ACCOUNT_RESTRICTED = "ACCOUNT_RESTRICTED"
    NOTICE = "NOTICE"
    DIALOG_BLOCKED = "DIALOG_BLOCKED"


@dataclass(frozen=True, slots=True)
class DialogSnapshot:
    """Describe a visible dialog without treating its presence as authentication.

    @param text: Bounded visible dialog text, used locally and never logged.
    @param closable: Whether the dialog has a visible Close control.
    @param login_required: Whether visible login controls exist inside this dialog.
    """

    text: str
    closable: bool
    login_required: bool = False


@dataclass(frozen=True, slots=True)
class PageSnapshot:
    """Hold the observable signals used to classify a page.

    @param url: Current page URL.
    @param text: Leading visible text of the body.
    @param dialogs: Visible dialogs and their explicit login signals.
    """

    url: str
    text: str
    dialogs: tuple[DialogSnapshot, ...]


def classify(snapshot: PageSnapshot) -> PageState:
    """Classify a Facebook page from its URL, visible text and dialogs.

    @param snapshot: Observed page signals.
    @returns: The most restrictive applicable state.
    """

    path = urlsplit(snapshot.url).path.lower()
    if path.startswith(("/checkpoint", "/login", "/two_step_verification")):
        return PageState.AUTH_REQUIRED
    dialog_text = [" ".join(dialog.text.lower().split()) for dialog in snapshot.dialogs]
    if any(marker in text for text in dialog_text for marker in ACCOUNT_RESTRICTION_MARKERS):
        return PageState.ACCOUNT_RESTRICTED
    if any(marker in text for text in dialog_text for marker in VERIFICATION_MARKERS):
        return PageState.VERIFICATION_REQUIRED
    text = snapshot.text.lower()
    if any(marker in text for marker in THROTTLE_MARKERS):
        return PageState.THROTTLED
    if any(marker in text for marker in UNAVAILABLE_MARKERS):
        return PageState.UNAVAILABLE
    login_dialogs = [dialog for dialog in snapshot.dialogs if dialog.login_required]
    if any(not dialog.closable for dialog in login_dialogs):
        return PageState.WALLED
    if login_dialogs:
        return PageState.LOGIN_PROMPT
    if snapshot.dialogs:
        if all(dialog.closable and dialog.text.strip().splitlines()
               and dialog.text.strip().splitlines()[0].strip().lower() in NOTICE_MARKERS for dialog in snapshot.dialogs):
            return PageState.NOTICE
        return PageState.DIALOG_BLOCKED
    return PageState.OK


def snapshot(page: Page) -> PageSnapshot:
    """Read the classification signals from the live page.

    @param page: Browser page.
    @returns: Current URL, leading text and visible dialog signals.
    """

    state = page.evaluate(_STATE_SCRIPT % repr(list(CLOSE_LABELS)).replace("'", '"'))
    dialogs = tuple(DialogSnapshot(dialog.get("text") or "", bool(dialog.get("closable")),
                                   bool(dialog.get("login_required"))) for dialog in state.get("dialogs") or ())
    return PageSnapshot(page.url, state.get("text") or "", dialogs)


def raise_for_state(state: PageState) -> None:
    """Turn a blocking page state into the matching stop error.

    @param state: Classified state.
    @raises AuthRequiredError: For login redirects or identity verification.
    @raises AccountRestrictedError: For explicit account restrictions.
    @raises RateLimitedError: For Facebook's throttle page.
    @raises TargetUnavailableError: For removed, private or mistyped targets.
    """

    if state is PageState.AUTH_REQUIRED:
        raise AuthRequiredError("Facebook redirected the logged-out session to login or a checkpoint")
    if state is PageState.VERIFICATION_REQUIRED:
        raise AuthRequiredError("Facebook requested identity verification", code="CHALLENGE_REQUIRED")
    if state is PageState.THROTTLED:
        raise RateLimitedError("Facebook throttled this IP", code="FACEBOOK_THROTTLED")
    if state is PageState.UNAVAILABLE:
        raise TargetUnavailableError("Facebook reports the content as unavailable", code="CONTENT_UNAVAILABLE")
    if state is PageState.ACCOUNT_RESTRICTED:
        raise AccountRestrictedError("Facebook displayed an account restriction requiring operator review")
    if state is PageState.DIALOG_BLOCKED:
        raise TargetUnavailableError("Facebook displayed an unrecognized blocking dialog", code="DIALOG_BLOCKED")


# Facebook sets c_user (the account ID) only for a signed-in browser.
SESSION_COOKIE = "c_user"
LOGIN_URL = "https://www.facebook.com/login/"


def has_session(page: Page) -> bool:
    """Tell whether the persistent profile currently holds a signed-in Facebook session.

    @param page: Any page of the persistent context.
    @returns: True when the ``c_user`` cookie is present for facebook.com.
    """

    return any(cookie.get("name") == SESSION_COOKIE and cookie.get("value")
               for cookie in page.context.cookies("https://www.facebook.com"))


def check_access(page: Page, settings: ScraperSettings, *, budget: Deadline | None = None) -> PageState:
    """Classify the current page and stop on anything the configured auth mode cannot handle.

    Logged out, a login redirect or an unavailable page concerns one target, so it fails that target with
    ``LOGIN_REQUIRED`` or ``NOT_PUBLIC``. Facebook serves the same page for a Page that needs sign-in, a
    removed one and a mistyped one, so ``NOT_PUBLIC`` covers all three. Facebook's throttle page also appears
    for a single broken post, so it fails the target with ``PAGE_NOT_SERVED`` and the caller decides after the
    next page. A checkpoint has no account to verify; it is reported as a block of this IP.

    Only recognized notification opt-ins may be closed within a collection deadline. Restrictions,
    verification requests and unknown dialogs remain actionable errors instead of generic login walls.

    @param page: Browser page after navigation.
    @param settings: Auth mode.
    @param budget: Active collection deadline; permits closing one recognized notification opt-in.
    @returns: The page state when collection may continue.
    @raises AuthRequiredError: In session mode for checkpoints, login redirects or a lost session.
    @raises AccountRestrictedError: When Facebook explicitly restricts the account.
    @raises RateLimitedError: Logged out for a checkpoint, in session mode for Facebook's throttle page.
    @raises TargetUnavailableError: For unavailable or unserved targets, unknown dialogs or session login gates.
    """

    with failure_scope("facebook", "auth", page=page):
        observed = snapshot(page)
        state = classify(observed)
        if state is PageState.NOTICE and budget is not None:
            selector = ", ".join(f'[aria-label="{label}"]' for label in CLOSE_LABELS)
            button = page.get_by_role("dialog").filter(has_text=NOTICE_PATTERN).locator(selector).first
            button.click(timeout=budget.timeout(5) * 1000)
            button.wait_for(state="hidden", timeout=budget.timeout(5) * 1000)
            observed = snapshot(page)
            state = classify(observed)
            if state is PageState.NOTICE:
                state = PageState.DIALOG_BLOCKED
    # The legacy public code groups checkpoints with login; diagnostics can be more precise.
    diagnostic_code = "CHALLENGE_REQUIRED" if state is PageState.VERIFICATION_REQUIRED or urlsplit(observed.url).path.lower().startswith(("/checkpoint", "/two_step_verification")) else None
    with failure_scope("facebook", "auth", page=page, error_code=diagnostic_code):
        if state is PageState.ACCOUNT_RESTRICTED:
            raise_for_state(state)
        if settings.auth_mode == "session" and state not in {PageState.AUTH_REQUIRED, PageState.VERIFICATION_REQUIRED}:
            if not has_session(page):
                raise AuthRequiredError("The Facebook account session is no longer signed in", code="SESSION_EXPIRED")
            if state in {PageState.LOGIN_PROMPT, PageState.WALLED}:
                # Cookie c_user is still present; treat a per-target soft wall or login prompt as a
                # target-level gate so one throttled search does not abort the poll as SESSION_EXPIRED.
                raise TargetUnavailableError("Facebook gated this target despite an active session", code="TARGET_GATED")
        if settings.auth_mode == "logged_out":
            if state is PageState.AUTH_REQUIRED and urlsplit(observed.url).path.lower().startswith("/login"):
                raise TargetUnavailableError("Facebook asks for sign-in to show this target", code="LOGIN_REQUIRED")
            if state is PageState.UNAVAILABLE:
                raise TargetUnavailableError("Facebook shows this target to no logged-out visitor", code="NOT_PUBLIC")
            if state is PageState.THROTTLED:
                raise TargetUnavailableError("Facebook did not serve this page now", code="PAGE_NOT_SERVED")
            if state in {PageState.AUTH_REQUIRED, PageState.VERIFICATION_REQUIRED}:
                raise RateLimitedError("Facebook asks this logged-out visitor for verification", code="FACEBOOK_THROTTLED")
        raise_for_state(state)
        return state


def block_media(page: Page) -> bool:
    """Stop the page from downloading images, video, audio and fonts until its browser closes.

    Only polls call this: the operator login needs images for captchas and checkpoints, and runs in its
    own browser launch.

    @param page: Page of the persistent context.
    @returns: True when blocking is active; False when Chrome refused, in which case the poll continues
        with media enabled.
    """

    try:
        session = page.context.new_cdp_session(page)
        session.send("Network.enable")
        session.send("Network.setBlockedURLs", {"urls": list(BLOCKED_MEDIA)})
    except PlaywrightError as failure:
        log_failure(failure, source="facebook", stage="launch", page=page, error_code="MEDIA_BLOCK_FAILED")
        return False
    return True


def dismiss_login_prompt(page: Page, budget: Deadline) -> bool:
    """Close the dismissable login dialog Facebook shows logged-out visitors.

    @param page: Browser page.
    @param budget: Active deadline bounding the click.
    @returns: True when a close button was clicked; False when none exists or the click failed
        (the collector then scrolls under the dialog and stops at the wall as usual).
    """

    selector = ", ".join(f'[role="dialog"] [aria-label="{label}"]' for label in CLOSE_LABELS)
    button = page.locator(selector)
    try:
        if not button.count():
            return False
        button.first.click(timeout=budget.timeout(5) * 1000)
    except PlaywrightError:
        return False
    return True


def _is_page_crashed_or_closed(failure: PlaywrightError, page: Page) -> bool:
    """Return whether a Playwright error indicates a crashed tab or disconnected browser.

    @param failure: Playwright exception raised during navigation or page interaction.
    @param page: Browser page involved in the operation.
    @returns: True when the page cannot be reused and the browser runtime must recycle it.
    """

    target_closed = getattr(patchright_api, "TargetClosedError", None)
    if target_closed is not None and isinstance(failure, target_closed):
        return True
    message = str(failure).lower()
    if any(marker in message for marker in ("page crashed", "target closed", "browser has been closed")):
        return True
    try:
        return page.is_closed() is True
    except PlaywrightError:
        return True


def navigate(page: Page, url: str, settings: ScraperSettings, budget: Deadline, allowed: Callable[[str], bool]) -> int | None:
    """Navigate within budget to an allowlisted URL and reject unexpected origins.

    @param page: Browser page.
    @param url: Destination.
    @param settings: Browser timeout.
    @param budget: Active deadline.
    @param allowed: Origin check applied before and after navigation.
    @returns: HTTP status of the main document, or None when the browser reported none.
    @raises ValueError: When the destination is not allowlisted.
    @raises BrowserError: On navigation failure, crashed page, or redirect to an unexpected origin.
    """

    if not allowed(url):
        raise ValueError("Navigation URL is not allowlisted")
    try:
        response = page.goto(url, wait_until="domcontentloaded", timeout=budget.timeout(settings.browser_timeout_seconds) * 1000)
    except PlaywrightError as failure:
        log_failure(failure, source="facebook", stage="navigation", page=page, timeout_seconds=settings.browser_timeout_seconds)
        budget.remaining()
        if _is_page_crashed_or_closed(failure, page):
            raise BrowserError("Facebook browser page crashed during navigation", code="PAGE_CRASHED") from None
        match = re.search(r"net::(ERR_[A-Z_]+)", str(failure))
        raise TargetUnavailableError("Navigation did not complete", code=f"NAVIGATION_{match[1]}" if match else "NAVIGATION_FAILED") from None
    if not allowed(page.url) and classify(PageSnapshot(page.url, "", ())) is not PageState.AUTH_REQUIRED:
        raise BrowserError("Navigation redirected to an unexpected origin", code="UNEXPECTED_ORIGIN")
    return response.status if response is not None else None


def launch_options(settings: ScraperSettings, timeout_seconds: float) -> dict[str, Any]:
    """Build the persistent-context launch keywords.

    @param settings: Channel, headless flag and time zone.
    @param timeout_seconds: Launch timeout already bounded by the caller.
    @returns: Keyword arguments for ``chromium.launch_persistent_context``.
    """

    options: dict[str, Any] = {
        "headless": settings.headless, "locale": "vi-VN", "timezone_id": settings.timezone_id,
        "timeout": timeout_seconds * 1000, "no_viewport": True, "args": [WINDOW_SIZE, SOFTWARE_WEBGL],
    }
    if settings.disable_gpu:
        # A host display reached from a container (the --login window) can render black with GPU compositing.
        options["args"] = ["--disable-gpu", *options["args"]]
    if settings.browser_channel:
        options["channel"] = settings.browser_channel
    return options


def wait_for_session(page: Page, budget: Deadline, logger: logging.Logger, *, navigation_seconds: float, poll_seconds: float = 2) -> bool:
    """Show the login page in the given window and wait until an operator has signed in.

    The scraper only navigates and polls the cookie jar; the operator types the credentials and clears
    any checkpoint in the window. Nothing typed is read, logged or stored.

    @param page: Page of the persistent profile, visible to the operator (local display or noVNC).
    @param budget: Deadline of the wait.
    @param logger: Structured logger.
    @param navigation_seconds: Timeout of the navigation to the login page.
    @param poll_seconds: Interval between session checks.
    @returns: True when a signed-in session was observed before the page closed or the deadline.
    """

    if not has_session(page):
        page.goto(LOGIN_URL, wait_until="domcontentloaded", timeout=budget.timeout(navigation_seconds) * 1000)
    log_event(logger, logging.INFO, "login_window_opened", source=Source.FACEBOOK)
    while True:
        if page.is_closed():
            return False
        if has_session(page) and classify(PageSnapshot(page.url, "", ())) is not PageState.AUTH_REQUIRED:
            return True
        try:
            budget.wait(page, poll_seconds)
        except CrawlTimeoutError:
            return False


def login(settings: ScraperSettings, logger: logging.Logger, poll_seconds: float = 2) -> bool:
    """Open the persistent profile in a visible window so an operator can sign in once.

    @param settings: Session directory, browser channel and login timeout.
    @param logger: Structured logger.
    @param poll_seconds: Interval between session checks.
    @returns: True when a signed-in session was observed before the window closed or the timeout.
    @raises ValueError: When run headless (a person cannot use the window).
    """

    if settings.headless:
        raise ValueError("Login needs a visible browser: set FACEBOOK_HEADLESS=false and a DISPLAY")
    runtime = PersistentBrowserRuntime(settings, logger)
    budget = Deadline.after(settings.login_timeout_seconds)
    try:
        runtime.start()
        signed_in = runtime.run(budget, lambda page: wait_for_session(page, budget, logger, navigation_seconds=settings.browser_timeout_seconds,
                                                                      poll_seconds=poll_seconds))
    except BrowserError:
        signed_in = False
    finally:
        runtime.close()
    log_event(logger, logging.INFO if signed_in else logging.WARNING, "login_finished", source=Source.FACEBOOK,
              error_code=None if signed_in else "SESSION_NOT_ESTABLISHED")
    return signed_in


class BrowserRuntime(Protocol):
    """Describe a browser owner that serializes page operations on one thread."""

    def start(self) -> None:
        """Start the retained browser resources."""

    def run(self, budget: Deadline, operation: Callable[[Page], ResultT]) -> ResultT:
        """Execute an operation with the runtime-owned page."""

    def close(self) -> None:
        """Release the retained browser resources."""


class PersistentBrowserRuntime:
    """Own one persistent Chrome context on one dedicated thread until service shutdown."""

    def __init__(self, settings: ScraperSettings, logger: logging.Logger) -> None:
        """Initialize a single-thread executor without launching Chrome yet.

        @param settings: Browser and session settings.
        @param logger: Structured logger.
        """

        self._settings = settings
        self._logger = logger
        self._executor = ThreadPoolExecutor(max_workers=1, thread_name_prefix="facebook-browser")
        self._playwright = None
        self._context = None
        self._page: Page | None = None
        self._lock_file = None
        self._closed = False
        self._owner_thread_id: int | None = None

    def start(self) -> None:
        """Mark the runtime ready; Chrome launches lazily on each run() to avoid idle RAM bloat."""

        if self._closed:
            raise RuntimeError("Facebook browser runtime is closed")

    def run(self, budget: Deadline, operation: Callable[[Page], ResultT]) -> ResultT:
        """Execute one poll operation on the persistent context's owner thread.

        @param budget: Poll deadline used if Chrome must be relaunched.
        @param operation: Callable receiving the owned page.
        @returns: The operation's result.
        @raises BrowserError: When the runtime is stopped or Chrome disconnects.
        """

        if self._closed:
            raise BrowserError("Facebook browser runtime is stopped", code="BROWSER_RUNTIME_STOPPED")
        return self._executor.submit(copy_context().run, self._execute, budget, operation).result()

    def close(self) -> None:
        """Close Chrome and release the profile only when the service shuts down."""

        if self._closed:
            return
        self._closed = True
        self._executor.submit(self._close_resources).result()
        self._executor.shutdown(wait=True)

    def _ensure_started(self, budget: Deadline) -> None:
        """Create the driver, profile lock, context and page once on the owner thread."""

        self._owner_thread_id = threading.get_ident()
        if self._page is not None:
            try:
                if not self._page.is_closed():
                    # A crashed renderer still reports is_closed() == False; probe JS execution.
                    self._page.evaluate("1")
                    return
            except PlaywrightError as failure:
                log_failure(failure, source="facebook", stage="launch", page=self._page)
        self._close_resources()
        self._settings.session_dir.mkdir(mode=0o700, parents=True, exist_ok=True)
        lock_file = (self._settings.session_dir / ".scraper.lock").open("a")
        try:
            fcntl.flock(lock_file, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError as failure:
            log_failure(failure, source="facebook", stage="launch", error_code="SESSION_IN_USE")
            lock_file.close()
            raise BrowserError("Facebook session is already in use", code="SESSION_IN_USE") from None
        self._lock_file = lock_file
        try:
            playwright = patchright_api.sync_playwright().start()
            self._playwright = playwright
            context = playwright.chromium.launch_persistent_context(
                str(self._settings.session_dir), **launch_options(self._settings, budget.timeout(self._settings.browser_timeout_seconds)),
            )
            context.set_default_timeout(self._settings.browser_timeout_seconds * 1000)
            self._context = context
            self._page = context.pages[0] if context.pages else context.new_page()
        except PlaywrightError as failure:
            log_failure(failure, source="facebook", stage="launch", page=self._page,
                        timeout_seconds=self._settings.browser_timeout_seconds)
            self._close_resources()
            raise BrowserError("Facebook persistent browser could not start") from None

    def _execute(self, budget: Deadline, operation: Callable[[Page], ResultT]) -> ResultT:
        """Launch Chrome for one operation and release it afterwards to keep idle memory low."""

        self._ensure_started(budget)
        try:
            return operation(self._page)
        except PlaywrightError as failure:
            log_failure(failure, source="facebook", stage="collection", page=self._page)
            try:
                budget.remaining()
            except CrawlTimeoutError as error:
                raise error from None
            raise BrowserError("Facebook browser disconnected during collection") from None
        finally:
            self._close_resources()
            _trim_heap()

    def _close_resources(self) -> None:
        """Best-effort close owned resources while always releasing the filesystem lock."""

        if self._context is not None:
            try:
                self._context.close()
            except PlaywrightError as failure:
                log_failure(failure, source="facebook", stage="cleanup", page=self._page)
                log_event(self._logger, logging.WARNING, "browser_close_failed", source=Source.FACEBOOK, error_code="BROWSER_CLOSE_FAILED")
        if self._playwright is not None:
            try:
                self._playwright.stop()
            except PlaywrightError as failure:
                log_failure(failure, source="facebook", stage="cleanup", page=self._page)
                log_event(self._logger, logging.WARNING, "playwright_stop_failed", source=Source.FACEBOOK, error_code="BROWSER_CLOSE_FAILED")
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
