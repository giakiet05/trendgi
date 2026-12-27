"""Choose a few fast-growing posts to open once more after they scrolled out of the visible feed.

A logged-out visitor sees only the newest 6-10 posts, so a busy Page's post is usually read once, hours
old, and its counters then stay frozen. Half of a post's engagement arrives after its first six hours.
Opening every post again would multiply the requests, so this ledger remembers recently published posts
and hands out a small daily number of them, fastest growing first, about a day after publication.
"""

from __future__ import annotations

import json
import logging
import os
import tempfile
from collections.abc import Iterable
from dataclasses import asdict, dataclass
from datetime import datetime, timedelta, timezone
from pathlib import Path

from trend_contracts import RawPostEvent

from facebook_scraper.search import normalize_permalink

logger = logging.getLogger("scraper.facebook")

# A post is reopened once inside this age range: most of its engagement has arrived and it is still recent.
MIN_AGE = timedelta(hours=24)
MAX_AGE = timedelta(hours=48)
# A post last read at this age or later already has most of its final counters.
SETTLED_AGE = timedelta(hours=12)
# Below this many interactions a post is not worth a request.
MIN_ENGAGEMENT = 20
BUDGET_WINDOW = timedelta(hours=24)
MAX_POSTS = 10_000


@dataclass(frozen=True, slots=True)
class RefreshPost:
    """Hold what is needed to reopen one post; no text and no author.

    @param external_id: Numeric post ID.
    @param url: Permalink of the post.
    @param seed: Seed the post was collected from.
    @param published_at: Publication time as ISO UTC.
    @param seen_at: Time of the last observation as ISO UTC.
    @param engagement: Likes, comments and shares at the last observation.
    """

    external_id: str
    url: str
    seed: str
    published_at: str
    seen_at: str
    engagement: int

    @property
    def seen_age(self) -> timedelta:
        """Return how old the post was when it was last observed."""

        return _time(self.seen_at) - _time(self.published_at)

    @property
    def velocity(self) -> float:
        """Return interactions per hour of age at the last observation (at least half an hour)."""

        return self.engagement / max(self.seen_age / timedelta(hours=1), 0.5)


def _time(value: str) -> datetime:
    """Parse an ISO timestamp as aware UTC.

    @raises ValueError: When the text is not a timestamp.
    """

    parsed = datetime.fromisoformat(value)
    return parsed if parsed.tzinfo else parsed.replace(tzinfo=timezone.utc)


def refreshable(event: RawPostEvent) -> RefreshPost | None:
    """Turn a collected event into a refresh candidate.

    @param event: Collected event.
    @returns: The candidate, or None for keyword results, posts without all three counters or a
        publication time, reels (they open an endless carousel) and videos (a logged-out watch page shows
        no share count).
    """

    seed, metrics = event["discovery"]["target"], event["metrics"]
    published, link = event["published_at"], normalize_permalink(event["url"])
    if seed is None or metrics is None or published is None or link is None or link.key.startswith("video:"):
        return None
    counts = [metrics[name] for name in ("likes", "comments", "shares")]
    if any(count is None for count in counts):
        return None
    return RefreshPost(event["external_id"], link.url, seed, published, event["collected_at"], sum(counts))


class RefreshLedger:
    """Remember recently published posts and ration how many are reopened per day.

    One poll runs at a time, so the ledger needs no lock. It is one JSON file on the scraper's data volume;
    losing it only delays refreshes by a day.
    """

    def __init__(self, path: Path | None, per_day: int, per_poll: int) -> None:
        """Bind the file and the budgets; the file is read on first use.

        @param path: JSON file, or None to disable refreshes.
        @param per_day: Most posts opened in any 24 hours; 0 disables refreshes.
        @param per_poll: Most posts opened at the end of one poll.
        """

        self._path = path if per_day > 0 and per_poll > 0 else None
        self._per_day, self._per_poll = per_day, per_poll
        self._posts: dict[str, RefreshPost] | None = None
        self._opened: list[str] = []

    @property
    def enabled(self) -> bool:
        """Tell whether posts are remembered and reopened."""

        return self._path is not None

    @classmethod
    def in_directory(cls, directory: Path, per_day: int, per_poll: int) -> RefreshLedger:
        """Keep the ledger in a data directory; a missing directory (local runs) disables it.

        @param directory: Persistent data directory of the scraper.
        @param per_day: Daily budget.
        @param per_poll: Budget of one poll.
        @returns: The ledger.
        """

        if not directory.is_dir():
            logger.warning("refresh ledger disabled: directory missing", extra={"error_code": "LEDGER_DIRECTORY_MISSING"})
            return cls(None, per_day, per_poll)
        return cls(directory / "refresh-ledger.json", per_day, per_poll)

    def due(self, now: datetime, exclude: Iterable[str] = ()) -> list[RefreshPost]:
        """Return the posts to open now, fastest growing first, within both budgets.

        @param now: Aware current time.
        @param exclude: Post IDs this poll already observed.
        @returns: At most ``per_poll`` posts.
        """

        if not self.enabled:
            return []
        posts, skip = self._loaded(), set(exclude)
        spent = sum(now - _time(opened) < BUDGET_WINDOW for opened in self._opened)
        eligible = [post for key, post in posts.items() if key not in skip and post.engagement >= MIN_ENGAGEMENT
                    and post.seen_age < SETTLED_AGE and MIN_AGE <= now - _time(post.published_at) <= MAX_AGE]
        eligible.sort(key=lambda post: post.velocity, reverse=True)
        return eligible[:max(0, min(self._per_poll, self._per_day - spent))]

    def opened(self, post: RefreshPost, now: datetime) -> None:
        """Spend budget on one post and forget it, whether or not it could be read.

        @param post: Post that was requested.
        @param now: Aware current time.
        """

        self._loaded().pop(post.external_id, None)
        self._opened.append(now.isoformat())

    def record(self, events: Iterable[RawPostEvent], now: datetime) -> None:
        """Remember the delivered posts of a poll, drop expired ones and persist atomically.

        A write failure is logged and ignored: the posts stay in memory for the next poll.

        @param events: Delivered events; posts too old to be reopened are ignored.
        @param now: Aware current time.
        """

        if self._path is None:
            return
        posts = self._loaded()
        for event in events:
            if (post := refreshable(event)) is not None:
                posts[post.external_id] = post
        kept = [post for post in posts.values() if now - _time(post.published_at) <= MAX_AGE]
        kept.sort(key=lambda post: post.published_at, reverse=True)
        self._posts = {post.external_id: post for post in kept[:MAX_POSTS]}
        self._opened = [opened for opened in self._opened if now - _time(opened) < BUDGET_WINDOW]
        payload = {"opened": self._opened, "posts": [asdict(post) for post in self._posts.values()]}
        try:
            with tempfile.NamedTemporaryFile("w", encoding="utf-8", dir=self._path.parent, delete=False,
                                             prefix=".refresh-", suffix=".tmp") as handle:
                json.dump(payload, handle, separators=(",", ":"))
            os.replace(handle.name, self._path)
        except OSError as error:
            logger.warning("refresh ledger not saved", extra={"error_code": "LEDGER_WRITE_FAILED", "exception_type": type(error).__name__})

    def _loaded(self) -> dict[str, RefreshPost]:
        """Return the remembered posts, reading the file once; an unusable file starts empty."""

        if self._posts is None:
            self._posts = {}
            try:
                raw = json.loads(self._path.read_text(encoding="utf-8")) if self._path is not None else {}
                posts = [RefreshPost(**row) for row in raw.get("posts", [])]
                opened = [value for value in raw.get("opened", []) if _time(value)]
                self._posts = {post.external_id: post for post in posts if post.seen_age is not None}
                self._opened = opened
            except FileNotFoundError:
                pass
            except (OSError, ValueError, TypeError, AttributeError) as error:
                logger.warning("refresh ledger unreadable; starting empty",
                               extra={"error_code": "LEDGER_UNREADABLE", "exception_type": type(error).__name__})
        return self._posts
