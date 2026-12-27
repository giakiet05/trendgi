"""Replay how trends open, move and close over a stored series when loose posts are counted, capped or dropped.

Every threshold decision is made by the pipeline's own functions. This module only keeps the state between runs that
the pipeline keeps in MongoDB, and decides which posts count. Clusters, matching, take-downs and merges stay as stored.
"""

from __future__ import annotations

from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass, field, replace
from datetime import datetime, timezone

from trend_processor.processing.manual import may_open
from trend_processor.processing.review_rules import (
    KEPT,
    MATTER,
    MERGED,
    MIN_POSTS,
    REMOVED,
    WATCH,
    cleared,
)
from trend_processor.processing.trend_rules import (
    EMERGING,
    ENDED,
    TOPIC_MERGED,
    TOPIC_REMOVED,
    Post,
    TrendState,
    count_window,
    decide_open,
    follow_trend,
)
from trend_processor.steps.detect_trends import new_trend_id
from trend_processor.worker.schemas import TrendParameters

# Returns the `[source, channel, published, loose]` rows of a topic that count, given its exported entry.
Counting = Callable[[Mapping], list[list]]
# How a check is known once loose posts no longer reach the language model.
EXACT, SKIPPED, UNKNOWN = "exact", "skipped", "unknown"
NO_POSTS = {"cluster": 0, "loose": 0, "recent": []}


def count_all(topic: Mapping) -> list[list]:
    """Count every post, as the pipeline does today."""

    return topic["recent"]


def count_clusters(topic: Mapping) -> list[list]:
    """Count only the posts of the topic's clusters (A4)."""

    return [row for row in topic["recent"] if not row[3]]


@dataclass
class Trend:
    """One simulated trend.

    Attributes:
        id: Trend ID, computed as the pipeline does.
        topic_id: Topic it is on now; a merge moves it.
        opened: Position of the run that opened it.
        state: State after the latest run.
        ended: Position of the run that ended it, or None while open.
        reason: Why it ended.
    """

    id: str
    topic_id: str
    opened: int
    state: TrendState
    ended: int | None = None
    reason: str | None = None


@dataclass
class Replay:
    """Result of one simulation.

    Attributes:
        rows: Per run and topic: counts of the 24-hour window and the trend state.
        trends: Every trend opened, in order.
    """

    rows: list[dict[str, dict]] = field(default_factory=list)
    trends: list[Trend] = field(default_factory=list)


def stored_outcomes(runs: Sequence[Mapping]) -> list[dict[str, str]]:
    """Return the outcome of every matter check per run and topic, as stored."""

    return [{check["topic_id"]: check["outcome"] for check in run["checks"] if check["kind"] == MATTER} for run in runs]


def one_story_share(run: Mapping, topic_id: str, min_probability: float) -> float:
    """Return the share of a topic's cluster posts that sit in clusters the language model called one story."""

    own = [cluster for cluster in run["clusters"] if cluster["topic_id"] == topic_id]
    total = sum(cluster["size"] for cluster in own)
    sound = sum(cluster["size"] for cluster in own if (cluster["one_story"] or 0.0) >= min_probability)
    return sound / total if total else 0.0


def check_knowledge(run: Mapping, topic_id: str) -> str:
    """Tell whether the stored answer of a check would also be the answer without loose posts.

    Args:
        run: Exported run.
        topic_id: Topic that was checked.

    Returns:
        `EXACT` when the topic held no loose post, `SKIPPED` when its clusters hold too few posts to be asked about,
        otherwise `UNKNOWN`.
    """

    topic = run["topics"].get(topic_id, NO_POSTS)
    if not topic["loose"]:
        return EXACT
    return SKIPPED if topic["cluster"] < MIN_POSTS else UNKNOWN


def estimated_outcomes(runs: Sequence[Mapping], min_probability: float) -> list[dict[str, str]]:
    """Estimate the outcome of every matter check when it reads only cluster posts.

    Args:
        runs: Exported runs.
        min_probability: Probability an answer of the language model needs to count as sure.

    Returns:
        Outcome per run and topic; a check that would not be made is absent, a take-down always stays.
    """

    result = []
    for run, stored in zip(runs, stored_outcomes(runs), strict=True):
        found = {}
        for topic_id, outcome in stored.items():
            known = check_knowledge(run, topic_id)
            if known == SKIPPED and outcome != REMOVED:
                continue
            if known == UNKNOWN and outcome == WATCH and one_story_share(run, topic_id, min_probability) > 0.5:
                outcome = KEPT
            found[topic_id] = outcome
        result.append(found)
    return result


def simulate(runs: Sequence[Mapping], params: TrendParameters, counting: Counting, outcomes: Sequence[Mapping[str, str]]) -> Replay:
    """Replay DETECT_TRENDS and UPDATE_TRENDS over a series.

    Args:
        runs: Exported runs in order.
        params: Trend rules of the series.
        counting: Chooses the posts that count.
        outcomes: Outcome of the matter checks per run and topic.

    Returns:
        Counts and trends of every run.
    """

    replay = Replay()
    checks: dict[str, dict] = {}
    removed: set[str] = set()
    active: dict[str, Trend] = {}
    for position, run in enumerate(runs):
        moment = datetime.fromtimestamp(run["evaluated_at"], timezone.utc)
        # Matching brings a topic back before the check of the same run decides whether it stays.
        removed -= {cluster["topic_id"] for cluster in run["clusters"] if cluster["topic_id"]}
        for topic_id, outcome in outcomes[position].items():
            checks[topic_id] = {"outcome": outcome}
            if outcome == REMOVED:
                removed.add(topic_id)
        for check in run["checks"]:
            if check["outcome"] == MERGED:
                removed.add(check["other_topic_id"])
                merge_trends(active, check["topic_id"], check["other_topic_id"], position)
        posts = {topic_id: [Post(source, channel, datetime.fromtimestamp(published, timezone.utc)) for source, channel, published, _ in counting(topic)]
                 for topic_id, topic in run["topics"].items()}
        down = run["observations"][0]["down_sources"] if run["observations"] else {}
        rows = {}
        for topic_id in sorted({*posts, *active}):
            own, trend = posts.get(topic_id, []), active.get(topic_id)
            if trend:
                trend.state = follow_trend(trend.state, own, moment, closed_by=TOPIC_REMOVED if topic_id in removed else None, down=down, params=params)
                if trend.state.status == ENDED:
                    trend.ended, trend.reason = position, trend.state.end_reason
                    del active[topic_id]
            elif may_open({"removed": topic_id in removed}, moment):
                # Every topic of both series was confirmed by the language model, so growth is never consulted.
                decision = decide_open(own, (), moment, confirmed=True, down=down, params=params, passed=cleared({"check": checks.get(topic_id)}))
                if decision.opens:
                    trend = Trend(new_trend_id(run["run_id"], topic_id), topic_id, position,
                                  TrendState(EMERGING, 0, count_window(own, moment).posts, moment))
                    active[topic_id] = trend
                    replay.trends.append(trend)
            today, before = count_window(own, moment), count_window(own, moment, 1)
            rows[topic_id] = {"posts_24h": today.posts, "previous_posts_24h": before.posts, "channels_24h": today.channels,
                              "sources_24h": dict(today.sources), "trend_id": trend.id if trend else None,
                              "trend_status": trend.state.status if trend else None, "low_streak": trend.state.low_streak if trend else None}
        replay.rows.append(rows)
    return replay


def merge_trends(active: dict[str, Trend], keep: str, drop: str, position: int) -> None:
    """Move or end the open trends of two merged topics: the oldest one survives on the surviving topic.

    Args:
        active: Open trend per topic, changed in place.
        keep: Surviving topic.
        drop: Topic that disappears.
        position: Run that merges them.
    """

    found = sorted((active.pop(topic_id) for topic_id in (keep, drop) if topic_id in active), key=lambda trend: (trend.opened, trend.id))
    if not found:
        return
    survivor, *others = found
    survivor.topic_id = keep
    active[keep] = survivor
    for trend in others:
        trend.ended, trend.reason = position, TOPIC_MERGED
        trend.state = replace(trend.state, status=ENDED, end_reason=TOPIC_MERGED)


def count_flips(outcomes: Sequence[Mapping[str, str]]) -> dict[str, int]:
    """Count per topic how often two checks in a row disagree between passed and watched."""

    flips: dict[str, int] = {}
    last: dict[str, str] = {}
    for run in outcomes:
        for topic_id, outcome in run.items():
            flips[topic_id] = flips.get(topic_id, 0) + ({last.get(topic_id), outcome} == {KEPT, WATCH})
            last[topic_id] = outcome
    return flips


def flip_bounds(sequence: Sequence[str | None]) -> tuple[int, int]:
    """Return the fewest and most flips of one topic when unknown checks may be passed or watched.

    Args:
        sequence: Outcomes in order; None for an unknown one.

    Returns:
        Lowest and highest number of flips.
    """

    best = {None: (0, 0)}
    for outcome in sequence:
        step = {}
        for option in ((KEPT, WATCH) if outcome is None else (outcome,)):
            costs = [(low + ({before, option} == {KEPT, WATCH}), high + ({before, option} == {KEPT, WATCH})) for before, (low, high) in best.items()]
            step[option] = (min(low for low, _ in costs), max(high for _, high in costs))
        best = step
    return min(low for low, _ in best.values()), max(high for _, high in best.values())


def compare_trends(base: Sequence[Trend], other: Sequence[Trend], merged: Mapping[str, str], runs: int) -> tuple[list[dict], list[Trend]]:
    """Find what became of every trend of the current rules.

    A trend matches the trends of the same story that open after the story's previous trend ended and before its next
    one opened.

    Args:
        base: Trends under the current rules.
        other: Trends of the variant.
        merged: Surviving topic per merged topic.
        runs: Number of runs; a trend still open at the end counts as ending here.

    Returns:
        One row per base trend, and the trends of the variant that match none.
    """

    def story(trend: Trend) -> str:
        """Return the topic a trend's story ended up on; one that ended by merging is only compared with itself."""

        topic_id = trend.topic_id
        if trend.reason == TOPIC_MERGED:
            return topic_id
        while topic_id in merged:
            topic_id = merged[topic_id]
        return topic_id

    rows, matched = [], set()
    for trend in base:
        own = sorted((entry for entry in base if story(entry) == story(trend)), key=lambda entry: entry.opened)
        earlier = [entry for entry in own if entry.opened < trend.opened]
        later = [entry for entry in own if entry.opened > trend.opened]
        since = earlier[-1].ended if earlier and earlier[-1].ended is not None else -1
        until = later[0].opened if later else runs
        found = [entry for entry in other if story(entry) == story(trend) and since < entry.opened < until]
        matched |= {entry.id for entry in found}
        end = runs if trend.ended is None else trend.ended
        last = max((runs if entry.ended is None else entry.ended for entry in found), default=None)
        rows.append({"trend_id": trend.id, "topic_id": trend.topic_id, "opened": trend.opened, "ended": trend.ended, "end_reason": trend.reason,
                     "lost": not found, "delay": found[0].opened - trend.opened if found else None,
                     "early": end - last if found else None, "pieces": len(found), "variant_opened": [entry.opened for entry in found],
                     "variant_ended": [entry.ended for entry in found]})
    return rows, [entry for entry in other if entry.id not in matched]


def measure_jumps(base: Replay, other: Replay, min_factor: float = 2.0, min_change: int = 20) -> dict:
    """Measure how much the 24-hour count changes between neighbouring runs while a trend of the current rules is open.

    Args:
        base: Replay of the current rules, which decides the pairs of runs looked at.
        other: Replay whose counts are measured.
        min_factor: Growth or fall that counts as a large jump.
        min_change: Posts a large jump must also differ by.

    Returns:
        Pairs of runs, large jumps, median relative change, and large jumps per topic.
    """

    changes, large = [], {}
    pairs = 0
    for position in range(1, len(base.rows)):
        for topic_id, row in base.rows[position].items():
            before = base.rows[position - 1].get(topic_id)
            if not before or not row["trend_id"] or before["trend_id"] != row["trend_id"] or ENDED in (before["trend_status"], row["trend_status"]):
                continue
            pairs += 1
            old = other.rows[position - 1].get(topic_id, {}).get("posts_24h", 0)
            new = other.rows[position].get(topic_id, {}).get("posts_24h", 0)
            low, high = sorted((old, new))
            if high:
                changes.append((high - low) / high)
            if high - low >= min_change and high >= min_factor * low:
                large[topic_id] = large.get(topic_id, 0) + 1
    changes.sort()
    middle = len(changes) // 2
    median = None if not changes else changes[middle] if len(changes) % 2 else (changes[middle - 1] + changes[middle]) / 2
    return {"pairs": pairs, "large": sum(large.values()), "median_change": None if median is None else round(median, 4), "large_per_topic": large}
