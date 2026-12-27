"""Bound page recycling, read-only navigation and crawl pauses within one poll."""

import logging
import time
from typing import Callable, Protocol
from urllib.parse import urlsplit

from playwright.sync_api import Page
from scraper_shared.control import controlled_sleep
from scraper_shared.logging import log_event
from trend_contracts import Source

from tiktok_scraper.browser import check_page_access, navigate, trusted_url
from tiktok_scraper.config import ScraperSettings
from tiktok_scraper.engine import PlaywrightTimeoutError
from tiktok_scraper.errors import BrowserError, CrawlTimeoutError
from tiktok_scraper.pacing import (
    DelaySampler,
    random_between,
    sample_between,
    wait_with_jitter,
)
from tiktok_scraper.timeouts import Deadline


class PageRuntime(Protocol):
    """Expose page replacement on the Playwright owner thread without changing profiles."""

    def replace_page(self, page: Page, budget: Deadline, *, discard_challenge: bool = False) -> Page:
        """Replace an owned page or raise an actionable browser failure.

        Args:
            page: Owned page to close.
            budget: Poll deadline.
            discard_challenge: Close the page even when it shows a challenge, instead of refusing.
        """


def sample_integer(minimum: int, maximum: int, sampler: DelaySampler) -> int:
    """Choose an inclusive integer using the injected bounded random source."""

    return min(maximum, int(sample_between(minimum, maximum + 1, sampler)))


def browse_between_targets(page: Page, settings: ScraperSettings, budget: Deadline,
                           logger: logging.Logger, sampler: DelaySampler = random_between) -> None:
    """Visit only Home/Explore and scroll within a short budget; access errors propagate."""

    if not settings.browsing_enabled:
        return
    browsing_deadline = budget.target(settings.browsing_budget_seconds)
    actions = 0
    scrolls = 0
    try:
        navigate(page, "https://www.tiktok.com/", settings, browsing_deadline)
        wait_with_jitter(page, browsing_deadline, settings.initial_wait_min_seconds,
                         settings.initial_wait_max_seconds, sampler)
        check_page_access(page, settings, browsing_deadline)
        for _ in range(sample_integer(settings.browsing_action_min, settings.browsing_action_max, sampler)):
            path = ("/", "/explore")[sample_integer(0, 1, sampler)]
            paths = ("/", "/foryou") if path == "/" else ("/explore",)
            selector = ", ".join(f'a[href="{candidate}"]:visible, a[href="https://www.tiktok.com{candidate}"]:visible' for candidate in paths)
            link = page.locator(selector).first
            if link.count() == 0 or link.get_attribute("target", timeout=browsing_deadline.timeout(settings.browser_timeout_seconds) * 1000) == "_blank":
                log_event(logger, logging.INFO, "browsing_link_unavailable", source=Source.TIKTOK)
                continue
            try:
                link.click(timeout=browsing_deadline.timeout(settings.browser_timeout_seconds) * 1000)
            except PlaywrightTimeoutError:
                browsing_deadline.remaining()
                log_event(logger, logging.WARNING, "browsing_link_timeout", source=Source.TIKTOK)
                continue
            if not trusted_url(page.url) or (urlsplit(page.url).path.rstrip("/") or "/") not in {"/", "/foryou", "/explore"}:
                raise BrowserError("TikTok browsing left the allowed route", code="UNEXPECTED_BROWSING_ROUTE")
            actions += 1
            check_page_access(page, settings, browsing_deadline)
            for _ in range(sample_integer(settings.browsing_scroll_min, settings.browsing_scroll_max, sampler)):
                browsing_deadline.wait(page, sample_between(settings.browsing_wait_min_seconds,
                                                            settings.browsing_wait_max_seconds, sampler))
                check_page_access(page, settings, browsing_deadline)
                page.mouse.wheel(0, round(sample_between(settings.scroll_delta_min, settings.scroll_delta_max, sampler)))
                scrolls += 1
        logger.info("browsing_completed", extra={"source": Source.TIKTOK,
                    "browsing_action_count": actions, "browsing_scroll_count": scrolls})
    except CrawlTimeoutError:
        # Optional browsing may finish its own budget, but must never hide poll expiry.
        budget.remaining()
        log_event(logger, logging.INFO, "browsing_budget_exhausted", source=Source.TIKTOK)


class BrowsingController:
    """Apply bounded pacing to a retained page without owning target data or retries."""

    def __init__(self, page: Page, runtime: PageRuntime, settings: ScraperSettings, budget: Deadline,
                 logger: logging.Logger, sampler: DelaySampler, sleep: Callable[[float], None],
                 clock: Callable[[], float] = time.monotonic) -> None:
        """Bind the runtime and injectable timing dependencies for one synchronous poll."""

        self.page, self.runtime, self.settings, self.budget = page, runtime, settings, budget
        self.logger, self.sampler, self.sleep, self.clock = logger, sampler, sleep, clock
        self.batch_started = clock()
        self.batch_targets = 0
        self.attempts = 0

    def pause(self, seconds: float, reason: str) -> None:
        """Wait in chunks of at most one second; fail rather than shorten a required pause."""

        if seconds >= self.budget.remaining():
            raise CrawlTimeoutError("POLL_TIMEOUT")
        log_event(self.logger, logging.INFO, "crawl_paused", source=Source.TIKTOK, error_code=reason)
        remaining = seconds
        while remaining > 0:
            delay = min(1, remaining)
            controlled_sleep(self.budget.timeout(delay), self.sleep)
            remaining -= delay
            self.budget.remaining()

    def before_target(self) -> None:
        """Pause between attempts and periodically recycle only the owned collection page."""

        settings = self.settings
        self.budget.remaining()
        if self.attempts and settings.pacing_enabled and (
            self.batch_targets >= settings.batch_target_count or
            self.clock() - self.batch_started >= settings.batch_active_seconds
        ):
            self.pause(sample_between(settings.batch_pause_min_seconds, settings.batch_pause_max_seconds, self.sampler), "BATCH_REST")
            self.fresh_page()
        elif self.attempts:
            delay = sample_between(settings.target_delay_min_seconds, settings.target_delay_max_seconds, self.sampler)
            if settings.pacing_enabled:
                delay = max(delay, sample_between(settings.pause_min_seconds, settings.pause_max_seconds, self.sampler))
            self.pause(delay, "TARGET_REST")
        self.attempts += 1
        self.batch_targets += 1

    def fresh_page(self, *, recovery: bool = False) -> None:
        """Replace the runtime-owned page, preserving its context.

        Args:
            recovery: The poll rested because the last target failed. A challenge on the old page has expired
                during that rest and cannot be answered any more, so the page is dropped unchecked; the next
                navigation shows a fresh challenge when TikTok still wants one. Otherwise an active challenge
                on the old page is handled first.
        """

        if not recovery:
            check_page_access(self.page, self.settings, self.budget)
        if self.settings.recycle_tabs:
            self.page = self.runtime.replace_page(self.page, self.budget, discard_challenge=recovery)
        # Recovery tests the failed target directly rather than generating extra feed traffic.
        if not recovery and self.settings.pacing_enabled:
            browse_between_targets(self.page, self.settings, self.budget, self.logger, self.sampler)
        self.batch_targets = 0
        self.batch_started = self.clock()
