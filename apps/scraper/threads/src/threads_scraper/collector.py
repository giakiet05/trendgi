"""Collect deduplicated profile/search cards within independent limits and deadlines."""

from __future__ import annotations

import logging
import re
import unicodedata
from importlib.resources import files
from typing import Callable
from urllib.parse import quote, urlencode

from playwright.sync_api import Error as PlaywrightError
from playwright.sync_api import Page
from playwright.sync_api import TimeoutError as PlaywrightTimeoutError
from scraper_shared.control import finish_item
from scraper_shared.diagnostics import failure_scope, log_failure
from scraper_shared.logging import log_event
from scraper_shared.recency import (
    is_older,
    mentions_query,
    published_cutoff,
    query_terms,
)
from trend_contracts import RawPostEvent, Source

from threads_scraper.browser import check_page_access, navigate
from threads_scraper.config import ScraperSettings
from threads_scraper.errors import (
    BrowserOperationTimeoutError,
    CrawlTimeoutError,
    TargetUnavailableError,
)
from threads_scraper.parser import card_event, profile_metadata, utc_now
from threads_scraper.timeouts import Deadline

# Profiles pin a few old posts above the newest ones, so a single old card does not end a seed.
OLD_CARD_STREAK = 5
# Upper bound for the first cards after navigation; the scan loop keeps waiting when it runs out.
FIRST_CARDS_WAIT_SECONDS = 2.5
# Interval between two looks at the page while waiting for cards.
CARD_POLL_SECONDS = 0.25
# Extra time for cards that turned up right at the end of a wait to finish rendering.
CARD_SETTLE_SECONDS = 0.5
# Two values: which cards are rendered, and how much text the page holds. The last link is part of the first
# because long feeds recycle DOM nodes, which can keep the count unchanged while new posts appear. The text
# length catches counters that render after their card: an empty reply counter would be read as zero replies.
CARD_STATE_JS = """() => {
    const links = document.querySelectorAll('a[href*="/post/"]');
    return [links.length ? `${links.length}|${links[links.length - 1].href}` : '', document.body?.textContent.length ?? 0];
}"""
# Letters that mark a feed post as Vietnamese: the Unicode block holding every tone-marked Vietnamese letter
# (U+1EA0 to U+1EF9), plus the base letters outside it. Plain accents shared with French or Spanish (é, è, ê, à,
# ô, ñ) do not count. The letters â, ă, ã and õ also occur in French, Romanian and Portuguese; they stay because
# most feed posts whose only mark is â or ă are Vietnamese.
_VI_DISTINCTIVE_RE = re.compile("[\u1EA0-\u1EF9ăâãđĩõơũưĂÂÃĐĨÕƠŨƯ]")


def _is_vietnamese_text(text: str | None) -> bool:
    """Return True when the text contains at least one distinctive Vietnamese character.

    The text is composed first: some keyboards send a letter and its marks as separate code points.
    """

    return bool(text and _VI_DISTINCTIVE_RE.search(unicodedata.normalize("NFC", text)))


def _card_state(page: Page) -> list | None:
    """Return the rendered card list identity and text length, or None between two documents.

    A client-side redirect destroys the script context mid-wait. That is not a failure of the wait: the scan
    that follows checks page access and raises the real error if the page did not recover.
    """

    try:
        return page.evaluate(CARD_STATE_JS)
    except PlaywrightTimeoutError:
        raise
    except PlaywrightError as error:
        logging.getLogger("scraper.threads").debug("card state unavailable", extra={"exception_type": type(error).__name__})
        return None


def _wait_for_cards(page: Page, budget: Deadline, maximum: float, previous: list | None = None) -> float:
    """Wait until other cards than in `previous` are rendered and settled, or `maximum` seconds passed.

    Settled means two equal looks in a row, so a card whose text or counters are still rendering is not read.
    Cards that turn up in the last moment get up to `CARD_SETTLE_SECONDS` more.

    @param page: Page showing a profile, search or feed.
    @param budget: Target deadline bounding every wait.
    @param maximum: Longest wait in seconds for other cards to turn up.
    @param previous: Card state before the scroll, or None after a navigation.
    @returns: Seconds waited, which the caller counts as idle time when no new post turns up.
    @raises CrawlTimeoutError: When the target or poll deadline expires while waiting.
    """

    known_cards = previous[0] if previous is not None else ""
    waited = 0.0
    last = None
    rendering = False
    while waited < maximum or (rendering and waited < maximum + CARD_SETTLE_SECONDS):
        step = min(CARD_POLL_SECONDS, maximum - waited) if waited < maximum else CARD_POLL_SECONDS
        budget.wait(page, step)
        waited += step
        current = _card_state(page)
        rendering = current is not None and current[0] != known_cards
        if rendering and current == last:
            break
        last = current
    return waited


def complete_card_media(page: Page, card: dict, budget: Deadline, *, poll_id: str | None = None) -> dict:
    """Inspect an incomplete carousel in a separate tab without replacing profile metrics.

    `poll_id` only tags the warning logged when the gallery cannot be completed.
    """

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
        log_failure(error, source="threads", stage="media", poll_id=poll_id, target_id=card.get("shortcode"), page=detail)
        log_event(logging.getLogger("scraper.threads"), logging.WARNING, "media_gallery_incomplete",
                  source=Source.THREADS, poll_id=poll_id, target_id=card.get("shortcode"), error_code=getattr(error, "code", "MEDIA_GALLERY_UNAVAILABLE"))
    finally:
        with failure_scope("threads", "cleanup", poll_id=poll_id, target_id=card.get("shortcode"), page=detail):
            detail.close()
    return result


def collect_profile(
    page: Page, username: str, settings: ScraperSettings, *, poll_deadline: Deadline | None = None,
    on_event: Callable[[RawPostEvent, float], None] | None = None, on_batch: Callable[[], None] | None = None,
    poll_id: str | None = None,
) -> list[RawPostEvent]:
    """Return at most seed_limit cards, or raise a deadline/access failure with partial data.

    `poll_id` tags collection logs (stop reason, progress) so they can be filtered per poll.
    """

    budget = (poll_deadline or Deadline.after(settings.poll_timeout_seconds)).target(settings.seed_timeout_seconds)
    try:
        with failure_scope("threads", "collection", poll_id=poll_id, target_id=username, page=page, timeout_seconds=settings.seed_timeout_seconds):
            page.set_default_timeout(budget.timeout(settings.browser_timeout_seconds) * 1000)
            navigate(page, f"https://www.threads.com/@{quote(username, safe='._')}?hl=en", budget.timeout(settings.browser_timeout_seconds))
            _wait_for_cards(page, budget, FIRST_CARDS_WAIT_SECONDS)
            check_page_access(page)
            profile = profile_metadata(page.title(), page.locator("body").inner_text(timeout=budget.timeout(settings.browser_timeout_seconds) * 1000))
            return _collect_cards(page, settings, budget, settings.seed_limit, username=username, profile=profile, on_event=on_event, on_batch=on_batch, poll_id=poll_id)
    except PlaywrightTimeoutError:
        try:
            budget.remaining()
        except CrawlTimeoutError as error:
            raise error from None
        raise BrowserOperationTimeoutError() from None


def collect_keyword(
    page: Page, query: str, settings: ScraperSettings, *, poll_deadline: Deadline | None = None,
    on_event: Callable[[RawPostEvent, float], None] | None = None, on_batch: Callable[[], None] | None = None,
    poll_id: str | None = None,
) -> list[RawPostEvent]:
    """Return keyword_limit search cards within the earlier query/poll deadline.

    `poll_id` tags collection logs (stop reason, progress) so they can be filtered per poll.
    """

    budget = (poll_deadline or Deadline.after(settings.poll_timeout_seconds)).target(settings.keyword_timeout_seconds)
    parameters = {"q": query, "hl": "en"}
    if settings.search_sort == "recent":
        parameters["filter"] = "recent"
    try:
        with failure_scope("threads", "collection", poll_id=poll_id, target_id=f"keyword:{query}", page=page, timeout_seconds=settings.keyword_timeout_seconds):
            page.set_default_timeout(budget.timeout(settings.browser_timeout_seconds) * 1000)
            navigate(page, f"https://www.threads.com/search?{urlencode(parameters)}", budget.timeout(settings.browser_timeout_seconds))
            _wait_for_cards(page, budget, FIRST_CARDS_WAIT_SECONDS)
            check_page_access(page)
            return _collect_cards(page, settings, budget, settings.keyword_limit, query=query, on_event=on_event, on_batch=on_batch, poll_id=poll_id)
    except PlaywrightTimeoutError:
        try:
            budget.remaining()
        except CrawlTimeoutError as error:
            raise error from None
        raise BrowserOperationTimeoutError() from None


def collect_feed(
    page: Page, settings: ScraperSettings, *, feed: str = "for_you", poll_deadline: Deadline | None = None,
    on_event: Callable[[RawPostEvent, float], None] | None = None, on_batch: Callable[[], None] | None = None,
    poll_id: str | None = None,
) -> list[RawPostEvent]:
    """Collect posts from the Threads Home (For You) or Following feed within the feed/poll deadline.

    Unlike profile timelines, algorithmic feeds mix newer and older posts, so cards older than
    `feed_max_age_hours` are skipped without terminating on `OLD_CARD_STREAK`.

    Args:
        page: Authenticated Playwright page.
        settings: Scraper settings providing feed limits and timeouts.
        feed: Feed name (`for_you` or `following`).
        poll_deadline: Optional overarching poll deadline.
        on_event: Optional streaming callback invoked per collected event.
        on_batch: Optional batch flush callback invoked after each scroll scan.
        poll_id: Optional poll ID for structured logging.

    Returns:
        Deduplicated RawPostEvent list collected from the feed.
    """

    budget = (poll_deadline or Deadline.after(settings.poll_timeout_seconds)).target(settings.feed_timeout_seconds)
    url = "https://www.threads.com/following?hl=en" if feed == "following" else "https://www.threads.com/?hl=en"
    try:
        with failure_scope("threads", "collection", poll_id=poll_id, target_id=f"feed:{feed}", page=page, timeout_seconds=settings.feed_timeout_seconds):
            page.set_default_timeout(budget.timeout(settings.browser_timeout_seconds) * 1000)
            navigate(page, url, budget.timeout(settings.browser_timeout_seconds))
            _wait_for_cards(page, budget, FIRST_CARDS_WAIT_SECONDS)
            check_page_access(page)
            return _collect_cards(page, settings, budget, settings.feed_limit, feed=feed, on_event=on_event, on_batch=on_batch, poll_id=poll_id)
    except PlaywrightTimeoutError:
        try:
            budget.remaining()
        except CrawlTimeoutError as error:
            raise error from None
        raise BrowserOperationTimeoutError() from None


def _collect_cards(
    page: Page, settings: ScraperSettings, budget: Deadline, limit: int, *, username: str | None = None,
    profile: dict | None = None, query: str | None = None, feed: str | None = None,
    on_event: Callable[[RawPostEvent, float], None] | None = None, on_batch: Callable[[], None] | None = None,
    poll_id: str | None = None,
) -> list[RawPostEvent]:
    """Return capped cards on inactivity/limit, or attach partial cards to a timeout.

    Seed targets skip cards published before the `max_age_hours` cutoff and stop after
    `OLD_CARD_STREAK` consecutive old cards. Keyword targets apply `keyword_max_age_hours`
    (when > 0) and stop after `relevance_window` consecutive non-matching cards. Feed targets
    skip cards older than `feed_max_age_hours` without stopping on consecutive old cards because
    algorithmic feeds are not strictly reverse-chronological.

    Without a new post, seed and keyword targets stop after `target_idle_seconds` of waiting and the feed
    after `no_progress_checks` full scroll waits.
    """

    script = files("threads_scraper").joinpath("scripts/profile_cards.js").read_text(encoding="utf-8")
    events: dict[str, RawPostEvent] = {}
    skipped_old: set[str] = set()
    skipped_non_vi: set[str] = set()
    idle_seconds = waited = 0.0
    # Profiles and searches end; the algorithmic feed pauses for long stretches and then continues.
    feed_idle_seconds = settings.no_progress_checks * settings.scroll_wait_seconds
    idle_limit = feed_idle_seconds if feed is not None else min(settings.target_idle_seconds, feed_idle_seconds)
    scans = 0
    old_streak = 0
    irrelevant_streak = 0
    stop_reason: str | None = None
    if feed is not None:
        cutoff = published_cutoff(settings.feed_max_age_hours) if settings.feed_max_age_hours > 0 else None
    elif username is not None:
        cutoff = published_cutoff(settings.max_age_hours)
    else:
        cutoff = published_cutoff(settings.keyword_max_age_hours) if settings.keyword_max_age_hours > 0 else None
    terms = query_terms(query) if query is not None and settings.relevance_window > 0 else ()
    logger = logging.getLogger("scraper.threads")
    target_id = f"feed:{feed}" if feed is not None else (username if username is not None else f"keyword:{query}")
    try:
        while True:
            page.set_default_timeout(budget.timeout(settings.browser_timeout_seconds) * 1000)
            check_page_access(page)
            previous_count = len(events) + len(skipped_old) + len(skipped_non_vi)
            cards = page.locator('a[href*="/post/"]').evaluate_all(script, {"expectedUsername": username})
            budget.remaining()
            observed_at = utc_now()
            for card in cards:
                budget.remaining()
                shortcode = card.get("shortcode")
                if shortcode in skipped_old or shortcode in skipped_non_vi:
                    continue
                author = username if username is not None else str(card.get("username") or "")
                with failure_scope("threads", "parse", poll_id=poll_id, target_id=target_id):
                    event = card_event(card, author, profile or {}, observed_at=observed_at, query=query, feed=feed)
                if event is None or event["external_id"] in events:
                    continue
                if is_older(event.get("published_at"), cutoff):
                    skipped_old.add(event["external_id"])
                    if feed is None:
                        old_streak += 1
                        if old_streak >= OLD_CARD_STREAK:
                            stop_reason = "OLDER_THAN_SINCE"
                            break
                    continue
                old_streak = 0
                if feed is not None and not _is_vietnamese_text((event.get("content") or {}).get("text")):
                    skipped_non_vi.add(event["external_id"])
                    continue
                if card.get("mediaCompleteness") == "PARTIAL" and (feed is None or settings.download_images):
                    # Checked after the age cutoff so skipped posts never open a gallery tab.
                    # Feed collection skips extra gallery tabs unless image download is enabled.
                    with finish_item():
                        card = complete_card_media(page, card, budget, poll_id=poll_id)
                    event = card_event(card, author, profile or {}, observed_at=observed_at, query=query, feed=feed) or event
                events[event["external_id"]] = event
                if on_event is not None:
                    on_event(event, budget.expires_at)
                if terms:
                    content = event.get("content") or {}
                    text = " ".join(part for part in (content.get("title"), content.get("text")) if isinstance(part, str))
                    irrelevant_streak = 0 if mentions_query(text, terms) else irrelevant_streak + 1
                    if irrelevant_streak >= settings.relevance_window:
                        stop_reason = "RELEVANCE_EXHAUSTED"
                        break
                if len(events) >= limit:
                    break
            if on_batch is not None:
                on_batch()
            scans += 1
            idle_seconds = idle_seconds + waited if len(events) + len(skipped_old) + len(skipped_non_vi) == previous_count else 0.0
            if stop_reason is None and len(events) >= limit:
                stop_reason = "ITEM_LIMIT_REACHED"
            if stop_reason is None and idle_seconds >= idle_limit:
                stop_reason = "NO_NEW_POSTS_OBSERVED"
            if stop_reason is not None:
                log_event(
                    logger, logging.INFO, "collection_stopped", source=Source.THREADS, poll_id=poll_id,
                    target_id=target_id, item_count=len(events), error_code=stop_reason,
                )
                break
            if scans % 25 == 0:
                log_event(
                    logger, logging.INFO, "collection_progress", source=Source.THREADS, poll_id=poll_id,
                    target_id=target_id, item_count=len(events),
                )
            # Experiment evidence showed new cards after several unchanged scrolls.
            before_scroll = _card_state(page)
            page.evaluate("window.scrollTo(0, document.body.scrollHeight)")
            waited = _wait_for_cards(page, budget, settings.scroll_wait_seconds, before_scroll)
    except PlaywrightTimeoutError as failure:
        try:
            budget.remaining()
        except CrawlTimeoutError as error:
            error.events = list(events.values())
            raise error from None
        log_failure(failure, source="threads", stage="collection", poll_id=poll_id, target_id=target_id, page=page)
        error = BrowserOperationTimeoutError()
        error.events = list(events.values())
        raise error from None
    except CrawlTimeoutError as error:
        error.events = list(events.values())
        raise
    finally:
        if feed is not None:
            # Logged on every exit, zero included, so filter losses stay measurable on timed-out runs too.
            for reason, skipped in (("NOT_VIETNAMESE", skipped_non_vi), ("OLDER_THAN_SINCE", skipped_old)):
                log_event(
                    logger, logging.INFO, "posts_skipped", source=Source.THREADS, poll_id=poll_id,
                    target_id=target_id, item_count=len(skipped), error_code=reason,
                )
    if not events and not skipped_old and not skipped_non_vi:
        raise TargetUnavailableError("Threads page exposed no parseable post cards")
    return list(events.values())
