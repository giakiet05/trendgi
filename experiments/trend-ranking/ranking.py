"""The old and the new ranking in Python, for the offline measurement only.

The product ranks in Go (`apps/server/internal/publication/ranking.go`). `compare.py --go` writes both inputs and ranks so
the two implementations can be checked against each other.
"""

from __future__ import annotations

from bisect import bisect_left, bisect_right
from collections.abc import Sequence
from dataclasses import dataclass, replace

WEIGHTS = (0.50, 0.25, 0.25)
MIN_ENGAGEMENT_POSTS = 5


@dataclass(frozen=True)
class Topic:
    """What both rankings read about one topic in one run."""

    id: str
    posts: int
    channels: int
    sources: int
    score: float | None
    scored_posts: int
    interactions_total: float | None

    @property
    def engagement(self) -> float | None:
        """The engagement score, or None when fewer than five posts back it."""

        return self.score if self.score is not None and self.scored_posts >= MIN_ENGAGEMENT_POSTS else None


def place(value: float, ordered: Sequence[float]) -> float:
    """Return the share of the other values below `value`, ties sharing the middle."""

    if len(ordered) < 2:
        return 0.5
    below, upto = bisect_left(ordered, value), bisect_right(ordered, value)
    return (below + (upto - below - 1) / 2) / (len(ordered) - 1)


def new_order(topics: Sequence[Topic]) -> list[str]:
    """Return topic IDs best first: freshness 50%, engagement 25%, coverage 25%."""

    posts, sources, channels = (sorted(getattr(topic, name) for topic in topics) for name in ("posts", "sources", "channels"))
    engagement = sorted(topic.engagement for topic in topics if topic.engagement is not None)
    fresh, engaged, wide = WEIGHTS
    scores = {}
    for topic in topics:
        total = fresh * place(topic.posts, posts) + wide * (place(topic.sources, sources) + place(topic.channels, channels)) / 2
        weight = fresh + wide
        if topic.engagement is not None:
            total, weight = total + engaged * place(topic.engagement, engagement), weight + engaged
        scores[topic.id] = round(total / weight, 9)
    return [topic.id for topic in sorted(topics, key=lambda topic: (-scores[topic.id], -topic.posts, topic.id))]


def old_order(topics: Sequence[Topic]) -> list[str]:
    """Return topic IDs best first: posts of the last 24 hours, then total interactions."""

    return [topic.id for topic in sorted(topics, key=lambda topic: (
        -topic.posts, -(topic.interactions_total if topic.interactions_total is not None else -1), topic.id))]


def without_engagement(topics: Sequence[Topic]) -> list[str]:
    """Return the new order when no topic has an engagement score, the reference of criterion 3."""

    return new_order([replace(topic, score=None, scored_posts=0) for topic in topics])
