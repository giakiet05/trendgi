"""Replay prod timelines: which posts do short logged-out visits see, and how final are their counters?

Runs the scraper's real RefreshLedger, offline, in its image. Input: one JSON array per observation,
[external_id, published_at, collected_at, likes, comments, shares, target, surface] (export in REPORT.md).

    python simulate.py observations.jsonl
"""

import bisect
import collections
import json
import math
import random
import sys
import tempfile
from collections.abc import Callable
from datetime import datetime, timezone
from pathlib import Path

import numpy as np
from facebook_scraper.refresh import RefreshLedger

KNOTS = [0.5, 1, 2, 4, 6, 9, 12, 18, 24, 36, 48, 72, 120]
START, END = "2026-12-10T00:00:00Z", "2026-12-14T00:00:00Z"
BATCH = 25


def hours(value: str) -> float:
    """Return an ISO timestamp as hours since the epoch."""

    return datetime.fromisoformat(value).timestamp() / 3600


def moment(value: float) -> datetime:
    """Return hours since the epoch as aware UTC."""

    return datetime.fromtimestamp(value * 3600, timezone.utc)


def growth_curve(rows: list[list]) -> Callable[[float], float]:
    """Fit the share of the 120-hour engagement a post has at each age.

    Few posts were tracked from their first hours to the end, so the curve chains the growth between
    consecutive observations of the same post: weighted least squares of log growth over log age.

    @param rows: Observations.
    @returns: Function from age in hours to a share between 0 and 1.
    """

    history = collections.defaultdict(list)
    for post, published, collected, *counts, _target, _surface in rows:
        if published and None not in counts:
            history[post].append((hours(collected) - hours(published), sum(counts)))
    logs = [math.log(knot) for knot in KNOTS]
    overlaps, growths, weights = [], [], []
    for observations in history.values():
        observations.sort()
        for (age, before), (later, after) in zip(observations, observations[1:], strict=False):
            # Tiny counts and drops of over 20% are noise; ages outside the knots cannot be placed.
            if age < 0.5 or later > 120 or later - age < 0.5 or before < 10 or after < before * 0.8:
                continue
            low, high = math.log(age), math.log(later)
            overlaps.append([max(0.0, min(high, right) - max(low, left)) / (right - left) for left, right in zip(logs, logs[1:], strict=False)])
            growths.append(math.log(max(after, before) / before))
            weights.append(after ** 0.25)
    weight = np.array(weights)
    slopes = np.linalg.lstsq(np.array(overlaps) * weight[:, None], np.array(growths) * weight, rcond=None)[0].clip(0)
    total = np.concatenate([[0.0], np.cumsum(slopes)])
    shares = np.exp(total - total[-1])
    print(f"growth curve from {len(growths)} pairs:", ", ".join(f"{knot:g}h {share:.0%}" for knot, share in zip(KNOTS, shares, strict=True)))

    def share_at(age: float) -> float:
        """Interpolate the fitted share over log age."""

        return float(shares[0] * max(age, 0.02) / KNOTS[0]) if age <= KNOTS[0] else float(np.interp(math.log(age), logs, shares))

    return share_at


def server_interval(rate: float, visible: int) -> float:
    """Return the queue's hours between visits (queue_policy.go, dev on 2026-12-26)."""

    return 6 if rate >= 40 else 12 if rate >= 20 else 24


def fitted_interval(rate: float, visible: int) -> float:
    """Return hours until 80% of the visible posts were replaced, between 3 and 24."""

    return min(24.0, max(3.0, 24 * visible * 0.8 / rate)) if rate else 24.0


def simulate(rows: list[list], share_at: Callable[[float], float], visible: int, per_day: int, interval: Callable[[float, int], float]) -> str:
    """Replay one policy and describe its result.

    @param rows: Observations of seed posts.
    @param share_at: Growth curve.
    @param visible: Newest posts one visit shows.
    @param per_day: Daily refresh budget.
    @param interval: Hours between visits from posts per day and visible posts.
    @returns: One result line.
    """

    start, end = hours(START), hours(END)
    posts, final, feeds = {}, collections.defaultdict(float), collections.defaultdict(list)
    for post, published, collected, *counts, target, surface in rows:
        if surface in {"page_timeline", "group_feed"} and published and target:
            posts[post] = (target, hours(published))
            if None not in counts:
                final[post] = max(final[post], sum(counts) / max(share_at(hours(collected) - hours(published)), 0.05))
    for post, (target, published) in posts.items():
        if start - 72 <= published < end + 24:
            feeds[target].append((published, post))
    generator, visits = random.Random(1), []  # noqa: S311
    for target, feed in feeds.items():
        feed.sort()
        every = interval(sum(start <= published < end for published, _ in feed) / 4, visible)
        at = start - 48 + generator.random() * every
        while at < end + 48:
            visits.append((at, target))
            at += every
    visits.sort()
    last_age: dict[str, float] = {}
    ledger = RefreshLedger(Path(tempfile.mkdtemp()) / "ledger.json", per_day, 5)
    opened = 0

    def look(post: str, at: float) -> dict:
        """Observe a post and return the event fields the ledger reads."""

        target, published = posts[post]
        last_age[post] = at - published
        return {"external_id": post, "url": f"https://www.facebook.com/page/posts/{post}/", "published_at": moment(published).isoformat(),
                "collected_at": moment(at).isoformat(), "discovery": {"target": target},
                "metrics": {"likes": round(final[post] * share_at(at - published)), "comments": 0, "shares": 0}}

    for index in range(0, len(visits), BATCH):
        events = []
        for at, target in visits[index:index + BATCH]:
            newest = bisect.bisect_right([published for published, _ in feeds[target]], at)
            events += [look(post, at) for _, post in feeds[target][max(0, newest - visible):newest]]
        for post in ledger.due(moment(at), {event["external_id"] for event in events}):
            ledger.opened(post, moment(at))
            events.append(look(post.external_id, at))
            opened += start <= at < end
        ledger.record(events, moment(at))
    published_posts = [post for feed in feeds.values() for published, post in feed if start <= published < end]

    def known(chosen: list[str]) -> float:
        """Return the share of the final engagement known at the last look, over the seen posts."""

        seen = [post for post in chosen if post in last_age]
        return sum(final[post] * share_at(last_age[post]) for post in seen) / max(1, sum(final[post] for post in seen))

    top = sorted(published_posts, key=lambda post: -final[post])[:len(published_posts) // 20]
    return (f"| {visible} | {interval.__name__} | {sum(start <= at < end for at, _ in visits) / 4:.0f} | {opened / 4:.0f} | "
            f"{sum(post in last_age for post in published_posts) / len(published_posts):.0%} | {known(published_posts):.0%} | {known(top):.0%} |")


def main() -> None:
    """Fit the curve and print one table row per policy."""

    rows = [json.loads(line) for line in Path(sys.argv[1]).read_text(encoding="utf-8").splitlines() if line.startswith("[")]
    share_at = growth_curve(rows)
    print("| Visible posts | Interval | Visits/day | Reopened/day | Posts seen | Final engagement known, seen posts | Same, top 5% posts |")
    print("|---:|---|---:|---:|---:|---:|---:|")
    for visible in (7, 9):
        for interval in (server_interval, fitted_interval):
            for per_day in (0, 20, 50):
                print(simulate(rows, share_at, visible, per_day, interval))


if __name__ == "__main__":
    main()
