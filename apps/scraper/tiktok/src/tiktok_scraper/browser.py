"""Manage persistent browsers and bounded human recovery without solving CAPTCHA."""

from contextlib import contextmanager
import fcntl
import logging
import re
import time
from typing import Iterator
from urllib.parse import urlsplit

from playwright.sync_api import Error as PlaywrightError, Page, TimeoutError as PlaywrightTimeoutError, sync_playwright
from scraper_shared.logging import log_event
from trend_contracts import Source

from tiktok_scraper.config import ScraperSettings
from tiktok_scraper.errors import AccessDeniedError, AuthRequiredError, BrowserError, ChallengeRequiredError, CrawlTimeoutError, RateLimitedError, TargetUnavailableError
from tiktok_scraper.timeouts import Deadline

CHALLENGE_MARKERS = ("drag the slider", "slide to verify", "verify to continue", "complete the puzzle", "kéo thanh trượt", "trượt để xác minh", "verify that you are human")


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
        raise RateLimitedError("TikTok rate limited this poll")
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


def check_page_access(page: Page, settings: ScraperSettings, budget: Deadline) -> None:
    """Wait only for human verification when configured, otherwise raise an access failure."""

    if not trusted_url(page.url):
        raise BrowserError("TikTok page origin is not trusted", code="UNEXPECTED_ORIGIN")
    if page_has_challenge(page, budget.timeout(settings.browser_timeout_seconds)):
        log_event(logging.getLogger("scraper.tiktok"), logging.WARNING, "manual_verification_required", source=Source.TIKTOK, error_code="CHALLENGE_REQUIRED")
        if settings.headless or not settings.challenge_wait_seconds:
            raise ChallengeRequiredError("TikTok requires manual verification in a visible session")
        page.bring_to_front()
        until = time.monotonic() + settings.challenge_wait_seconds
        while page_has_challenge(page, budget.timeout(settings.browser_timeout_seconds)):
            if time.monotonic() >= until:
                raise ChallengeRequiredError("TikTok verification was not completed within its wait budget")
            budget.wait(page, min(0.5, max(0.001, until - time.monotonic())))
    if "/login" in urlsplit(page.url).path.lower() or visible_element(page, 'input[type="password"]:visible', budget.timeout(0.25)):
        raise AuthRequiredError("TikTok requires manual login in the persistent session")


@contextmanager
def open_browser(settings: ScraperSettings, budget: Deadline) -> Iterator[Page]:
    """Lock one profile across processes and close its browser after the bounded poll."""

    settings.session_dir.mkdir(mode=0o700, parents=True, exist_ok=True)
    with (settings.session_dir / ".scraper.lock").open("a") as lock:
        try:
            fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError:
            raise BrowserError("TikTok session is already in use", code="SESSION_IN_USE") from None
        try:
            with sync_playwright() as playwright:
                context = playwright.chromium.launch_persistent_context(
                    str(settings.session_dir), headless=settings.headless, locale="vi-VN",
                    viewport={"width": 1280, "height": 900}, timeout=budget.timeout(settings.browser_timeout_seconds) * 1000,
                    args=["--disable-gpu"] if settings.disable_gpu else [],
                )
                try:
                    context.set_default_timeout(settings.browser_timeout_seconds * 1000)
                    yield context.pages[0] if context.pages else context.new_page()
                finally:
                    context.close()
        except PlaywrightError:
            try:
                budget.remaining()
            except CrawlTimeoutError as error:
                raise error from None
            raise BrowserError("TikTok browser operation failed; inspect the persistent session manually") from None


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
