"""Activity signals and the provisional TrendScore of docs/trend.md section 12.

Windows are half-open intervals ending at the evaluation time T: window k covers
`(T - (k + 1) * W, T - k * W]` and items fall into windows by `published_at`.
A window is observable only if collection had already started at its beginning; counts of
unobservable windows are unknown (None), never zero.
"""

from __future__ import annotations

import math
from collections import Counter
from collections.abc import Collection, Mapping, Sequence
from dataclasses import dataclass, field, replace
from datetime import datetime, timedelta

from trend_processor.worker.schemas import ProcessingParameters


@dataclass(frozen=True)
class Member:
    """One clustered document as seen by signal computation.

    Attributes:
        published_at: Publication time; places the document in a window.
        source: Platform.
        channel: Channel key, or None when the author is unknown.
        interactions: Likes, comments, shares, reposts, quotes and saves of the latest observation; None when the
            source reports none (News).
        document_id: Document ID, used to pick trend evidence; None where the caller does not need it.
        views: View count of the latest observation; None when the source reports none (News, Threads).
    """

    published_at: datetime
    source: str
    channel: str | None
    interactions: float | None = None
    document_id: str | None = None
    views: int | None = None


@dataclass(frozen=True)
class TopicSignals:
    """Signals of one topic at T.

    Attributes:
        items: `n_t`, documents in the current window.
        previous_items: `n_(t-1)`, or None when the previous window is unobservable.
        baseline: `b_t`, mean count of the previous `baseline_windows` windows, or None.
        channels: `a_t`, distinct known channels in the current window.
        outside_channels: `o_t`, channels in `a_t` outside the seed list.
        unknown_channel_items: Current-window documents without a channel.
        sources: Current-window documents per platform.
        direction: INCREASING, STABLE, FALLING or UNKNOWN versus the previous window.
        window_counts: Count per window, newest first; None for unobservable windows.
        burst, velocity, concentration, spread: `B_t`, `V_t`, `D_t`, `S_t` (None when not computable).
        coverage: `C_t`, platforms with documents in the current window over platforms in the run (plan v0.8 3.5).
        engagement: `E_t`, scaled mean log interactions relative to each source's median (plan v0.8 3.5).
        score: TrendScore 0-100, or None.
        reasons: Why components or the score are missing.
    """

    items: int
    previous_items: int | None
    baseline: float | None
    channels: int
    outside_channels: int
    unknown_channel_items: int
    sources: dict[str, int]
    direction: str
    window_counts: list[int | None]
    burst: float | None = None
    velocity: float | None = None
    concentration: float | None = None
    spread: float | None = None
    coverage: float | None = None
    engagement: float | None = None
    score: float | None = None
    reasons: list[str] = field(default_factory=list)


def window_index(published_at: datetime, evaluated_at: datetime, window: timedelta) -> int | None:
    """Return the window index of a publication time, or None when it is after T.

    Args:
        published_at: Publication time.
        evaluated_at: Evaluation time T.
        window: Window length W.

    Returns:
        0 for `(T - W, T]`, 1 for the window before, and so on.
    """

    delta = evaluated_at - published_at
    if delta < timedelta(0):
        return None
    if delta == timedelta(0):
        return 0
    # Integer microseconds avoid float rounding exactly on window boundaries.
    micros = delta // timedelta(microseconds=1)
    return (micros - 1) // (window // timedelta(microseconds=1))


def is_observable(index: int, evaluated_at: datetime, window: timedelta, coverage_start: datetime) -> bool:
    """Return True when collection covered the whole window.

    Args:
        index: Window index.
        evaluated_at: Evaluation time T.
        window: Window length W.
        coverage_start: Time collection started.

    Returns:
        Whether the window start is at or after the coverage start.
    """

    return coverage_start <= evaluated_at - (index + 1) * window


def clip(value: float, low: float = 0.0, high: float = 1.0) -> float:
    """Clamp a value into `[low, high]`."""

    return min(high, max(low, value))


def channel_diversity(per_channel: Counter[str]) -> float | None:
    """Return the Gini-Simpson diversity of documents over channels.

    Args:
        per_channel: Document count per known channel.

    Returns:
        `1 - sum(share^2)`: 0 when one channel posts everything, near 1 when many channels share evenly;
        None when no document has a known channel.
    """

    known = sum(per_channel.values())
    if not known:
        return None
    return 1 - sum((count / known) ** 2 for count in per_channel.values())


def direction_of(items: int, previous: int | None, change_ratio: float) -> str:
    """Classify the change from the previous window.

    Args:
        items: `n_t`.
        previous: `n_(t-1)`, None when unobservable.
        change_ratio: Ratio `(n+1)/(n_prev+1)` at or above which activity counts as increasing (inverse: falling).

    Returns:
        INCREASING, FALLING, STABLE or UNKNOWN.
    """

    if previous is None:
        return "UNKNOWN"
    if items == 0 and previous == 0:
        # No activity at all must be able to end a trend; "stable at zero" would keep it PEAKED forever.
        return "FALLING"
    ratio = (items + 1) / (previous + 1)
    if ratio >= change_ratio:
        return "INCREASING"
    if ratio <= 1 / change_ratio:
        return "FALLING"
    return "STABLE"


def compute_signals(
    members: Sequence[Member],
    *,
    evaluated_at: datetime,
    params: ProcessingParameters,
    coverage_start: datetime,
    seed_channels: Collection[str],
    active_sources: int | None = None,
    engagement_medians: Mapping[str, float] | None = None,
) -> TopicSignals:
    """Count window activity of one topic and compute B, V, D, S and the TrendScore.

    Args:
        members: Clustered documents of the topic in this run.
        evaluated_at: Evaluation time T.
        params: Run parameters.
        coverage_start: Time collection started; earlier windows are unobservable.
        seed_channels: Channel keys that belong to seed channels.
        active_sources: Platforms with documents in the run; the denominator of coverage.
        engagement_medians: Median interactions per source over the run's members; engagement is relative to them.

    Returns:
        Signals; missing inputs produce None components and reasons, never zeros.
    """

    window = timedelta(hours=params.trend_window_hours)
    total_windows = params.baseline_windows + 1
    counts = [0] * total_windows
    current = [member for member in members if window_index(member.published_at, evaluated_at, window) == 0]
    for member in members:
        index = window_index(member.published_at, evaluated_at, window)
        if index is not None and index < total_windows:
            counts[index] += 1
    window_counts: list[int | None] = [count if is_observable(i, evaluated_at, window, coverage_start) or i == 0 else None
                                       for i, count in enumerate(counts)]
    items, previous = counts[0], window_counts[1]
    history = window_counts[1:]
    baseline = sum(history) / len(history) if all(count is not None for count in history) else None
    per_channel = Counter(member.channel for member in current if member.channel is not None)
    channels = len(per_channel)
    outside = sum(1 for channel in per_channel if channel not in seed_channels)
    signals = TopicSignals(
        items=items, previous_items=previous, baseline=baseline, channels=channels, outside_channels=outside,
        unknown_channel_items=sum(1 for member in current if member.channel is None),
        sources=dict(sorted(Counter(member.source for member in current).items())),
        direction=direction_of(items, previous, params.lifecycle.change_ratio), window_counts=window_counts,
    )
    coverage = len(signals.sources) / active_sources if active_sources else None
    engagement = _engagement(current, engagement_medians or {})
    return _score(replace(signals, coverage=coverage), per_channel, params, engagement)


def episode_signals(
    members: Sequence[Member],
    *,
    episode_start: datetime,
    evaluated_at: datetime,
    params: ProcessingParameters,
    coverage_start: datetime,
    seed_channels: Collection[str],
    active_sources: int | None = None,
    engagement_medians: Mapping[str, float] | None = None,
) -> TopicSignals:
    """Compute the TrendScore of a whole trend episode, from the window that opened it up to T.

    The window score of `compute_signals` falls to 0 as soon as a quiet night empties the latest window, although
    the trend was large; the episode score measures the episode as a whole instead:

    - burst: episode documents against the expected count for the same number of windows, from the mean of the
      `baseline_windows` windows before the episode;
    - velocity: rise from the window before the episode to the episode's busiest window;
    - spread, coverage and engagement: over every episode document.

    An episode of one window equals the window score. An episode longer than the cluster window leaves no room
    for its baseline, so it is clipped to its newest windows (reason EPISODE_CLIPPED).

    Args:
        members: Clustered documents of the topic in this run.
        episode_start: Start of the window that opened the trend (opening time minus W).
        evaluated_at: Evaluation time T.
        params: Run parameters.
        coverage_start: Time collection started; earlier windows are unobservable.
        seed_channels: Channel keys that belong to seed channels.
        active_sources: Platforms with documents in the run; the denominator of coverage.
        engagement_medians: Median interactions per source over the run's members.

    Returns:
        Signals whose `items` and `sources` cover the episode and whose `baseline` is the expected episode count;
        missing inputs produce None components and reasons, never zeros.
    """

    window = timedelta(hours=params.trend_window_hours)
    available = max(1, params.cluster_window_hours // params.trend_window_hours)
    span = window_index(episode_start, evaluated_at, window)
    episode_windows = max(1, (span if span is not None else -1) + 1)
    reasons: list[str] = []
    if episode_windows + params.baseline_windows > available:
        episode_windows = max(1, available - params.baseline_windows)
        reasons.append("EPISODE_CLIPPED")
    counts = [0] * available
    episode: list[Member] = []
    for member in members:
        index = window_index(member.published_at, evaluated_at, window)
        if index is None or index >= available:
            continue
        counts[index] += 1
        if index < episode_windows:
            episode.append(member)
    observable = [is_observable(i, evaluated_at, window, coverage_start) or i == 0 for i in range(available)]
    before = episode_windows
    previous = counts[before] if before < available and observable[before] else None
    history = range(before, before + params.baseline_windows)
    mean = (sum(counts[i] for i in history) / params.baseline_windows
            if params.baseline_windows and all(observable[i] for i in history) else None)
    items = len(episode)
    per_channel = Counter(member.channel for member in episode if member.channel is not None)
    sources = dict(sorted(Counter(member.source for member in episode).items()))
    signals = TopicSignals(
        items=items, previous_items=previous, baseline=None if mean is None else mean * episode_windows,
        channels=len(per_channel), outside_channels=sum(1 for channel in per_channel if channel not in seed_channels),
        unknown_channel_items=sum(1 for member in episode if member.channel is None), sources=sources,
        direction=direction_of(counts[0], counts[1] if observable[1] else None, params.lifecycle.change_ratio),
        window_counts=[counts[i] for i in range(episode_windows)],
        coverage=len(sources) / active_sources if active_sources else None,
    )
    engagement = _engagement(episode, engagement_medians or {})
    scored = _score(signals, per_channel, params, engagement, rise=max(counts[:episode_windows]))
    return replace(scored, reasons=reasons + scored.reasons)


def _engagement(current: Sequence[Member], medians: Mapping[str, float]) -> float | None:
    """Mean of log(1 + interactions / source median) over current-window members with interactions, or None."""

    values = [math.log1p(member.interactions / medians[member.source]) for member in current
              if member.interactions is not None and medians.get(member.source)]
    return sum(values) / len(values) if values else None


def _score(signals: TopicSignals, per_channel: Counter[str], params: ProcessingParameters,
           engagement_raw: float | None = None, rise: int | None = None) -> TopicSignals:
    """Fill B, V, D, S, E and the TrendScore (docs/trend.md sections 12.3-12.5).

    `rise` is the count velocity compares with `previous_items`; None uses `items` (the window score). The
    episode score passes its busiest window.

    With the extended weights (plan v0.8 3.5) coverage and engagement join the weighted sum; a component that
    cannot be observed (engagement of News-only topics, coverage without a run total) leaves the sum and the
    weights are renormalized over the rest, so a topic is not punished for what its sources do not report.
    """

    reasons: list[str] = []
    score_params = params.score
    concentration = channel_diversity(per_channel)
    spread: float | None
    if concentration is None and signals.items == 0:
        # Convention of section 12.3: an observed empty window has no dispersion and no spread.
        concentration = 0.0
    elif concentration is None:
        reasons.append("CHANNELS_UNKNOWN")
    if not score_params.complete:
        reasons.append("SCORE_PARAMETERS_UNSET")
        return _with(signals, concentration=concentration, reasons=reasons)
    if concentration is None:
        spread = None
    elif signals.channels == 0:
        spread = 0.0
    else:
        spread = concentration * (score_params.rho + (1 - score_params.rho) * signals.outside_channels / signals.channels)
    scale = min(1.0, signals.items / score_params.n_star)
    burst = velocity = None
    if signals.baseline is None:
        reasons.append("BASELINE_UNAVAILABLE")
    else:
        burst = scale * clip(max(0.0, math.log((signals.items + 1) / (signals.baseline + 1))) / score_params.k_b)
    if signals.previous_items is None:
        reasons.append("PREVIOUS_WINDOW_UNAVAILABLE")
    else:
        peak = signals.items if rise is None else rise
        velocity = scale * clip(max(0.0, math.log((peak + 1) / (signals.previous_items + 1))) / score_params.k_v)
    score = engagement = None
    if score_params.extended and engagement_raw is not None:
        engagement = scale * clip(engagement_raw / score_params.k_e)
    if burst is not None and velocity is not None and spread is not None:
        total = score_params.w_b * burst + score_params.w_v * velocity + score_params.w_s * spread
        weights = score_params.w_b + score_params.w_v + score_params.w_s
        if score_params.extended:
            for weight, value in ((score_params.w_c, signals.coverage), (score_params.w_e, engagement)):
                if value is not None:
                    total, weights = total + weight * value, weights + weight
        score = 100 * total / weights if weights else None
    return _with(signals, burst=burst, velocity=velocity, concentration=concentration, spread=spread, engagement=engagement,
                 score=score, reasons=reasons)


def _with(signals: TopicSignals, **changes: object) -> TopicSignals:
    """Return a copy of frozen signals with some fields replaced."""

    return replace(signals, **changes)


def share_between(member_times: Sequence[datetime], all_times: Sequence[datetime], start: datetime, end: datetime) -> float:
    """Return the topic's share of collected documents published in `(start, end]` (lifecycle v2, ADR-0019).

    Args:
        member_times: Publication times of the topic's documents.
        all_times: Publication times of every document selected at T (all topics and outliers).
        start: Exclusive start of the period.
        end: Inclusive end of the period.

    Returns:
        Topic documents / all documents in the period, 0 when nothing was collected.
    """

    total = sum(1 for moment in all_times if start < moment <= end)
    if not total:
        return 0.0
    return sum(1 for moment in member_times if start < moment <= end) / total


def lifecycle_shares(member_times: Sequence[datetime], all_times: Sequence[datetime], evaluated_at: datetime,
                     baseline_days: int = 3) -> tuple[float, float]:
    """Return the topic's share over the last 24 hours and over the `baseline_days` days before them.

    The 24-hour period cancels the daily cycle that moves 6-hour counts; shares cancel changes in how much is
    collected overall. The second value is the pre-trend share frozen when a trend opens.

    Args:
        member_times: Publication times of the topic's documents.
        all_times: Publication times of every document selected at T.
        evaluated_at: Evaluation time T.
        baseline_days: Days before the last 24 hours for the pre-trend share.

    Returns:
        (share over `(T - 24h, T]`, share over `(T - 24h - baseline_days, T - 24h]`).
    """

    day = timedelta(days=1)
    return (share_between(member_times, all_times, evaluated_at - day, evaluated_at),
            share_between(member_times, all_times, evaluated_at - day - baseline_days * day, evaluated_at - day))
