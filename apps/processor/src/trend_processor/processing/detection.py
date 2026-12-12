"""Trend detection: is a topic drawing unusual attention at T? (docs/v0.3.0-plan.md section 3.5).

A topic's count in the current window is compared with the same window slot on the previous
`baseline_days` days, so the daily rhythm of posting does not look like growth. The surprise is a
Poisson z-score, `(n - E) / sqrt(E + 1)`: counts of independent posts vary by about the square root
of their mean, so a large topic has to rise more than a small one to count as unusual.

Detection is a pure function of the topic's members at T. It keeps no episode state; opening,
advancing and ending trend episodes belongs to the lifecycle.
"""

from __future__ import annotations

import math
import statistics
from collections import Counter
from collections.abc import Mapping, Sequence
from dataclasses import dataclass, field
from datetime import datetime, timedelta

from trend_processor.processing.signals import (
    Member,
    channel_diversity,
    is_observable,
    window_index,
)
from trend_processor.worker.schemas import DetectionParameters

TRUE, FALSE, UNKNOWN = "TRUE", "FALSE", "UNKNOWN"
# LLM topic scopes: ongoing subjects (GENERAL) vs specific events (EVENT).
GENERAL_SCOPE = "GENERAL"
EVENT_SCOPE = "EVENT"


@dataclass(frozen=True)
class Detection:
    """Outcome of trend detection for one topic at T.

    Attributes:
        decision: TRUE (unusual attention), FALSE, or UNKNOWN (not enough baseline data to tell).
        z: Poisson z-score of the current count against the expected count, or None.
        items: Documents of the topic in the current window.
        expected: Expected current count from the seasonal baseline, or None.
        baseline_windows: Counts in the same slot 1..baseline_days days earlier (None when insufficient).
        channels: Distinct known channels in the current window.
        spread: Gini-Simpson channel diversity of the current window, or None.
        gates: Gate name to TRUE, FALSE or UNKNOWN.
        reasons: Codes explaining the decision.
        window_hours: Length of the window this detection counted.
        sources_count: Distinct platforms represented in the current window.
        dominant_source_share: Share of posts from the largest platform in the current window, or None.
    """

    decision: str
    z: float | None
    items: int
    expected: float | None
    baseline_windows: list[int | None]
    channels: int
    spread: float | None
    gates: dict[str, str]
    reasons: list[str] = field(default_factory=list)
    window_hours: int = 6
    sources_count: int = 0
    dominant_source_share: float | None = None

    def to_document(self) -> dict:
        """Return the MongoDB / JSON form stored on topic and trend observations."""

        return {"decision": self.decision, "z": self.z, "items": self.items, "expected": self.expected,
                "baseline_windows": self.baseline_windows, "channels": self.channels, "spread": self.spread,
                "gates": self.gates, "reasons": self.reasons, "window_hours": self.window_hours,
                "sources_count": self.sources_count, "dominant_source_share": self.dominant_source_share}


def seasonal_indexes(window_hours: int, days: int) -> list[int]:
    """Return the window indexes of the same slot on each of the previous days.

    Args:
        window_hours: Window length; must divide 24.
        days: Number of previous days.

    Returns:
        Window index 1 day back, 2 days back, and so on.
    """

    per_day = 24 // window_hours
    return [day * per_day for day in range(1, days + 1)]


def window_counts(published: Sequence[datetime], evaluated_at: datetime, window: timedelta, indexes: Sequence[int]) -> list[int]:
    """Count publication times falling in each requested window.

    Args:
        published: Publication times.
        evaluated_at: Evaluation time T.
        window: Window length.
        indexes: Window indexes to count (0 is the current window).

    Returns:
        One count per requested index, in the same order.
    """

    wanted = {index: position for position, index in enumerate(indexes)}
    counts = [0] * len(indexes)
    for moment in published:
        index = window_index(moment, evaluated_at, window)
        if index in wanted:
            counts[wanted[index]] += 1
    return counts


def expected_count(baseline: Sequence[int], totals: Sequence[int] | None, mode: str, *, min_total: int = 1) -> float | None:
    """Expected current count from the seasonal baseline.

    "count" takes the median of the baseline counts. "share" takes the median of the topic's share of
    all collected documents in each baseline window and scales it by the current total, so a
    collection-wide rise or fall moves the expectation with it.

    Args:
        baseline: Topic counts in the baseline windows (all observable).
        totals: Collected documents per window, current first then the baseline windows; required for "share".
        mode: "count" or "share".
        min_total: Minimum total collected documents required in each baseline window for "share".

    Returns:
        Expected count, or None when a "share" total is missing or below `min_total`.
    """

    if mode == "count":
        return float(statistics.median(baseline))
    if totals is None or any(total < min_total for total in totals[1:]):
        return None
    # The median ignores one unusual day, e.g. a topic that was already trending yesterday.
    share = statistics.median(count / total for count, total in zip(baseline, totals[1:], strict=True))
    return share * totals[0]


def detect(
    members: Sequence[Member],
    *,
    evaluated_at: datetime,
    window_hours: int,
    params: DetectionParameters,
    coverage_start: datetime | None = None,
    totals: Sequence[int] | None = None,
    flagged: bool | None = None,
    scope: str | None = None,
) -> Detection:
    """Decide whether a topic draws unusual attention at T.

    Baseline observability is governed by actual published-post volume (`totals`) in each seasonal
    slot (`>= params.min_baseline_total`), so an initial backfill crawl with sufficient posts across
    the preceding days can detect trends immediately. When `totals` is omitted in "count" mode,
    `coverage_start` is used as a fallback.

    Args:
        members: Documents of the topic in this run.
        evaluated_at: Evaluation time T.
        window_hours: Window length; must divide 24.
        params: Detection parameters.
        coverage_start: Optional fallback collection start used only when `totals` is None in "count" mode.
        totals: Collected documents (all topics and outliers) in the current window then in each
            seasonal baseline window; required when `params.baseline_mode` is "share".
        flagged: Whether the LLM flagged the topic as incoherent; None when it was not analyzed.
        scope: LLM topic scope (`EVENT`, `GENERAL`, ...); None when it was not analyzed. A
            `GENERAL` topic is blocked or needs a higher z depending on `params.general_scope`.

    Returns:
        The detection. Missing or thin baseline data gives UNKNOWN, never FALSE.
    """

    window = timedelta(hours=window_hours)
    indexes = seasonal_indexes(window_hours, params.baseline_days)
    counts = window_counts([member.published_at for member in members], evaluated_at, window, [0, *indexes])
    items, history = counts[0], counts[1:]
    observable, coverage_reason = _baseline_coverage(indexes, evaluated_at, window, params, coverage_start, totals)
    baseline_windows: list[int | None] = [count if seen else None for count, seen in zip(history, observable, strict=True)]
    current = [member for member in members if window_index(member.published_at, evaluated_at, window) == 0]
    per_channel = Counter(member.channel for member in current if member.channel is not None)
    channels, unknown_channel_items = len(per_channel), sum(1 for member in current if member.channel is None)
    spread = channel_diversity(per_channel)
    per_source = Counter(member.source for member in current if member.source)
    sources_count = len(per_source)
    total_sourced = sum(per_source.values())
    dominant_source_share = round(max(per_source.values()) / total_sourced, 4) if total_sourced else None
    single_source = sources_count <= 1 or (
        dominant_source_share is not None and dominant_source_share >= params.single_source_dominance
    )
    news_items = per_source.get("news", 0)
    social_items = total_sourced - news_items
    news_share = (news_items / total_sourced) if total_sourced else 0.0
    # Soft social resonance gate for news-dominated topics (ADR-0055): dampens syndicated press-release spikes.
    news_lacks_social = (
        params.news_dominant_z_bonus > 0
        and total_sourced > 0
        and news_share >= params.news_dominant_share
        and social_items < params.news_dominant_min_social_items
    )

    expected = (expected_count(history, totals, params.baseline_mode, min_total=params.min_baseline_total)
                if all(observable) else None)
    z = None if expected is None else (items - expected) / math.sqrt(expected + 1)
    # Ongoing subjects swing past the usual z threshold on ordinary volume changes, so "raise" asks more of them.
    general = scope == GENERAL_SCOPE
    base_threshold = (max(params.z_threshold, params.general_z_threshold)
                      if general and params.general_scope == "raise" else params.z_threshold)
    single_source_threshold = base_threshold + (params.single_source_z_bonus if single_source else 0.0)
    threshold = single_source_threshold + (params.news_dominant_z_bonus if news_lacks_social else 0.0)
    required_channels = max(params.min_channels, params.single_source_min_channels) if single_source else params.min_channels

    gates = {
        "coverage": TRUE if expected is not None else UNKNOWN,
        "volume": TRUE if items >= params.min_items else FALSE,
        "channels": channel_gate(channels, unknown_channel_items, required_channels),
        "coherent": FALSE if flagged else TRUE,
        "scope": FALSE if general and params.general_scope == "block" else TRUE,
    }
    reasons = gate_reasons(gates, coverage_reason)
    if FALSE in gates.values():
        decision = FALSE
    elif UNKNOWN in gates.values():
        decision = UNKNOWN
    elif z is not None and z >= threshold:
        decision, reasons = TRUE, ["ABOVE_THRESHOLD"]
    elif z is not None and z >= single_source_threshold and news_lacks_social:
        decision, reasons = FALSE, ["BELOW_NEWS_SOCIAL_THRESHOLD"]
    elif z is not None and z >= base_threshold and single_source and params.single_source_z_bonus > 0:
        decision, reasons = FALSE, ["BELOW_SINGLE_SOURCE_THRESHOLD"]
    elif z is not None and z >= params.z_threshold:
        decision, reasons = FALSE, ["BELOW_GENERAL_THRESHOLD"]
    else:
        decision, reasons = FALSE, ["BELOW_THRESHOLD"]
    return Detection(decision=decision, z=z, items=items, expected=expected, baseline_windows=baseline_windows,
                     channels=channels, spread=spread, gates=gates, reasons=reasons, window_hours=window_hours,
                     sources_count=sources_count, dominant_source_share=dominant_source_share)


def _baseline_coverage(
    indexes: Sequence[int],
    evaluated_at: datetime,
    window: timedelta,
    params: DetectionParameters,
    coverage_start: datetime | None,
    totals: Sequence[int] | None,
) -> tuple[list[bool], str | None]:
    """Check whether every seasonal baseline window has enough published documents to trust."""

    if totals is not None:
        baseline_totals = list(totals[1:])
        observable = [total >= params.min_baseline_total for total in baseline_totals]
        if all(observable):
            return observable, None
        return observable, "BASELINE_UNOBSERVED" if any(total <= 0 for total in baseline_totals) else "BASELINE_THIN"
    if params.baseline_mode == "share":
        return [False] * len(indexes), "BASELINE_UNOBSERVED"
    if coverage_start is not None:
        observable = [is_observable(index, evaluated_at, window, coverage_start) for index in indexes]
        return observable, None if all(observable) else "BASELINE_UNOBSERVED"
    return [True] * len(indexes), None


def window_totals(published: Sequence[datetime], evaluated_at: datetime, window_hours: int, baseline_days: int) -> list[int]:
    """Collected documents in the current window then in each seasonal baseline window (input of "share" mode).

    Args:
        published: Publication times of every document selected at T, all topics and outliers.
        evaluated_at: Evaluation time T.
        window_hours: Window length; must divide 24.
        baseline_days: Days of seasonal baseline.

    Returns:
        Counts for windows `[0, 1 day back, 2 days back, ...]`.
    """

    return window_counts(published, evaluated_at, timedelta(hours=window_hours), [0, *seasonal_indexes(window_hours, baseline_days)])


def detect_windows(
    members: Sequence[Member],
    *,
    evaluated_at: datetime,
    trend_window_hours: int,
    params: DetectionParameters,
    coverage_start: datetime | None = None,
    totals: Mapping[int, Sequence[int]] | None = None,
    flagged: bool | None = None,
    scope: str | None = None,
) -> Detection:
    """Detect over every configured window length and combine: any window that detects wins.

    A short window catches sudden bursts early; a 24-hour window catches subjects that heat up
    slowly over days, whose single 6-hour windows never stand out. The evaluation still runs at
    the trend-window cadence; only the counting span changes.

    Args:
        members: Documents of the topic in this run.
        evaluated_at: Evaluation time T.
        trend_window_hours: The run's trend window, used when `params.windows_hours` is empty.
        params: Detection parameters.
        coverage_start: Optional fallback collection start used only when `totals` is None in "count" mode.
        totals: Output of `window_totals` per window length; required for "share" mode.
        flagged: LLM incoherence flag, or None when not analyzed.
        scope: LLM topic scope, or None when not analyzed.

    Returns:
        The detecting window with the highest z when any detects; otherwise the first undecided
        window, or the first window's detection.
    """

    results = [detect(members, evaluated_at=evaluated_at, window_hours=hours, params=params, coverage_start=coverage_start,
                      totals=totals.get(hours) if totals is not None else None, flagged=flagged, scope=scope)
               for hours in params.windows_hours or (trend_window_hours,)]
    detected = [result for result in results if result.decision == TRUE]
    if detected:
        return max(detected, key=lambda result: result.z or 0.0)
    fallback = next((result for result in results if result.decision == UNKNOWN), results[0])
    sustained = _sustained_event_detection(members, evaluated_at=evaluated_at, params=params, flagged=flagged, scope=scope,
                                           reference=fallback)
    return sustained or fallback


def _sustained_event_detection(
    members: Sequence[Member],
    *,
    evaluated_at: datetime,
    params: DetectionParameters,
    flagged: bool | None,
    scope: str | None,
    reference: Detection,
) -> Detection | None:
    """Open a large, wide-spreading LLM-confirmed EVENT whose multi-day heat inflated its seasonal baseline.

    Args:
        members: Documents of the topic in this run.
        evaluated_at: Evaluation time T.
        params: Detection parameters with sustained-event thresholds.
        flagged: LLM incoherence flag; incoherent topics never open.
        scope: LLM topic scope; must be `EVENT`.
        reference: Seasonal detection result whose baseline fields are preserved for transparency.

    Returns:
        A `TRUE` Detection with reason `SUSTAINED_EVENT` when thresholds are met, else None.
    """

    if scope != EVENT_SCOPE or flagged:
        return None
    window_24h = timedelta(hours=24)
    recent = [member for member in members if window_index(member.published_at, evaluated_at, window_24h) == 0]
    items_24h = len(recent)
    if items_24h < params.sustained_event_min_items_24h:
        return None
    per_channel = Counter(member.channel for member in recent if member.channel is not None)
    channels_24h = len(per_channel)
    per_source = Counter(member.source for member in recent if member.source)
    sources_count = len(per_source)
    dominant_source_share = round(max(per_source.values()) / sum(per_source.values()), 4) if per_source else None
    single_source = sources_count <= 1 or (
        dominant_source_share is not None and dominant_source_share >= params.single_source_dominance
    )
    required_channels = (
        max(params.sustained_event_min_channels_24h, params.single_source_min_channels * 2)
        if single_source and params.single_source_min_channels > 0
        else params.sustained_event_min_channels_24h
    )
    if channels_24h < required_channels:
        return None
    gates = {"coverage": TRUE, "volume": TRUE, "channels": TRUE, "coherent": TRUE, "scope": TRUE}
    return Detection(
        decision=TRUE,
        z=reference.z,
        items=items_24h,
        expected=reference.expected,
        baseline_windows=reference.baseline_windows,
        channels=channels_24h,
        spread=channel_diversity(per_channel),
        gates=gates,
        reasons=["SUSTAINED_EVENT"],
        window_hours=24,
        sources_count=sources_count,
        dominant_source_share=dominant_source_share,
    )


def channel_gate(channels: int, unknown_channel_items: int, minimum: int) -> str:
    """Three-valued check that enough independent channels post in the current window.

    Args:
        channels: Distinct known channels.
        unknown_channel_items: Documents whose channel is unknown; each might be one more channel.
        minimum: Required channels.

    Returns:
        TRUE, FALSE, or UNKNOWN when only the unknown authors could reach the minimum.
    """

    if channels >= minimum:
        return TRUE
    return UNKNOWN if channels + unknown_channel_items >= minimum else FALSE


def gate_reasons(gates: dict[str, str], coverage_reason: str | None) -> list[str]:
    """Explain failed or undecided gates with stable codes."""

    codes = {"volume": "TOO_FEW_ITEMS", "channels": "TOO_FEW_CHANNELS", "coherent": "FLAGGED_INCOHERENT", "scope": "GENERAL_SCOPE"}
    reasons = [codes[name] for name, value in gates.items() if value == FALSE and name in codes]
    if gates["coverage"] == UNKNOWN:
        reasons.append(coverage_reason or "BASELINE_UNOBSERVED")
    if gates["channels"] == UNKNOWN:
        reasons.append("CHANNELS_UNKNOWN")
    return reasons
