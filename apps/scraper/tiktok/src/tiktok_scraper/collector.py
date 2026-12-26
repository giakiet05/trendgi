"""Map browser-discovered videos from profile/search responses already loaded by TikTok."""

import logging
from typing import Callable

from playwright.sync_api import Page
from scraper_shared.logging import log_event
from scraper_shared.recency import is_older, published_cutoff
from scraper_shared.transcripts.enrichment import TranscriptEnricher
from scraper_shared.validation import validate_raw_post
from trend_contracts import RawPostEvent, Source

from tiktok_scraper.config import ScraperSettings
from tiktok_scraper.diagnostics import log_browser_failure
from tiktok_scraper.discovery import discover_links
from tiktok_scraper.engine import PlaywrightError, PlaywrightTimeoutError
from tiktok_scraper.errors import (
    BrowserError,
    RateLimitedError,
    TargetUnavailableError,
)
from tiktok_scraper.pacing import DelaySampler, random_between, sample_between
from tiktok_scraper.parser import utc_now, video_event
from tiktok_scraper.profiles import ProfileObservation, observe_profile
from tiktok_scraper.responses import (
    GENERAL_SEARCH_ITEMS_PATH,
    PROFILE_ITEMS_PATH,
    SEARCH_ITEMS_PATH,
    TikTokItemCapture,
)
from tiktok_scraper.timeouts import Deadline

# Consecutive newest videos older than the cutoff after which a profile's feed is past the window.
OLD_VIDEO_STREAK = 5
# Share of discovered links without response details from which a target fails as DETAILS_INCOMPLETE. The
# Top search surface also shows video links outside the result list (user cards, suggestions), which the
# search response never describes; only a majority missing points at a broken response or parser.
MISSING_DETAILS_SHARE = 0.5
# Seconds a load-more request may stay unanswered before discovery treats the result list as exhausted.
LOAD_MORE_STALL_SECONDS = 15.0
# Extra attempts of a keyword search answered with TikTok's soft-block error page, and the wait before each.
SOFT_BLOCK_RETRIES = 2
SOFT_BLOCK_WAIT_SECONDS = (5.0, 10.0)


def _collect(
    page: Page, settings: ScraperSettings, budget: Deadline, limit: int, *,
    username: str | None = None, query: str | None = None,
    sampler: DelaySampler = random_between,
    on_event: Callable[[RawPostEvent, float], None] | None = None, on_batch: Callable[[], None] | None = None,
    transcripts: TranscriptEnricher | None = None,
    poll_id: str | None = None, on_rate_limit: Callable[[RateLimitedError], None] | None = None,
) -> list[RawPostEvent]:
    """Collect capped response items, preserving earlier records on timeout or item failure.

    A 429 on a later list request keeps the items received before it. The target still completes when those
    items reach the age cutoff or the item limit, or when the page's own retry succeeded; `on_rate_limit`
    then receives the 429 so the caller can slow down. Otherwise RateLimitedError carries the kept items.

    Seed targets drop videos published before the `max_age_hours` cutoff (before transcript
    enrichment, so old videos cost no subtitle requests). Keyword results are kept regardless of age.
    """

    events = {}
    skipped_old: set[str] = set()
    cutoff = published_cutoff(settings.max_age_hours) if username is not None else None
    logger = logging.getLogger("scraper.tiktok")
    target = username or f"keyword:{query}"
    failures = 0
    endpoint_path = PROFILE_ITEMS_PATH if username is not None else (
        GENERAL_SEARCH_ITEMS_PATH if settings.keyword_search_surface == "top" else SEARCH_ITEMS_PATH)
    capture = TikTokItemCapture(endpoint_path)
    response_handler = capture.observe
    page.on("response", response_handler)
    page.on("request", capture.request_started)
    page.on("requestfinished", capture.request_finished)
    page.on("requestfailed", capture.request_finished)
    def with_captured(references: list[tuple[str, str]]) -> list[tuple[str, str]]:
        """After a 429, add captured items that the page has not rendered as links, up to the item limit."""

        if not capture.rate_limited:
            return references
        known = {video_id: (author, video_id) for author, video_id in references}
        for video_id, item in capture.items.items():
            author = item["author"].get("uniqueId")
            if isinstance(author, str) and (username is None or author.casefold() == username.casefold()):
                known.setdefault(video_id, (author.lower(), video_id))
        return list(known.values())[:limit]

    def window_covered(references: list[tuple[str, str]]) -> bool:
        """Tell whether the links end in `OLD_VIDEO_STREAK` videos older than the cutoff.

        Pinned old videos sit at the top of a profile, so only a trailing run means the feed went past it.
        """

        streak = 0
        for _, video_id in reversed(references):
            if video_id not in skipped_old:
                break
            streak += 1
        return cutoff is not None and streak >= OLD_VIDEO_STREAK

    def stream_references(references: list[tuple[str, str]]) -> bool:
        """Emit observed response items while browser discovery is still in progress.

        Returns:
            True once nothing more is needed: the links went past the age cutoff, or a 429 arrived after the
            item limit was reached. A 429 before that is raised, but only after the items were emitted.
        """

        if capture.failure is not None and not capture.rate_limited:
            raise capture.failure
        references = with_captured(references)
        for rank, (author, video_id) in enumerate(references, 1):
            budget.remaining()
            if video_id in events or video_id in skipped_old:
                continue
            item = capture.get(video_id)
            if item is None:
                continue
            try:
                event = video_event(item, author, rank, utc_now(), query=query,
                                    search_surface=settings.keyword_search_surface)
                validate_raw_post(event)
            except (ValueError, TypeError, KeyError):
                log_event(logger, logging.WARNING, "video_failed", source=Source.TIKTOK, target_id=target, error_code="INVALID_VIDEO_DATA")
                continue
            if is_older(event.get("published_at"), cutoff):
                skipped_old.add(video_id)
                continue
            if transcripts is not None:
                transcripts.enrich(event, item, budget.expires_at)
            events[video_id] = event
            if on_event is not None:
                on_event(event, budget.expires_at)
        if on_batch is not None:
            on_batch()
        enough = window_covered(references)
        if capture.rate_limited:
            enough = enough or len(references) >= limit
            if not enough:
                raise capture.failure
        return enough

    try:
        try:
            references = discover_links(
                page, settings, budget, limit, username=username, query=query, sampler=sampler,
                on_references=stream_references,
                response_check=lambda: capture.check(page, budget, min(settings.browser_timeout_seconds, LOAD_MORE_STALL_SECONDS)),
            )
        except TargetUnavailableError as error:
            # A page that replaced its grid with an error shows no links, but the captured items may be enough.
            captured = with_captured([])
            if capture.rate_limited and (window_covered(captured) or len(captured) >= limit):
                references = captured
            elif capture.failure is not None:
                raise capture.failure from error
            else:
                raise
        # Discovery stops as soon as the limit is reached, often while the response describing the last
        # rendered links is still loading; give it the stall window so those links get their details.
        try:
            capture.check(page, budget, min(settings.browser_timeout_seconds, LOAD_MORE_STALL_SECONDS))
        except TargetUnavailableError as error:
            if error.code != "RESULTS_LOADING_TIMEOUT":
                raise
        if capture.failure is not None and not capture.rate_limited:
            raise capture.failure
        references = with_captured(references)
        for rank, (author, video_id) in enumerate(references, 1):
            budget.remaining()
            if video_id in events or video_id in skipped_old:
                continue
            try:
                item = capture.get(video_id)
                if item is None:
                    raise TargetUnavailableError("TikTok did not expose data for a discovered video", code="VIDEO_DATA_UNAVAILABLE")
                event = video_event(item, author, rank, utc_now(), query=query,
                                    search_surface=settings.keyword_search_surface)
                validate_raw_post(event)
            except TargetUnavailableError as error:
                failures += 1
                log_event(logger, logging.WARNING, "video_failed", source=Source.TIKTOK, target_id=target, error_code=error.code)
            except (ValueError, TypeError, KeyError):
                failures += 1
                log_event(logger, logging.WARNING, "video_failed", source=Source.TIKTOK, target_id=target, error_code="INVALID_VIDEO_DATA")
            else:
                if is_older(event.get("published_at"), cutoff):
                    skipped_old.add(video_id)
                    continue
                if transcripts is not None:
                    transcripts.enrich(event, item, budget.expires_at)
                events.setdefault(event["external_id"], event)
                if on_event is not None:
                    on_event(event, budget.expires_at)
            if rank % 10 == 0:
                log_event(logger, logging.INFO, "collection_progress", source=Source.TIKTOK, target_id=target, item_count=len(events))
        if on_batch is not None:
            on_batch()
        budget.remaining()
        if capture.rate_limited and not window_covered(references) and len(references) < limit:
            raise capture.failure
        # The last links before the item limit are often rendered before their response is captured; a few
        # missing details are logged, and only a larger share (a broken response or parser) fails the target.
        if failures and events and failures < MISSING_DETAILS_SHARE * len(references):
            log_event(logger, logging.WARNING, "details_partial", source=Source.TIKTOK, target_id=target, item_count=failures,
                      error_code="DETAILS_INCOMPLETE")
        elif failures or (capture.last_response_invalid and not capture.rate_limited and events):
            raise TargetUnavailableError("Some discovered TikTok videos had no valid response item", code="DETAILS_INCOMPLETE")
        if not events and not skipped_old:
            raise TargetUnavailableError("TikTok exposed no parseable video data",
                                         code="INVALID_RESULTS_RESPONSE" if capture.invalid_response_count else "TARGET_UNAVAILABLE")
    except BrowserError as error:
        profile: ProfileObservation | None = None
        if username is not None and error.code == "TARGET_UNAVAILABLE" and not events and not skipped_old:
            profile = observe_profile(page, username, capture.items.values())
        log_browser_failure(page, settings, error, operation="collect_profile" if username else "collect_keyword",
                            target=target, poll_id=poll_id, response=capture.summary(),
                            profile=profile.diagnostic() if profile else None)
        if profile is not None and profile.unavailable:
            error = TargetUnavailableError("TikTok profile is gone, private or renamed", code="CONTENT_UNAVAILABLE")
        # TikTok's soft block: the page shows a server error and the search response is invalid, with no
        # challenge yet. Reopening the search usually brings the challenge (which the solver clears) or results.
        error.soft_blocked = bool(query is not None and not events and capture.invalid_response_count)
        if error.code == "EMPTY_RESULTS_OBSERVED" and capture.items:
            error = TargetUnavailableError("TikTok search state contradicted its item response", code="RESULTS_STATE_INCONSISTENT")
        error.events = list(events.values())
        raise error
    except PlaywrightError as failure:
        try:
            budget.remaining()
        except BrowserError as error:
            public_error = error
        else:
            public_error = (
                TargetUnavailableError("TikTok browser operation exceeded its configured timeout", code="BROWSER_OPERATION_TIMEOUT")
                if isinstance(failure, PlaywrightTimeoutError)
                else BrowserError("TikTok collection browser operation failed")
            )
        # Probe only after deciding the original outcome: a diagnostic timeout
        # must not turn a browser failure into an expired target/poll budget.
        log_browser_failure(page, settings, failure, operation="collect_profile" if username else "collect_keyword",
                            target=target, poll_id=poll_id, response=capture.summary())
        public_error.events = list(events.values())
        raise public_error from None
    finally:
        page.remove_listener("response", response_handler)
        page.remove_listener("request", capture.request_started)
        page.remove_listener("requestfinished", capture.request_finished)
        page.remove_listener("requestfailed", capture.request_finished)
        logger.info("target_response_observed", extra={"source": Source.TIKTOK, "target_id": target,
                    **capture.summary()})
    if skipped_old:
        log_event(logger, logging.INFO, "old_videos_skipped", source=Source.TIKTOK, target_id=target, item_count=len(skipped_old))
    if capture.last_rate_limit is not None:
        log_event(logger, logging.WARNING, "rate_limit_absorbed", source=Source.TIKTOK, poll_id=poll_id, target_id=target,
                  item_count=len(events), error_code="ENOUGH_ITEMS" if capture.rate_limited else "LATER_RESPONSE_SUCCEEDED")
        if on_rate_limit is not None:
            on_rate_limit(capture.last_rate_limit)
    log_event(logger, logging.INFO, "collection_completed", source=Source.TIKTOK, target_id=target, item_count=len(events))
    return list(events.values())


def collect_profile(
    page: Page, username: str, settings: ScraperSettings, *,
    poll_deadline: Deadline | None = None, sampler: DelaySampler = random_between,
    on_event: Callable[[RawPostEvent, float], None] | None = None, on_batch: Callable[[], None] | None = None,
    transcripts: TranscriptEnricher | None = None, poll_id: str | None = None,
    on_rate_limit: Callable[[RateLimitedError], None] | None = None,
) -> list[RawPostEvent]:
    """Collect one seed using its own limit and the earlier seed/poll deadline."""

    budget = (poll_deadline or Deadline.after(settings.poll_timeout_seconds)).target(settings.seed_timeout_seconds)
    return _collect(page, settings, budget, settings.seed_limit, username=username, sampler=sampler, on_event=on_event, on_batch=on_batch, transcripts=transcripts, poll_id=poll_id, on_rate_limit=on_rate_limit)


def collect_keyword(
    page: Page, query: str, settings: ScraperSettings, *,
    poll_deadline: Deadline | None = None, sampler: DelaySampler = random_between,
    on_event: Callable[[RawPostEvent, float], None] | None = None, on_batch: Callable[[], None] | None = None,
    transcripts: TranscriptEnricher | None = None, poll_id: str | None = None,
    on_rate_limit: Callable[[RateLimitedError], None] | None = None,
) -> list[RawPostEvent]:
    """Collect one query using an independent ceiling and the earlier keyword/poll deadline.

    A search answered with TikTok's soft-block error page (invalid response, no videos, no challenge yet) is
    opened again up to `SOFT_BLOCK_RETRIES` times after a short wait; the reopened page either shows results
    or the challenge that `check_page_access` hands to the solver.
    """

    budget = (poll_deadline or Deadline.after(settings.poll_timeout_seconds)).target(settings.keyword_timeout_seconds)
    logger = logging.getLogger("scraper.tiktok")
    retries = 0
    while True:
        try:
            return _collect(page, settings, budget, settings.keyword_limit, query=query, sampler=sampler, on_event=on_event,
                            on_batch=on_batch, transcripts=transcripts, poll_id=poll_id, on_rate_limit=on_rate_limit)
        except BrowserError as error:
            if not getattr(error, "soft_blocked", False) or retries >= SOFT_BLOCK_RETRIES:
                raise
            retries += 1
            log_event(logger, logging.WARNING, "search_soft_blocked", source=Source.TIKTOK, poll_id=poll_id,
                      target_id=f"keyword:{query}", error_code=error.code)
            budget.wait(page, sample_between(*SOFT_BLOCK_WAIT_SECONDS, sampler))
