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
from tiktok_scraper.pacing import (
    DelaySampler,
    random_between,
    sample_between,
    wait_with_jitter,
)
from tiktok_scraper.parser import video_reference
from tiktok_scraper.timeouts import Deadline


def page_has_empty_results(page: Page, query: str, timeout: float) -> bool:
    """Match a visible query-specific empty-search panel, excluding captions and hidden text."""

    return page.locator("body").evaluate("""(body, query) => {
        const normalize = value => value.replace(/[“”]/g, '"').replace(/\\s+/g, ' ').trim().toLocaleLowerCase();
        const expected = normalize(`Không tìm thấy kết quả dành cho "${query}"`);
        const helper = normalize('Kiểm tra chính tả hoặc thử một tìm kiếm khác.');
        if (!location.pathname.startsWith('/search') ||
            normalize(new URL(location.href).searchParams.get('q') || '') !== normalize(query)) return false;
        return [...body.querySelectorAll('h1,h2,h3,p,div,[role="status"],[role="heading"]')].some(node => {
            if (!node.checkVisibility() || node.closest('article,[data-e2e*="video-desc"],[data-e2e*="search-card"]')) return false;
            if (normalize(node.innerText || '') !== expected) return false;
            let parent = node.parentElement;
            for (let depth = 0; parent && parent !== body && depth < 3; depth++, parent = parent.parentElement) {
                if (parent.checkVisibility() && normalize(parent.innerText || '').includes(helper)) return true;
            }
            return false;
        });
    }""", query, timeout=timeout * 1000) is True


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
    on_references: Callable[[list[tuple[str, str]]], bool | None] | None = None,
    response_check: Callable[[], None] | None = None,
) -> list[tuple[str, str]]:
    """Return capped profile/search links or raise an explicit blocked/unobserved outcome.

    `on_references` receives the links observed so far after each scroll; returning True stops discovery
    (the caller has seen enough, e.g. a run of videos older than the age cutoff).
    """

    if (username is None) == (query is None):
        raise ValueError("Exactly one TikTok profile or keyword is required")
    search_path = "/search" if settings.keyword_search_surface == "top" else "/search/video"
    url = f"https://www.tiktok.com/@{username}" if username is not None else f"https://www.tiktok.com{search_path}?q={quote(query, safe='')}"
    target = username or f"keyword:{query}"
    logger = logging.getLogger("scraper.tiktok")
    navigate(page, url, settings, budget)
    wait_with_jitter(
        page, budget, settings.initial_wait_min_seconds,
        settings.initial_wait_max_seconds, sampler,
    )
    observed = {}
    idle = 0
    stalled = False
    for scroll in range(settings.max_scrolls + 1):
        page.set_default_timeout(budget.timeout(settings.browser_timeout_seconds) * 1000)
        check_page_access(page, settings, budget)
        stalled = False
        if response_check is not None:
            try:
                response_check()
            except TargetUnavailableError as error:
                # TikTok holds a load-more request open without answering once it stops serving more
                # results; the links already on the page are still read, then discovery stops.
                if error.code != "RESULTS_LOADING_TIMEOUT":
                    raise
                stalled = True
        previous = len(observed)
        for reference in read_video_links(page, username, budget.timeout(settings.browser_timeout_seconds)):
            observed.setdefault(reference[1], reference)
            if len(observed) >= limit:
                break
        enough = bool(on_references(list(observed.values()))) if on_references is not None else False
        if query is not None and page_has_empty_results(page, query, budget.timeout(settings.browser_timeout_seconds)):
            budget.wait(page, settings.empty_confirm_seconds)
            check_page_access(page, settings, budget)
            if response_check is not None:
                response_check()
            if page_has_empty_results(page, query, budget.timeout(settings.browser_timeout_seconds)):
                latest = read_video_links(page, timeout=budget.timeout(settings.browser_timeout_seconds))
                if not latest:
                    raise TargetUnavailableError(
                        "TikTok displayed a stable empty-search message",
                        code="RESULTS_BECAME_UNAVAILABLE" if observed else "EMPTY_RESULTS_OBSERVED",
                    )
        idle = idle + 1 if len(observed) == previous else 0
        budget.remaining()
        reason = "ITEM_LIMIT_REACHED" if len(observed) >= limit else "OLDER_THAN_CUTOFF" if enough else "LOAD_MORE_STALLED" if stalled else "MAX_SCROLLS" if scroll == settings.max_scrolls else "NO_NEW_LINKS_OBSERVED" if idle >= settings.no_progress_checks else None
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
            page, budget, max(settings.pacing_scroll_wait_min_seconds, settings.scroll_wait_min_seconds) if settings.pacing_enabled else settings.scroll_wait_min_seconds,
            max(settings.pacing_scroll_wait_max_seconds, settings.scroll_wait_max_seconds) if settings.pacing_enabled else settings.scroll_wait_max_seconds, sampler,
        )
    if not observed:
        if stalled:
            raise TargetUnavailableError("TikTok item request did not finish", code="RESULTS_LOADING_TIMEOUT")
        raise TargetUnavailableError("TikTok discovery exposed no validated video links")
    return list(observed.values())
