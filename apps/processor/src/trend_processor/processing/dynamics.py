"""Answer the v0.3 trend questions with numbers from a topic's members (v0.5 round 3, plan Q4).

Pure functions over the members EVALUATE_TRENDS already loads; no external service is called,
and nothing here feeds detection or the lifecycle, so backtest results do not change.
"""

from __future__ import annotations

from collections import Counter
from collections.abc import Iterable, Sequence
from datetime import datetime, timedelta, timezone

from trend_processor.processing.signals import Member

DYNAMICS_WINDOWS = 8
"""Windows (of `trend_window_hours`) kept in the timeline, newest last."""

TOP_CHANNELS = 3
"""Channels counted for the concentration question (v0.3 plan, question 8)."""

TOP_ENGAGEMENT_POSTS = 5
"""Top posts by interactions kept in each topic/trend engagement summary (plan v0.9.8 3.1)."""


def _aware(moment: datetime) -> datetime:
    """Treat naive datetimes as UTC (MongoDB returns naive values without tz_aware)."""

    return moment if moment.tzinfo else moment.replace(tzinfo=timezone.utc)


def empty_trend_dynamics(evaluated_at: datetime, window_hours: int) -> dict | None:
    """Return zero-filled spread dynamics windows for an open trend with no members in the current run.

    Keeps the 8-window timeline intact so downstream APIs report 0 posts in the last 24 hours rather
    than null/missing when a topic has no assigned documents in a run.

    Args:
        evaluated_at: Evaluation time T; windows end here.
        window_hours: Width of one window.

    Returns:
        A zero-filled dynamics document, or None when `window_hours < 1`.
    """

    if window_hours < 1:
        return None
    width = timedelta(hours=window_hours)
    start = evaluated_at - width * DYNAMICS_WINDOWS
    windows = [
        {"start": start + width * index, "posts": 0, "channels": 0, "new_channels": 0}
        for index in range(DYNAMICS_WINDOWS)
    ]
    return {
        "evaluated_at": evaluated_at,
        "window_hours": window_hours,
        "first_post_at": None,
        "first_source": None,
        "posts": 0,
        "channels": 0,
        "windows": windows,
        "outside_seed_share": None,
        "source_shares": {},
        "top_channels": [],
        "top_channels_share": None,
        "engagement_change": None,
    }


def trend_dynamics(members: Sequence[Member], seed_channels: Iterable[str], evaluated_at: datetime, window_hours: int) -> dict | None:
    """Summarize how a topic spreads, for the trend page and ANALYZE_TRENDS.

    Questions (v0.3 plan section 3.6): 1 first post; 3 posts per window; 4 channels and new channels per
    window; 5 share outside seed channels; 6 platforms and which came first; 7 engagement change (None:
    repeated crawls are not compared yet); 8 share of the top three channels. Question 2 is the lifecycle
    status itself.

    Args:
        members: The topic's documents in this run.
        seed_channels: Channel keys of seed targets.
        evaluated_at: Evaluation time T; windows end here.
        window_hours: Width of one window.

    Returns:
        A document of plain values, or None when the topic has no members.
    """

    if not members or window_hours < 1:
        return None
    seeds = set(seed_channels)
    ordered = sorted(members, key=lambda member: _aware(member.published_at))
    first = ordered[0]
    width = timedelta(hours=window_hours)
    start = evaluated_at - width * DYNAMICS_WINDOWS
    seen_channels = {member.channel for member in ordered if member.channel and _aware(member.published_at) < start}
    windows = []
    for index in range(DYNAMICS_WINDOWS):
        low, high = start + width * index, start + width * (index + 1)
        inside = [member for member in ordered if low <= _aware(member.published_at) < high]
        channels = {member.channel for member in inside if member.channel}
        windows.append({"start": low, "posts": len(inside), "channels": len(channels), "new_channels": len(channels - seen_channels)})
        seen_channels |= channels
    with_channel = [member for member in ordered if member.channel]
    channel_posts = Counter(member.channel for member in with_channel)
    # Ties break by channel key so the same members always give the same top channels.
    top = sorted(channel_posts.items(), key=lambda entry: (-entry[1], entry[0]))[:TOP_CHANNELS]
    sources = Counter(member.source for member in ordered)
    return {
        "evaluated_at": evaluated_at,
        "window_hours": window_hours,
        "first_post_at": _aware(first.published_at),
        "first_source": first.source,
        "posts": len(ordered),
        "channels": len(channel_posts),
        "windows": windows,
        # None when no post has a known channel, so "unknown" is not shown as 0 %.
        "outside_seed_share": (sum(member.channel not in seeds for member in with_channel) / len(with_channel)) if with_channel else None,
        "source_shares": {source: count / len(ordered) for source, count in sorted(sources.items())},
        "top_channels": [{"channel": channel, "posts": count} for channel, count in top],
        "top_channels_share": (sum(count for _, count in top) / len(with_channel)) if with_channel else None,
        "engagement_change": None,
    }


def engagement_summary(members: Sequence[Member], *, top_limit: int = TOP_ENGAGEMENT_POSTS) -> dict | None:
    """Aggregate observed views, interactions, per-platform breakdown and top posts for a topic or trend (plan v0.9.8 3.1).

    Interactions follow the same definition as `latest_interactions` (likes + comments + shares + reposts + quotes +
    saves, excluding views). Platforms that report no metrics (such as News) keep `views: None` and
    `interactions: None` rather than 0 so missing metrics are never conflated with zero engagement.

    Args:
        members: Clustered documents of the topic or trend episode.
        top_limit: Maximum number of top-engagement document IDs to include.

    Returns:
        A plain dictionary ready for MongoDB storage, or None when `members` is empty.
    """

    if not members:
        return None
    views_total = 0
    has_views = False
    interactions_total = 0.0
    has_interactions = False
    posts_with_metrics = 0
    source_stats: dict[str, dict] = {}
    for member in members:
        bucket = source_stats.setdefault(member.source, {
            "posts": 0, "posts_with_metrics": 0, "_views": 0, "_has_views": False,
            "_interactions": 0.0, "_has_interactions": False,
        })
        bucket["posts"] += 1
        member_has_metrics = False
        if member.views is not None:
            views_total += int(member.views)
            has_views = True
            bucket["_views"] += int(member.views)
            bucket["_has_views"] = True
            member_has_metrics = True
        if member.interactions is not None:
            interactions_total += float(member.interactions)
            has_interactions = True
            bucket["_interactions"] += float(member.interactions)
            bucket["_has_interactions"] = True
            member_has_metrics = True
        if member_has_metrics:
            posts_with_metrics += 1
            bucket["posts_with_metrics"] += 1
    by_source = {
        source: {
            "posts": bucket["posts"],
            "posts_with_metrics": bucket["posts_with_metrics"],
            "views": bucket["_views"] if bucket["_has_views"] else None,
            "interactions": int(round(bucket["_interactions"])) if bucket["_has_interactions"] else None,
        }
        for source, bucket in sorted(source_stats.items())
    }
    ranked = [
        member for member in members
        if member.document_id and (member.interactions is not None or member.views is not None)
    ]
    # Rank posts with interactions first (highest interactions, tie-break by views then deterministic ID).
    ranked.sort(key=lambda m: (m.interactions is None, -(m.interactions or 0.0), -(m.views or 0), m.document_id or ""))
    top_document_ids = list(dict.fromkeys(member.document_id for member in ranked if member.document_id))[:top_limit]
    return {
        "views_total": views_total if has_views else None,
        "interactions_total": int(round(interactions_total)) if has_interactions else None,
        "posts_total": len(members),
        "posts_with_metrics": posts_with_metrics,
        "by_source": by_source,
        "top_document_ids": top_document_ids,
    }
