"""Pure rules that open, follow and close trends from 24-hour post counts.

DETECT_TRENDS and UPDATE_TRENDS load posts and store results; every decision is made here, so it can be tested at
the exact thresholds and replayed without a database. All counts use publish time and end at evaluation time T.
"""

from __future__ import annotations

from collections import Counter
from collections.abc import Iterable, Mapping, Sequence
from dataclasses import dataclass, field
from datetime import datetime, timedelta

from trend_processor.worker.schemas import TrendParameters

DAY = timedelta(hours=24)
EMERGING, RISING, FALLING, ENDED = "EMERGING", "RISING", "FALLING", "ENDED"
OPEN_STATUSES = frozenset({EMERGING, RISING, FALLING})

# Why a topic did not open a trend; stored as step counters.
FEW_POSTS, FEW_CHANNELS, FEW_SOURCES, NOT_GROWING = "few_posts", "few_channels", "few_sources", "not_growing"
# Big enough, but the latest topic check did not find most of its posts on its matter.
NOT_PASSED = "not_passed"
# Created in this run and alike an older topic: it may be a duplicate, which only the next REVIEW_TOPICS can tell.
NOT_COMPARED = "not_compared"
# Why a trend ended.
COOLED_DOWN, TOPIC_HIDDEN = "COOLED_DOWN", "TOPIC_HIDDEN"
TOPIC_REMOVED, TOPIC_MERGED = "TOPIC_REMOVED", "TOPIC_MERGED"


@dataclass(frozen=True)
class Post:
    """One post of a run, reduced to what the trend rules count.

    Attributes:
        source: Platform of the post.
        channel: Channel or author key; None when unknown (it then counts for no channel).
        published_at: Timezone-aware publish time.
    """

    source: str
    channel: str | None
    published_at: datetime


@dataclass(frozen=True)
class WindowCounts:
    """Posts, distinct channels and posts per source of one 24-hour window."""

    posts: int = 0
    channels: int = 0
    sources: Mapping[str, int] = field(default_factory=dict)


def day_window(evaluated_at: datetime, days_ago: int = 0) -> tuple[datetime, datetime]:
    """Return the half-open-at-start window `(start, end]` that ended `days_ago` days before T."""

    end = evaluated_at - DAY * days_ago
    return end - DAY, end


def count_window(posts: Iterable[Post], evaluated_at: datetime, days_ago: int = 0) -> WindowCounts:
    """Count the posts published in one 24-hour window.

    Args:
        posts: Posts of one topic (or of the whole run).
        evaluated_at: Evaluation time T.
        days_ago: 0 for the latest window, 1 for the one just before it.

    Returns:
        Counts of the window; sources without posts are left out.
    """

    start, end = day_window(evaluated_at, days_ago)
    inside = [post for post in posts if start < post.published_at <= end]
    return WindowCounts(posts=len(inside), channels=len({post.channel for post in inside if post.channel}),
                        sources=dict(sorted(Counter(post.source for post in inside).items())))


def down_sources(run_posts: Sequence[Post], last_success: Mapping[str, datetime] | None, evaluated_at: datetime,
                 params: TrendParameters) -> dict[str, str]:
    """List the sources whose missing posts must not be read as cooling interest.

    A source is down when it had no successful crawl for `outage_after_hours`, or when its 24-hour volume fell under
    `outage_max_volume_ratio` of its mean over the days before. A source silent for `outage_ignore_after_days` counts
    as retired. The volume rule only runs when crawl times were recorded: a run without them is a past evaluation
    or a test dataset, where every source is taken as alive.

    Args:
        run_posts: Every post selected by the run, topic or not.
        last_success: Last successful crawl per source recorded by SEAL_INPUT, or None.
        evaluated_at: Evaluation time T.
        params: Trend rules.

    Returns:
        Reason (`NO_CRAWL` or `LOW_VOLUME`) per source that is down.
    """

    if last_success is None:
        return {}
    down: dict[str, str] = {}
    retired: set[str] = set()
    for source, moment in last_success.items():
        silent = evaluated_at - moment
        if silent > timedelta(days=params.outage_ignore_after_days):
            retired.add(source)
        elif silent > timedelta(hours=params.outage_after_hours):
            down[source] = "NO_CRAWL"
    today = count_window(run_posts, evaluated_at).sources
    before: Counter[str] = Counter()
    for days_ago in range(1, params.outage_baseline_days + 1):
        before.update(count_window(run_posts, evaluated_at, days_ago).sources)
    for source, total in before.items():
        usual = total / params.outage_baseline_days
        if source not in down and source not in retired and today.get(source, 0) < params.outage_max_volume_ratio * usual:
            down[source] = "LOW_VOLUME"
    return dict(sorted(down.items()))


def open_threshold(params: TrendParameters, down: Mapping[str, str]) -> int:
    """Return the posts needed to open a trend, lowered for every source that is down but never under the floor."""

    return max(params.outage_min_open_posts, params.open_min_posts - params.outage_posts_discount * len(down))


def growth(topic_posts: Sequence[Post], run_posts: Sequence[Post], evaluated_at: datetime, baseline_days: int) -> float | None:
    """Compare the topic's 24-hour share of all posts with its mean share over the days before.

    Shares rather than counts, so a day with a heavier crawl does not look like growth.

    Args:
        topic_posts: Posts of the topic.
        run_posts: Every post of the run.
        evaluated_at: Evaluation time T.
        baseline_days: Earlier days averaged.

    Returns:
        Ratio of the shares; None when the topic had no post on the earlier days, which counts as growing.
    """

    def share(days_ago: int) -> float:
        total = count_window(run_posts, evaluated_at, days_ago).posts
        return count_window(topic_posts, evaluated_at, days_ago).posts / total if total else 0.0

    usual = sum(share(days_ago) for days_ago in range(1, baseline_days + 1)) / baseline_days
    # Rounded so a share that grew exactly 1.5 times reaches a threshold of 1.5.
    return round(share(0) / usual, 9) if usual > 0 else None


@dataclass(frozen=True)
class OpenDecision:
    """Whether a topic opens a trend, and why not.

    Attributes:
        opens: True when a trend opens.
        reason: `confirmed` or `growing` when it opens, otherwise the first rule that failed.
        threshold: Posts that were required.
        growth: Share growth, only measured for unconfirmed topics.
    """

    opens: bool
    reason: str
    threshold: int
    growth: float | None = None


def decide_open(topic_posts: Sequence[Post], run_posts: Sequence[Post], evaluated_at: datetime, *, confirmed: bool,
                down: Mapping[str, str], params: TrendParameters, passed: bool = True, compared: bool = True) -> OpenDecision:
    """Decide whether a topic without an open trend starts one.

    Args:
        topic_posts: Posts of the topic in this run.
        run_posts: Every post of the run.
        evaluated_at: Evaluation time T.
        confirmed: Whether the LLM confirmed the topic as one story.
        down: Sources that are down.
        params: Trend rules.
        passed: Whether the topic passed its latest check; True when topics are not checked.
        compared: False for a new topic that looks like an older one and still has to be compared with it.

    Returns:
        The decision.
    """

    today, threshold = count_window(topic_posts, evaluated_at), open_threshold(params, down)
    if today.posts < threshold:
        return OpenDecision(False, FEW_POSTS, threshold)
    if today.channels < params.open_min_channels:
        return OpenDecision(False, FEW_CHANNELS, threshold)
    if len(today.sources) < params.open_min_sources:
        return OpenDecision(False, FEW_SOURCES, threshold)
    if not passed:
        return OpenDecision(False, NOT_PASSED, threshold)
    if not compared:
        return OpenDecision(False, NOT_COMPARED, threshold)
    if confirmed:
        return OpenDecision(True, "confirmed", threshold)
    ratio = growth(topic_posts, run_posts, evaluated_at, params.growth_baseline_days)
    if ratio is not None and ratio < params.unconfirmed_min_growth:
        return OpenDecision(False, NOT_GROWING, threshold, ratio)
    return OpenDecision(True, "growing", threshold, ratio)


@dataclass(frozen=True)
class TrendState:
    """State of a trend after one run; the observation of that run stores it, so a retried run starts from the same one.

    `runs` counts the runs the trend was open in, this one included.
    """

    status: str
    low_streak: int
    peak_posts: int
    peak_at: datetime
    end_reason: str | None = None
    runs: int = 1


def follow_trend(before: TrendState, topic_posts: Sequence[Post], evaluated_at: datetime, *, closed_by: str | None,
                 down: Mapping[str, str], params: TrendParameters) -> TrendState:
    """Move an open trend by one run.

    While a source is down, only the live sources decide the label and the low streak is frozen, so missing posts
    cannot end the trend.

    Args:
        before: State after the previous run.
        topic_posts: Posts of the topic in this run; empty when it had none.
        evaluated_at: Evaluation time T.
        closed_by: End reason when the topic itself was hidden or taken down, otherwise None.
        down: Sources that are down.
        params: Trend rules.

    Returns:
        The new state.
    """

    today = count_window(topic_posts, evaluated_at)
    peak_posts, peak_at = (today.posts, evaluated_at) if today.posts > before.peak_posts else (before.peak_posts, before.peak_at)
    runs = before.runs + 1
    if closed_by:
        return TrendState(ENDED, before.low_streak, peak_posts, peak_at, closed_by, runs)
    if today.posts >= params.close_below_posts:
        low_streak = 0
    else:
        low_streak = before.low_streak if down else before.low_streak + 1
    if low_streak >= params.close_after_runs and not down:
        return TrendState(ENDED, low_streak, peak_posts, peak_at, COOLED_DOWN, runs)
    status = trend_label(before.status, runs, topic_posts, evaluated_at, down=down, params=params)
    return TrendState(status, low_streak, peak_posts, peak_at, runs=runs)


def trend_label(before: str, runs: int, topic_posts: Sequence[Post], evaluated_at: datetime, *, down: Mapping[str, str],
                params: TrendParameters) -> str:
    """Return the label of an open trend: EMERGING in its first runs, then RISING or FALLING.

    A trend that is losing posts is FALLING from its first run on: the wave may have passed before the topic was found.

    Args:
        before: Label after the previous run; EMERGING for a trend that opens now.
        runs: Runs the trend was open in, this one included.
        topic_posts: Posts of the topic in this run.
        evaluated_at: Evaluation time T.
        down: Sources that are down; only the live ones are compared.
        params: Trend rules.

    Returns:
        EMERGING, RISING or FALLING.
    """

    if not down and count_window(topic_posts, evaluated_at).posts < params.close_below_posts:
        # So quiet that the run counts towards closing: 2 posts after an empty day are noise, not a rise.
        return FALLING
    live = [post for post in topic_posts if post.source not in down]
    current, previous = count_window(live, evaluated_at).posts, count_window(live, evaluated_at, 1).posts
    if runs <= params.emerging_runs:
        return FALLING if direction(EMERGING, current, previous, params.direction_min_change) == FALLING else EMERGING
    return direction(RISING if before == EMERGING else before, current, previous, params.direction_min_change)


def direction(label: str, current: int, previous: int, min_change: float) -> str:
    """Return the label after comparing two neighbouring 24-hour counts; a smaller change keeps the old label."""

    # Integer-safe comparison: 44 against 40 is exactly +10% but 40 * 1.1 is slightly above 44 in floating point.
    change = current - previous
    if change > 0 and change >= round(previous * min_change, 9):
        return RISING
    if change < 0 and -change >= round(previous * min_change, 9):
        return FALLING
    return label
