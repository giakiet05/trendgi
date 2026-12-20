"""Manage persistent Playwright sessions and one bounded auto-login attempt."""

from __future__ import annotations

import re
import time
from contextlib import contextmanager
from typing import Iterator
from urllib.parse import urlsplit

from playwright.sync_api import Error as PlaywrightError
from playwright.sync_api import Page, sync_playwright
from playwright.sync_api import TimeoutError as PlaywrightTimeoutError
from scraper_shared.diagnostics import failure_scope, log_failure

from threads_scraper.config import ScraperSettings
from threads_scraper.errors import (
    AuthRequiredError,
    BrowserError,
    ChallengeRequiredError,
    CrawlTimeoutError,
    RateLimitedError,
    TargetUnavailableError,
)
from threads_scraper.timeouts import Deadline

CHALLENGE_PATH_PARTS = ("/challenge", "/checkpoint", "/two_factor", "/auth_platform/codeentry")


def check_page_access(page: Page) -> None:
    """Reject security checkpoints or login redirects using safe static errors."""

    with failure_scope("threads", "auth", page=page):
        path = urlsplit(page.url).path.lower()
        challenge = page.locator('iframe[src*="captcha"], iframe[src*="challenge"]').count() > 0
        if challenge or any(part in path for part in CHALLENGE_PATH_PARTS):
            raise ChallengeRequiredError("Threads requires account-owner verification")
        if "/login" in path or page.locator('input[type="password"]').count():
            raise AuthRequiredError("Threads session requires authentication")


def navigate(page: Page, url: str, timeout: float, *, retry_delay_seconds: float = 2.0) -> None:
    """Navigate to an allowed Threads page and isolate transient network errors per target.

    @param page: Playwright page instance.
    @param url: Destination URL on an allowlisted Threads host.
    @param timeout: Navigation timeout in seconds.
    @param retry_delay_seconds: Delay before retrying once on a transient ``net::ERR_*`` failure.
    @raises ValueError: When the URL host is not allowlisted.
    @raises RateLimitedError: On HTTP 429.
    @raises TargetUnavailableError: On HTTP >= 400, empty response, or persistent ``net::ERR_*``.
    """

    if urlsplit(url).hostname not in {"www.threads.com", "threads.com", "www.threads.net", "threads.net"}:
        raise ValueError("Only Threads navigation URLs are allowed")
    response = None
    for attempt in range(2):
        try:
            with failure_scope("threads", "navigation", page=page, timeout_seconds=timeout):
                response = page.goto(url, wait_until="domcontentloaded", timeout=timeout * 1000)
            break
        except PlaywrightTimeoutError:
            raise
        except PlaywrightError as failure:
            match = re.search(r"net::(ERR_[A-Z_]+)", str(failure))
            if match is None or page.is_closed():
                raise
            if attempt == 0:
                if retry_delay_seconds > 0:
                    time.sleep(min(retry_delay_seconds, max(0.0, timeout / 2)))
                continue
            error = TargetUnavailableError("Threads navigation failed due to a network error")
            error.code = f"NAVIGATION_{match[1]}"
            raise error from None
    if response is None:
        raise TargetUnavailableError("Threads navigation returned no response")
    if response.status == 429:
        error = RateLimitedError("Threads rate limited this poll")
        log_failure(error, source="threads", stage="navigation", page=page, timeout_seconds=timeout, http_status=429)
        raise error
    if response.status >= 400:
        error = TargetUnavailableError("Threads page returned an unsuccessful HTTP status")
        log_failure(error, source="threads", stage="navigation", page=page, timeout_seconds=timeout, http_status=response.status)
        raise error


def session_is_authenticated(page: Page, username: str) -> bool:
    """Require a visible account-profile link and the absence of a login redirect."""

    check_page_access(page)
    if not username:
        return False
    return page.locator(
        f'a[href="/@{username}"], a[href="/@{username}/"], '
        f'a[href="https://www.threads.com/@{username}"]',
    ).count() > 0


def check_login_origin(page: Page) -> None:
    """Reject non-HTTPS or unexpected login origins with a credential-free auth error."""

    origin = urlsplit(page.url)
    try:
        trusted = (
            origin.scheme == "https" and origin.port in (None, 443)
            and origin.username is None and origin.password is None
            and origin.hostname in {
                "threads.com", "www.threads.com", "threads.net", "www.threads.net",
                "instagram.com", "www.instagram.com",
            }
        )
    except ValueError:
        trusted = False
    if not trusted:
        raise AuthRequiredError("Threads login redirected to an unexpected origin")


def ensure_authenticated(page: Page, settings: ScraperSettings, deadline: Deadline | None = None) -> None:
    """Reuse a verified live session or attempt one login, raising a safe auth error."""

    budget = deadline or Deadline.after(settings.poll_timeout_seconds)
    page.set_default_timeout(budget.timeout(settings.browser_timeout_seconds) * 1000)
    navigate(page, "https://www.threads.com/?hl=en", budget.timeout(settings.browser_timeout_seconds))
    budget.wait(page, 2.5)
    try:
        authenticated = session_is_authenticated(page, settings.username)
    except AuthRequiredError:
        # A saved profile can exist after the server has invalidated its session.
        authenticated = False
    if authenticated:
        return
    if not settings.username or not settings.password:
        raise AuthRequiredError("Set Threads credentials or recover the persistent session")
    navigate(page, "https://www.threads.com/login", budget.timeout(settings.browser_timeout_seconds))
    budget.wait(page, 1.5)
    path = urlsplit(page.url).path.lower()
    if any(part in path for part in CHALLENGE_PATH_PARTS):
        raise ChallengeRequiredError("Threads requires account-owner verification")
    password = page.locator('input[type="password"]')
    if not password.count():
        switch = page.get_by_text(re.compile(r"^Log in with username$", re.IGNORECASE))
        if switch.count():
            switch.first.click(timeout=budget.timeout(settings.browser_timeout_seconds) * 1000)
    # Never send credentials to a redirect outside the platform's login origins.
    check_login_origin(page)
    username = page.locator('input[autocomplete="username"], input[name="username"], input[type="text"]')
    if not username.count() or not password.count():
        raise AuthRequiredError("Threads login form is unavailable; manual login is required")
    username.first.fill(settings.username, timeout=budget.timeout(settings.browser_timeout_seconds) * 1000)
    check_login_origin(page)
    password.first.fill(settings.password, timeout=budget.timeout(settings.browser_timeout_seconds) * 1000)
    check_login_origin(page)
    page.get_by_role("button", name=re.compile(r"^Log in$", re.IGNORECASE)).first.click(timeout=budget.timeout(settings.browser_timeout_seconds) * 1000)
    login_deadline = time.monotonic() + settings.login_timeout_seconds
    while time.monotonic() < login_deadline:
        budget.wait(page, min(0.5, max(0.001, login_deadline - time.monotonic())))
        try:
            if session_is_authenticated(page, settings.username):
                return
        except AuthRequiredError:
            continue
    raise AuthRequiredError("Threads login was not confirmed; manual recovery may be required")


@contextmanager
def open_browser(settings: ScraperSettings, deadline: Deadline | None = None) -> Iterator[Page]:
    """Create, use, and close Playwright in one poll thread without logging credentials."""

    settings.session_dir.mkdir(mode=0o700, parents=True, exist_ok=True)
    budget = deadline or Deadline.after(settings.poll_timeout_seconds)
    page = None
    stage = "launch"
    started_at = time.monotonic()
    try:
        with sync_playwright() as playwright:
            context = playwright.chromium.launch_persistent_context(
                str(settings.session_dir), headless=settings.headless, locale="en-US",
                viewport={"width": 1280, "height": 900},
                timeout=budget.timeout(settings.browser_timeout_seconds) * 1000,
            )
            try:
                context.set_default_timeout(settings.browser_timeout_seconds * 1000)
                page = context.pages[0] if context.pages else context.new_page()
                stage = "auth"
                started_at = time.monotonic()
                ensure_authenticated(page, settings, budget)
                (settings.session_dir / ".authenticated").write_text("confirmed\n", encoding="utf-8")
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
        log_failure(failure, source="threads", stage=stage, page=page, started_at=started_at,
                    timeout_seconds=settings.login_timeout_seconds if stage == "auth" else settings.browser_timeout_seconds)
        try:
            budget.remaining()
        except CrawlTimeoutError as error:
            raise error from None
        # Playwright's diagnostic text can include fill arguments; do not propagate it.
        raise BrowserError("Threads browser operation failed; manual inspection may be required") from None
    except BrowserError as failure:
        log_failure(failure, source="threads", stage=stage, page=page, started_at=started_at)
        raise


def open_login_browser(settings: ScraperSettings, timeout_seconds: float = 300.0) -> bool:
    """Open Threads login in the persistent profile and wait for operator verification.

    @param settings: Threads runtime configuration including session_dir and username.
    @param timeout_seconds: Maximum seconds to wait for an authenticated session.
    @returns: True once the operator completes login and checkpoint; False on timeout.
    @raises BrowserError: When Playwright fails to launch or navigate.
    """

    settings.session_dir.mkdir(mode=0o700, parents=True, exist_ok=True)
    deadline = time.monotonic() + timeout_seconds
    try:
        with sync_playwright() as playwright:
            context = playwright.chromium.launch_persistent_context(
                str(settings.session_dir),
                headless=settings.headless,
                locale="en-US",
                viewport={"width": 1280, "height": 900},
                timeout=settings.browser_timeout_seconds * 1000,
            )
            try:
                context.set_default_timeout(settings.browser_timeout_seconds * 1000)
                page = context.pages[0] if context.pages else context.new_page()
                navigate(page, "https://www.threads.com/login", settings.browser_timeout_seconds)
                while time.monotonic() < deadline:
                    try:
                        if session_is_authenticated(page, settings.username):
                            (settings.session_dir / ".authenticated").write_text("confirmed\n", encoding="utf-8")
                            return True
                    except (AuthRequiredError, ChallengeRequiredError):
                        pass
                    page.wait_for_timeout(1000)
                return False
            finally:
                context.close()
    except PlaywrightError:
        raise BrowserError("Threads interactive login session failed") from None
