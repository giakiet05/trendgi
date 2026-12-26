"""Score how much engagement a topic gets, for ranking only.

Raw interactions cannot be added across platforms, and they grow with the age of a post. A post is therefore placed among
the posts of the same source and age, and a topic gets the average place of its posts. Nothing here opens, follows or
closes a trend.
"""

from __future__ import annotations

from bisect import bisect_left, bisect_right
from collections import defaultdict
from collections.abc import Iterable, Mapping, Sequence
from dataclasses import dataclass
from datetime import datetime, timedelta

AGE_LIMITS = (timedelta(hours=6), timedelta(hours=24), timedelta(days=3))
"""Upper bounds of the age groups; a post older than the last bound belongs to one more group."""

MIN_GROUP_POSTS = 30
"""Smallest group a post is compared with; below it the post is compared with every post of its source."""


@dataclass(frozen=True)
class EngagedPost:
    """One post whose interactions were read.

    Attributes:
        item_id: Content item ID.
        source: Platform.
        published_at: Timezone-aware publish time.
        read_at: Timezone-aware time its interactions were read.
        interactions: Likes, comments, shares, reposts, quotes and saves.
    """

    item_id: str
    source: str
    published_at: datetime
    read_at: datetime
    interactions: float


@dataclass(frozen=True)
class TopicEngagement:
    """Engagement of a topic in one run.

    Attributes:
        score: Average place of its scored posts, 0 to 1; None when no post has one.
        posts: How many posts have one.
    """

    score: float | None
    posts: int


def age_group(published_at: datetime, read_at: datetime) -> int:
    """Return the age group of a post at the moment its interactions were read, 0 being the youngest."""

    age = read_at - published_at
    return next((index for index, limit in enumerate(AGE_LIMITS) if age < limit), len(AGE_LIMITS))


def place(value: float, ordered: Sequence[float]) -> float:
    """Return the share of the other values below `value`; equal values share the place in the middle of their tie.

    Args:
        value: A value of `ordered`.
        ordered: The values compared, ascending and including `value`.

    Returns:
        0 for the lowest value, 1 for the highest, 0.5 when there is nothing to compare with.
    """

    if len(ordered) < 2:
        return 0.5
    below, upto = bisect_left(ordered, value), bisect_right(ordered, value)
    return (below + (upto - below - 1) / 2) / (len(ordered) - 1)


def post_scores(posts: Iterable[EngagedPost]) -> dict[str, float]:
    """Place every post among the posts of its source and age group.

    Args:
        posts: Every post of the run whose interactions were read, one per content item.

    Returns:
        Score from 0 to 1 per content item ID.
    """

    posts = list(posts)
    by_source: dict[str, list[float]] = defaultdict(list)
    by_group: dict[tuple[str, int], list[float]] = defaultdict(list)
    for post in posts:
        by_source[post.source].append(post.interactions)
        by_group[post.source, age_group(post.published_at, post.read_at)].append(post.interactions)
    for values in (*by_source.values(), *by_group.values()):
        values.sort()
    scores = {}
    for post in posts:
        group = by_group[post.source, age_group(post.published_at, post.read_at)]
        scores[post.item_id] = place(post.interactions, group if len(group) >= MIN_GROUP_POSTS else by_source[post.source])
    return scores


def topic_engagement(item_ids: Iterable[str], scores: Mapping[str, float]) -> TopicEngagement:
    """Average the scores of a topic's posts; posts without one (News, failed reads) are left out, not counted as 0.

    Args:
        item_ids: Content items the topic published in the window.
        scores: Result of `post_scores`.

    Returns:
        The average and how many posts it covers.
    """

    known = [scores[item_id] for item_id in item_ids if item_id in scores]
    return TopicEngagement(sum(known) / len(known) if known else None, len(known))
