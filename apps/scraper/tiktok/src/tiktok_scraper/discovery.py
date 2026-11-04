"""Reuse the experiment's DOM link discovery and scroll the actual results panel."""

import logging
from typing import Callable
from urllib.parse import quote

from playwright.sync_api import Page
from scraper_shared.logging import log_event
from trend_contracts import Source

from tiktok_scraper.browser import check_page_access, navigate
from tiktok_scraper.config import ScraperSettings
from tiktok_scraper.errors import TargetUnavailableError
from tiktok_scraper.pacing import DelaySampler, random_between, sample_between, wait_with_jitter
from tiktok_scraper.parser import video_reference
from tiktok_scraper.timeouts import Deadline


def read_video_links(page: Page, username: str | None = None, timeout: float = 30) -> list[tuple[str, str]]:
    """Read exact video references, deduplicating IDs and excluding suggested seed authors."""

    links = page.locator("body").evaluate("body => Array.from(body.querySelectorAll('a[href*=\"/video/\"]'), node => node.href)", timeout=timeout * 1000)
    observed = {}
    for link in links:
        reference = video_reference(link)
        if reference is not None and (username is None or reference[0].casefold() == username.casefold()):
            observed.setdefault(reference[1], reference)
    return list(observed.values())


def discover_links(
    page: Page, settings: ScraperSettings, budget: Deadline, limit: int, *,
    username: str | None = None, query: str | None = None,
    sampler: DelaySampler = random_between,
    on_references: Callable[[list[tuple[str, str]]], None] | None = None,
) -> list[tuple[str, str]]:
    """Return capped profile/search links or raise an explicit blocked/unobserved outcome."""

    if (username is None) == (query is None):
        raise ValueError("Exactly one TikTok profile or keyword is required")
    url = f"https://www.tiktok.com/@{username}" if username is not None else f"https://www.tiktok.com/search/video?q={quote(query, safe='')}"
    target = username or f"keyword:{query}"
    logger = logging.getLogger("scraper.tiktok")
    navigate(page, url, settings, budget)
    wait_with_jitter(
        page, budget, settings.initial_wait_min_seconds,
        settings.initial_wait_max_seconds, sampler,
    )
    observed = {}
    idle = 0
    for scroll in range(settings.max_scrolls + 1):
        page.set_default_timeout(budget.timeout(settings.browser_timeout_seconds) * 1000)
        check_page_access(page, settings, budget)
        previous = len(observed)
        for reference in read_video_links(page, username, budget.timeout(settings.browser_timeout_seconds)):
            observed.setdefault(reference[1], reference)
            if len(observed) >= limit:
                break
        if on_references is not None:
            on_references(list(observed.values()))
        idle = idle + 1 if len(observed) == previous else 0
        budget.remaining()
        reason = "ITEM_LIMIT_REACHED" if len(observed) >= limit else "MAX_SCROLLS" if scroll == settings.max_scrolls else "NO_NEW_LINKS_OBSERVED" if idle >= settings.no_progress_checks else None
        if reason:
            log_event(logger, logging.INFO, "discovery_stopped", source=Source.TIKTOK, target_id=target, item_count=len(observed), error_code=reason)
            break
        if scroll and scroll % 10 == 0:
            log_event(logger, logging.INFO, "discovery_progress", source=Source.TIKTOK, target_id=target, item_count=len(observed))
        # Experiment scrolling missed results when the pointer was outside this panel.
        page.mouse.move(800, 650)
        scroll_delta = round(sample_between(
            settings.scroll_delta_min, settings.scroll_delta_max, sampler,
        ))
        page.mouse.wheel(0, scroll_delta)
        wait_with_jitter(
            page, budget, settings.scroll_wait_min_seconds,
            settings.scroll_wait_max_seconds, sampler,
        )
    if not observed:
        raise TargetUnavailableError("TikTok discovery exposed no validated video links")
    return list(observed.values())
