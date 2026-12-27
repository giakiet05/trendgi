"""Record what happened to each target of one poll so the server can schedule targets individually."""

from __future__ import annotations

from collections.abc import Collection, Iterable
from datetime import datetime, timedelta, timezone
from enum import StrEnum
from typing import Any

from trend_contracts import RawPostEvent

KEYWORD_PREFIX = "keyword:"
# Posts published inside this window measure a target's posts per day, whatever the time since its last crawl.
RECENT_WINDOW = timedelta(hours=24)
# Fewer posts than this say too little about a rate to extrapolate from.
MIN_EXTRAPOLATED_POSTS = 5


class TargetState(StrEnum):
    """Describe the final state of one requested target."""

    COMPLETED = "COMPLETED"
    FAILED = "FAILED"
    NOT_ATTEMPTED = "NOT_ATTEMPTED"


class TargetOutcomes:
    """Hold one outcome per requested target; targets nobody reports stay NOT_ATTEMPTED."""

    def __init__(self, names: Iterable[str], keywords: Collection[str], seed_limit: int, always_cut: bool = False) -> None:
        """Start every target as NOT_ATTEMPTED.

        Args:
            names: Requested target names, in poll order.
            keywords: Names among them that are `keyword:<query>` searches.
            seed_limit: Most posts one seed may return; reaching it means the feed was cut short.
            always_cut: Whether the source never shows a whole feed (Facebook logged out stops at a login wall).
        """

        self._seed_limit, self._always_cut = seed_limit, always_cut

        self._outcomes: dict[str, dict[str, Any]] = {
            name: {"kind": "KEYWORD" if name in keywords else "SEED",
                   "key": name.removeprefix(KEYWORD_PREFIX) if name in keywords else name,
                   "state": TargetState.NOT_ATTEMPTED, "item_count": 0, "posts_per_day": 0.0,
                   "latest_published_at": None, "error_code": None}
            for name in names
        }

    def complete(self, name: str, events: Iterable[RawPostEvent]) -> None:
        """Mark a target collected; names that were not requested (local feeds) are ignored."""

        self._finish(name, TargetState.COMPLETED, None, events)

    def fail(self, name: str, error_code: str, events: Iterable[RawPostEvent] = ()) -> None:
        """Mark a target failed with a stable code, keeping the counts of its partial items."""

        self._finish(name, TargetState.FAILED, error_code, events)

    def _finish(self, name: str, state: TargetState, error_code: str | None, events: Iterable[RawPostEvent]) -> None:
        """Store the final state and the publication-time counts of one target's distinct items."""

        outcome = self._outcomes.get(name)
        if outcome is None:
            return
        distinct = {event["external_id"]: event for event in events}
        published = [time for event in distinct.values() if (time := _published(event)) is not None]
        now = datetime.now(timezone.utc)
        outcome.update(
            state=state, error_code=error_code, item_count=len(distinct),
            posts_per_day=_posts_per_day(published, now, cut_short=state is TargetState.FAILED or self._always_cut
                                         or len(distinct) >= self._seed_limit),
            latest_published_at=max(published).isoformat().replace("+00:00", "Z") if published else None,
        )

    def count(self, state: TargetState) -> int:
        """Return how many requested targets are in one state."""

        return sum(outcome["state"] is state for outcome in self._outcomes.values())

    @property
    def failed(self) -> int:
        """Return the number of targets that were tried and failed."""

        return self.count(TargetState.FAILED)

    def snapshot(self) -> list[dict[str, Any]]:
        """Return detached outcomes in poll order."""

        return [dict(outcome) for outcome in self._outcomes.values()]


def _posts_per_day(published: list[datetime], now: datetime, *, cut_short: bool) -> float:
    """Estimate how many posts a target publishes per day from one crawl.

    Counting the last day is exact when the crawl saw all of it. A crawl that was cut short and reached no
    post older than a day saw only part of it, so the rate of the visible span is used instead.

    Args:
        published: Publication times of the collected posts.
        now: Time of the crawl.
        cut_short: Whether a limit, wall or failure stopped the crawl before the end of its age window.

    Returns:
        Posts per day; 0.0 without a recent post.
    """

    recent = [time for time in published if time >= now - RECENT_WINDOW]
    if not cut_short or len(recent) < MIN_EXTRAPOLATED_POSTS or len(recent) < len(published):
        return float(len(recent))
    # At least one hour, so a burst of posts minutes ago does not become thousands per day.
    span = max(now - min(recent), timedelta(hours=1))
    return round(len(recent) * (RECENT_WINDOW / span), 1)


def _published(event: RawPostEvent) -> datetime | None:
    """Parse an event's publication time; a missing or unusable time returns None."""

    value = event.get("published_at")
    if not value:
        return None
    try:
        parsed = datetime.fromisoformat(value)
    except ValueError:
        return None
    return parsed.astimezone(timezone.utc) if parsed.tzinfo else parsed.replace(tzinfo=timezone.utc)
