"""Fetch and anonymize top YouTube comments via Data API v3 `commentThreads.list` (plan v0.9.8 3.5)."""

from __future__ import annotations

import logging
from collections.abc import Sequence
from datetime import datetime, timezone
from typing import Protocol

from scraper_shared.comments import hash_author, select_top_for_comments
from scraper_shared.logging import log_event
from scraper_shared.validation import validate_raw_post
from trend_contracts import CommentItem, CommentSample, RawPostEvent, Source

from youtube_scraper.errors import TargetUnavailableError, YouTubeError
from youtube_scraper.parser import utc_now
from youtube_scraper.timeouts import Deadline

_FATAL_CODES = frozenset({"QUOTA_EXCEEDED", "API_KEY_INVALID", "API_KEY_MISSING", "RATE_LIMITED"})


class CommentApiClient(Protocol):
    """Subset of `YouTubeApiClient` required for fetching video comment threads."""

    def get(self, endpoint: str, params: dict[str, str], deadline: Deadline) -> dict:
        """Return one YouTube API resource page."""


def _normalize_utc(value: object) -> str | None:
    """Return a canonical ISO UTC timestamp string, or None when absent or malformed."""

    if not isinstance(value, str) or not value.strip():
        return None
    try:
        parsed = datetime.fromisoformat(value.strip().replace("Z", "+00:00"))
    except ValueError:
        return None
    if parsed.tzinfo is None:
        return None
    return parsed.astimezone(timezone.utc).isoformat().replace("+00:00", "Z")


def parse_comment_threads(payload: dict, *, salt: str, max_items: int = 20) -> list[CommentItem]:
    """Parse `commentThreads.list` items into anonymized `CommentItem` records.

    Author names are never kept; only `authorChannelId.value` (or fallback display name when absent)
    is hashed with `salt`.

    Args:
        payload: Raw JSON response from `commentThreads.list`.
        salt: Deployment salt for `author_hash`.
        max_items: Maximum number of comments to return (`N`).

    Returns:
        Validated list of `CommentItem` dicts with unique `external_id`s.
    """

    raw_items = payload.get("items")
    if not isinstance(raw_items, list):
        return []
    comments: list[CommentItem] = []
    seen: set[str] = set()
    for thread in raw_items:
        if len(comments) >= max_items:
            break
        if not isinstance(thread, dict):
            continue
        top = (thread.get("snippet") or {}).get("topLevelComment")
        if not isinstance(top, dict):
            continue
        comment_id = top.get("id") or thread.get("id")
        snippet = top.get("snippet")
        if not isinstance(comment_id, str) or not comment_id.strip() or comment_id in seen or not isinstance(snippet, dict):
            continue
        text = snippet.get("textOriginal") or snippet.get("textDisplay")
        if not isinstance(text, str) or not text.strip():
            continue
        likes_raw = snippet.get("likeCount")
        likes = int(likes_raw) if isinstance(likes_raw, int) and not isinstance(likes_raw, bool) and likes_raw >= 0 else None
        author_channel = snippet.get("authorChannelId")
        raw_author = author_channel.get("value") if isinstance(author_channel, dict) else None
        if not raw_author and isinstance(snippet.get("authorDisplayName"), str):
            raw_author = snippet["authorDisplayName"]
        seen.add(comment_id)
        comments.append({
            "external_id": comment_id.strip(),
            "text": text.strip(),
            "likes": likes,
            "published_at": _normalize_utc(snippet.get("publishedAt")),
            "author_hash": hash_author(Source.YOUTUBE, raw_author, salt=salt),
            "is_reply": False,
        })
    return comments


class YouTubeCommentEnricher:
    """Attach anonymized top comments to the top K videos of each YouTube target (plan v0.9.8 3.5)."""

    def __init__(
        self,
        client: CommentApiClient,
        *,
        max_posts_per_target: int = 10,
        max_comments_per_post: int = 20,
        author_hash_salt: str = "trend-comments-v1",
        enabled: bool = False,
        logger: logging.Logger | None = None,
    ) -> None:
        """Configure comment enrichment budgets and privacy salt.

        Args:
            client: YouTube Data API v3 client.
            max_posts_per_target: Maximum videos enriched per target (`K`, default 10).
            max_comments_per_post: Maximum comments requested per video (`N`, default 20).
            author_hash_salt: Salt for `author_hash`.
            enabled: When False, enrichment is a no-op.
            logger: Optional structured logger.
        """

        self._client = client
        self._max_posts = max(0, max_posts_per_target)
        self._max_comments = max(1, min(100, max_comments_per_post))
        self._salt = author_hash_salt
        self._enabled = enabled
        self._logger = logger or logging.getLogger("scraper.youtube.comments")

    @property
    def enabled(self) -> bool:
        """Return whether comment enrichment is enabled for this poll."""

        return self._enabled

    def enrich_batch(self, events: Sequence[RawPostEvent], deadline: Deadline, *, remaining_budget: int | None = None) -> int:
        """Enrich up to `remaining_budget` (default `K`) top videos in `events` with comments.

        Mutates selected events in place by attaching `content["comments"]` and re-validates them.
        `COMMENTS_DISABLED` (HTTP 403) is recorded as `status="UNAVAILABLE"`; fatal quota/auth errors
        propagate so the poll stops spending quota.

        Args:
            events: Candidate video events in the current batch.
            deadline: Target deadline.
            remaining_budget: Remaining per-target video budget; defaults to `self._max_posts`.

        Returns:
            Number of videos for which a comment request was attempted.
        """

        if not self._enabled or not events:
            return 0
        budget = self._max_posts if remaining_budget is None else max(0, remaining_budget)
        if budget <= 0:
            return 0
        selected = select_top_for_comments(events, limit=budget)
        attempted = 0
        for event in selected:
            deadline.remaining()
            video_id = event["external_id"]
            attempted += 1
            sample = self._fetch_sample(video_id, deadline)
            event["content"]["comments"] = sample
            validate_raw_post(event)
        return attempted

    def _fetch_sample(self, video_id: str, deadline: Deadline) -> CommentSample:
        """Fetch one video's top relevance comments, mapping `commentsDisabled` to `UNAVAILABLE`."""

        observed_at = utc_now()
        try:
            payload = self._client.get(
                "commentThreads",
                {
                    "part": "snippet",
                    "videoId": video_id,
                    "order": "relevance",
                    "maxResults": str(self._max_comments),
                    "textFormat": "plainText",
                },
                deadline,
            )
            items = parse_comment_threads(payload, salt=self._salt, max_items=self._max_comments)
            return {
                "status": "SUCCESS",
                "observed_at": observed_at,
                "order": "relevance",
                "items": items,
                "error_code": None,
            }
        except TargetUnavailableError as error:
            if error.code == "COMMENTS_DISABLED":
                return {
                    "status": "UNAVAILABLE",
                    "observed_at": observed_at,
                    "order": "relevance",
                    "items": [],
                    "error_code": "COMMENTS_DISABLED",
                }
            log_event(self._logger, logging.WARNING, "comment_fetch_failed", source=Source.YOUTUBE, error_code=error.code)
            return {
                "status": "FAILED",
                "observed_at": observed_at,
                "order": "relevance",
                "items": [],
                "error_code": error.code,
            }
        except YouTubeError as error:
            if error.code in _FATAL_CODES:
                raise
            log_event(self._logger, logging.WARNING, "comment_fetch_failed", source=Source.YOUTUBE, error_code=error.code)
            return {
                "status": "FAILED",
                "observed_at": observed_at,
                "order": "relevance",
                "items": [],
                "error_code": error.code,
            }
