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


def _aware(moment: datetime) -> datetime:
    """Treat naive datetimes as UTC (MongoDB returns naive values without tz_aware)."""

    return moment if moment.tzinfo else moment.replace(tzinfo=timezone.utc)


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
