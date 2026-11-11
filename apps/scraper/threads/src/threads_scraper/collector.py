"""Collect deduplicated profile/search cards within independent limits and deadlines."""

from __future__ import annotations

from importlib.resources import files
import logging
from typing import Callable
from urllib.parse import quote, urlencode

from playwright.sync_api import Page, Error as PlaywrightError, TimeoutError as PlaywrightTimeoutError
from trend_contracts import RawPostEvent, Source

from scraper_shared.control import finish_item
from scraper_shared.logging import log_event

from threads_scraper.browser import check_page_access, navigate
from threads_scraper.config import ScraperSettings
from threads_scraper.errors import CrawlTimeoutError, TargetUnavailableError
from threads_scraper.parser import card_event, profile_metadata, utc_now
from threads_scraper.timeouts import Deadline


def complete_card_media(page: Page, card: dict, budget: Deadline) -> dict:
    """Inspect an incomplete carousel in a separate tab without replacing profile metrics."""

    result = {**card, "images": list(card.get("images", [])), "mediaCompleteness": "PARTIAL"}
    detail = page.context.new_page()
    script = files("threads_scraper").joinpath("scripts/profile_cards.js").read_text(encoding="utf-8")
    try:
        navigate(detail, card["href"] + "?hl=en", budget.timeout(30))
        budget.wait(detail, 1)
        idle = 0
        first_observation = True
        while idle < 3:
            budget.remaining()
            check_page_access(detail)
            cards = detail.locator('a[href*="/post/"]').evaluate_all(script, {"expectedUsername": card["username"]})
            observed = next((item for item in cards if item.get("shortcode") == card["shortcode"]), None)
            if observed is None:
                break
            if first_observation:
                result["images"] = []
                first_observation = False
            previous = len(result["images"])
            for url in observed["images"]:
                if url not in result["images"]:
                    result["images"].append(url)
            expected = observed.get("expectedImages") or card.get("expectedImages")
            if expected is not None and len(result["images"]) >= expected:
                result["mediaCompleteness"] = "COMPLETE"
                break
            next_button = detail.locator('button[aria-label="Next"], [role="button"][aria-label="Next"]')
            if next_button.count() != 1 or not next_button.is_enabled():
                if observed["mediaCompleteness"] == "COMPLETE":
                    result["mediaCompleteness"] = "COMPLETE"
                break
            idle = idle + 1 if len(result["images"]) == previous else 0
            next_button.click(timeout=budget.timeout(10) * 1000)
            budget.wait(detail, 0.5)
    except (PlaywrightError, TargetUnavailableError, CrawlTimeoutError) as error:
        log_event(logging.getLogger("scraper.threads"), logging.WARNING, "media_gallery_incomplete",
                  source=Source.THREADS, target_id=card.get("shortcode"), error_code=getattr(error, "code", "MEDIA_GALLERY_UNAVAILABLE"))
    finally:
        detail.close()
    return result


def collect_profile(
    page: Page, username: str, settings: ScraperSettings, *, poll_deadline: Deadline | None = None,
    on_event: Callable[[RawPostEvent, float], None] | None = None, on_batch: Callable[[], None] | None = None,
) -> list[RawPostEvent]:
    """Return at most seed_limit cards, or raise a deadline/access failure with partial data."""

    budget = (poll_deadline or Deadline.after(settings.poll_timeout_seconds)).target(settings.seed_timeout_seconds)
    try:
        page.set_default_timeout(budget.timeout(settings.browser_timeout_seconds) * 1000)
        navigate(page, f"https://www.threads.com/@{quote(username, safe='._')}?hl=en", budget.timeout(settings.browser_timeout_seconds))
        budget.wait(page, 2.5)
        check_page_access(page)
        profile = profile_metadata(page.title(), page.locator("body").inner_text(timeout=budget.timeout(settings.browser_timeout_seconds) * 1000))
        return _collect_cards(page, settings, budget, settings.seed_limit, username=username, profile=profile, on_event=on_event, on_batch=on_batch)
    except PlaywrightTimeoutError:
        try:
            budget.remaining()
        except CrawlTimeoutError as error:
            raise error from None
        raise


def collect_keyword(
    page: Page, query: str, settings: ScraperSettings, *, poll_deadline: Deadline | None = None,
    on_event: Callable[[RawPostEvent, float], None] | None = None, on_batch: Callable[[], None] | None = None,
) -> list[RawPostEvent]:
    """Return keyword_limit search cards within the earlier query/poll deadline."""

    budget = (poll_deadline or Deadline.after(settings.poll_timeout_seconds)).target(settings.keyword_timeout_seconds)
    parameters = {"q": query, "hl": "en"}
    if settings.search_sort == "recent":
        parameters["filter"] = "recent"
    try:
        page.set_default_timeout(budget.timeout(settings.browser_timeout_seconds) * 1000)
        navigate(page, f"https://www.threads.com/search?{urlencode(parameters)}", budget.timeout(settings.browser_timeout_seconds))
        budget.wait(page, 2.5)
        check_page_access(page)
        return _collect_cards(page, settings, budget, settings.keyword_limit, query=query, on_event=on_event, on_batch=on_batch)
    except PlaywrightTimeoutError:
        try:
            budget.remaining()
        except CrawlTimeoutError as error:
            raise error from None
        raise


def _collect_cards(
    page: Page, settings: ScraperSettings, budget: Deadline, limit: int, *, username: str | None = None,
    profile: dict | None = None, query: str | None = None,
    on_event: Callable[[RawPostEvent, float], None] | None = None, on_batch: Callable[[], None] | None = None,
) -> list[RawPostEvent]:
    """Return capped cards on inactivity/limit, or attach partial cards to a timeout."""

    script = files("threads_scraper").joinpath("scripts/profile_cards.js").read_text(encoding="utf-8")
    events: dict[str, RawPostEvent] = {}
    idle_checks = 0
    scans = 0
    logger = logging.getLogger("scraper.threads")
    target_id = username if username is not None else f"keyword:{query}"
    try:
        while True:
            page.set_default_timeout(budget.timeout(settings.browser_timeout_seconds) * 1000)
            check_page_access(page)
            previous_count = len(events)
            cards = page.locator('a[href*="/post/"]').evaluate_all(script, {"expectedUsername": username})
            budget.remaining()
            observed_at = utc_now()
            for card in cards:
                budget.remaining()
                author = username if username is not None else str(card.get("username") or "")
                if card.get("mediaCompleteness") == "PARTIAL" and card.get("shortcode") not in events:
                    with finish_item():
                        card = complete_card_media(page, card, budget)
                event = card_event(card, author, profile or {}, observed_at=observed_at, query=query)
                if event is not None and event["external_id"] not in events:
                    events[event["external_id"]] = event
                    if on_event is not None:
                        on_event(event, budget.expires_at)
                if len(events) >= limit:
                    break
            if on_batch is not None:
                on_batch()
            scans += 1
            idle_checks = idle_checks + 1 if len(events) == previous_count else 0
            if len(events) >= limit or idle_checks >= settings.no_progress_checks:
                log_event(
                    logger, logging.INFO, "collection_stopped", source=Source.THREADS,
                    target_id=target_id, item_count=len(events),
                    error_code="ITEM_LIMIT_REACHED" if len(events) >= limit else "NO_NEW_POSTS_OBSERVED",
                )
                break
            if scans % 25 == 0:
                log_event(
                    logger, logging.INFO, "collection_progress", source=Source.THREADS,
                    target_id=target_id, item_count=len(events),
                )
            # Experiment evidence showed new cards after several unchanged scrolls.
            page.evaluate("window.scrollTo(0, document.body.scrollHeight)")
            budget.wait(page, settings.scroll_wait_seconds)
    except PlaywrightTimeoutError:
        try:
            budget.remaining()
        except CrawlTimeoutError as error:
            error.events = list(events.values())
            raise error from None
        raise
    except CrawlTimeoutError as error:
        error.events = list(events.values())
        raise
    if not events:
        raise TargetUnavailableError("Threads page exposed no parseable post cards")
    return list(events.values())
