"""Reuse experiment uploads pagination and batch hydration; add official keyword discovery."""

import logging
import re
from datetime import datetime, timezone
from typing import Callable, Protocol

from scraper_shared.diagnostics import failure_scope, log_failure
from scraper_shared.logging import log_event
from scraper_shared.recency import is_older, published_cutoff
from scraper_shared.transcripts.enrichment import TranscriptEnricher
from scraper_shared.validation import validate_raw_post
from trend_contracts import RawPostEvent, Source

from youtube_scraper.comments import YouTubeCommentEnricher
from youtube_scraper.config import ScraperSettings
from youtube_scraper.errors import TargetUnavailableError, YouTubeError
from youtube_scraper.parser import utc_now, video_event
from youtube_scraper.timeouts import Deadline


class ApiClient(Protocol):
    """Describe the official API boundary used by collectors and offline fixtures."""

    def with_timeout(self, timeout_seconds: float) -> ApiClient:
        """Return a request-timeout view without mutating a shared client."""

    def get(self, endpoint: str, params: dict[str, str], deadline: Deadline) -> dict:
        """Return one API resource page or raise a sanitized YouTubeError."""


def collect_seed(
    client: ApiClient, channel_id: str, settings: ScraperSettings, *, poll_deadline: Deadline | None = None,
    on_event: Callable[[RawPostEvent, float], None] | None = None, on_batch: Callable[[], None] | None = None,
    transcripts: TranscriptEnricher | None = None, comments: YouTubeCommentEnricher | None = None,
) -> list[RawPostEvent]:
    """Resolve a channel's uploads playlist and return capped current video snapshots.

    Videos published before the `max_age_hours` cutoff are skipped; since the uploads playlist is
    newest first, paging stops after the first page that reaches the cutoff.
    """

    with failure_scope("youtube", "collection", target_id=channel_id, timeout_seconds=settings.seed_timeout_seconds):
        budget = (poll_deadline or Deadline.after(settings.poll_timeout_seconds)).target(settings.seed_timeout_seconds)
        channels = client.get("channels", {"part": "snippet,contentDetails", "id": channel_id}, budget).get("items", [])
        if len(channels) != 1 or not isinstance(channels[0], dict) or channels[0].get("id") != channel_id:
            raise TargetUnavailableError("Configured YouTube channel was not found")
        details = channels[0].get("contentDetails", {})
        playlists = details.get("relatedPlaylists", {}) if isinstance(details, dict) else {}
        uploads = playlists.get("uploads") if isinstance(playlists, dict) else None
        if not isinstance(uploads, str) or not uploads:
            raise TargetUnavailableError("Configured YouTube channel has no uploads playlist")
        return _collect_pages(
            client, "playlistItems", {"part": "contentDetails", "playlistId": uploads},
            budget, settings.seed_limit, channel_id=channel_id, on_event=on_event, on_batch=on_batch,
            transcripts=transcripts, comments=comments, cutoff=published_cutoff(settings.max_age_hours),
        )


def collect_keyword(
    client: ApiClient, query: str, settings: ScraperSettings, *, poll_deadline: Deadline | None = None,
    on_event: Callable[[RawPostEvent, float], None] | None = None, on_batch: Callable[[], None] | None = None,
    transcripts: TranscriptEnricher | None = None, comments: YouTubeCommentEnricher | None = None,
) -> list[RawPostEvent]:
    """Discover video IDs through search.list, then hydrate official metrics as for seeds.

    The search is limited to videos published after the `max_age_hours` cutoff (`publishedAfter`) and to one
    page of at most 50 results: the server counts one search.list call per keyword against the daily quota.
    """

    with failure_scope("youtube", "collection", target_id=f"keyword:{query}", timeout_seconds=settings.keyword_timeout_seconds):
        budget = (poll_deadline or Deadline.after(settings.poll_timeout_seconds)).target(settings.keyword_timeout_seconds)
        params = {"part": "snippet", "q": query, "type": "video", "order": settings.search_order}
        if settings.search_region:
            params["regionCode"] = settings.search_region
        if settings.search_language:
            params["relevanceLanguage"] = settings.search_language
        cutoff = published_cutoff(settings.max_age_hours)
        if cutoff is not None:
            params["publishedAfter"] = rfc3339(cutoff)
        return _collect_pages(client, "search", params, budget, settings.keyword_limit, query=query, on_event=on_event, on_batch=on_batch, transcripts=transcripts, comments=comments)


def rfc3339(value: datetime) -> str:
    """Format an aware time as the second-precision UTC RFC 3339 text the Data API accepts."""

    return value.astimezone(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def _collect_pages(
    client: ApiClient, endpoint: str, params: dict[str, str], budget: Deadline, limit: int,
    *, channel_id: str | None = None, query: str | None = None,
    on_event: Callable[[RawPostEvent, float], None] | None = None, on_batch: Callable[[], None] | None = None,
    transcripts: TranscriptEnricher | None = None, comments: YouTubeCommentEnricher | None = None,
    cutoff: datetime | None = None,
) -> list[RawPostEvent]:
    """Paginate distinct IDs, hydrate batches up to 50, and retain data on later failure.

    Keyword searches stop after their first page, because every further page costs a scarce search.list call.

    With a cutoff (seeds only), playlist items published earlier are skipped before hydration and
    paging stops after the page that contained them.
    """

    events: dict[str, RawPostEvent] = {}
    reached_cutoff = False
    seen: set[str] = set()
    tokens: set[str] = set()
    logger = logging.getLogger("scraper.youtube")
    target = channel_id or f"keyword:{query}"
    fresh: list[tuple[RawPostEvent, dict]] = []
    comments_attempted = 0
    try:
        while len(seen) < limit:
            budget.remaining()
            page = client.get(endpoint, {**params, "maxResults": str(min(50, limit - len(seen)))}, budget)
            ids = []
            for item in page["items"]:
                if not isinstance(item, dict):
                    raise TargetUnavailableError("YouTube page contains an invalid item", code="INVALID_API_RESPONSE")
                identity = item.get("id", {}) if query is not None else item.get("contentDetails", {})
                video_id = identity.get("videoId") if isinstance(identity, dict) else None
                if not isinstance(video_id, str) or not re.fullmatch(r"[A-Za-z0-9_-]{11}", video_id):
                    log_event(logger, logging.WARNING, "video_id_unavailable", source=Source.YOUTUBE, target_id=target)
                    continue
                if isinstance(identity, dict) and is_older(identity.get("videoPublishedAt"), cutoff):
                    reached_cutoff = True
                    continue
                if video_id not in seen and len(seen) < limit:
                    seen.add(video_id)
                    ids.append(video_id)
            if ids:
                batch = client.get("videos", {"part": "snippet,contentDetails,statistics", "id": ",".join(ids)}, budget)
                observed_at = utc_now()
                fresh = []
                for video in batch["items"]:
                    budget.remaining()
                    if not isinstance(video, dict) or video.get("id") not in ids:
                        raise TargetUnavailableError("YouTube returned an unexpected video", code="INVALID_API_RESPONSE")
                    snippet = video.get("snippet", {})
                    if not isinstance(snippet, dict):
                        raise TargetUnavailableError("YouTube video metadata is invalid", code="INVALID_VIDEO_DATA")
                    if channel_id is not None and snippet.get("channelId") != channel_id:
                        log_event(logger, logging.WARNING, "video_channel_mismatch", source=Source.YOUTUBE, target_id=target)
                        continue
                    try:
                        event = video_event(video, channel_id, observed_at, query=query)
                        validate_raw_post(event)
                    except (ValueError, TypeError, KeyError, AttributeError) as failure:
                        log_failure(failure, source="youtube", stage="parse", target_id=target, error_code="INVALID_VIDEO_DATA")
                        raise TargetUnavailableError("YouTube video did not match the event contract", code="INVALID_VIDEO_DATA") from None
                    if event["external_id"] not in events and event["external_id"] not in {item[0]["external_id"] for item in fresh}:
                        fresh.append((event, video))
                # Transcripts dominate per-video time, so the batch is enriched concurrently before
                # any item is registered; callbacks still see enriched items in API order.
                if transcripts is not None and fresh:
                    transcripts.enrich_many(fresh, budget.expires_at)
                if comments is not None and comments.enabled and fresh:
                    remaining = max(0, comments._max_posts - comments_attempted)
                    if remaining > 0:
                        comments_attempted += comments.enrich_batch([item[0] for item in fresh], budget, remaining_budget=remaining)
                for event, _ in fresh:
                    events[event["external_id"]] = event
                    if on_event is not None:
                        on_event(event, budget.expires_at)
                if on_batch is not None:
                    on_batch()
                log_event(logger, logging.INFO, "collection_progress", source=Source.YOUTUBE, target_id=target, item_count=len(events))
            budget.remaining()
            if len(seen) >= limit:
                reason = "ITEM_LIMIT_REACHED"
                break
            if reached_cutoff:
                reason = "OLDER_THAN_SINCE"
                break
            token = page.get("nextPageToken")
            if not token:
                reason = "NO_NEXT_PAGE"
                break
            if query is not None:
                reason = "SEARCH_PAGE_LIMIT"
                break
            if not isinstance(token, str) or token in tokens:
                raise TargetUnavailableError("YouTube pagination stopped making progress", code="PAGINATION_STALLED")
            tokens.add(token)
            params = {**params, "pageToken": token}
    except YouTubeError as error:
        # Keep validated items of an interrupted batch, enriched or not, like earlier batches.
        for event, _ in fresh:
            events.setdefault(event["external_id"], event)
        error.events = list(events.values())
        raise
    log_event(logger, logging.INFO, "collection_stopped", source=Source.YOUTUBE, target_id=target, item_count=len(events), error_code=reason)
    return list(events.values())
