"""Three-valued conditions, topic status and trend lifecycle of docs/trend.md sections 6-9.

UNKNOWN is never turned into FALSE: missing coverage keeps a trend in its current status.
"""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass

from trend_processor.processing.signals import TopicSignals
from trend_processor.worker.schemas import LifecycleParameters

TRUE, FALSE, UNKNOWN = "TRUE", "FALSE", "UNKNOWN"
OPEN_TREND_STATUSES = frozenset({"CANDIDATE", "RISING", "PEAKED", "FALLING"})
CLOSED_TREND_STATUSES = frozenset({"ENDED", "DISMISSED"})


@dataclass(frozen=True)
class TopicEvaluation:
    """Outcome of Evaluate Topic for one observation.

    Attributes:
        status: INSUFFICIENT_DATA, LOW_POTENTIAL, STABLE_TOPIC or POTENTIAL_TOPIC.
        conditions: Condition name to TRUE, FALSE or UNKNOWN.
        reasons: Evidence codes explaining the status.
    """

    status: str
    conditions: dict[str, str]
    reasons: list[str]


def _flag(value: bool) -> str:
    """Map a boolean to TRUE or FALSE."""

    return TRUE if value else FALSE


def topic_conditions(signals: TopicSignals, params: LifecycleParameters) -> dict[str, str]:
    """Evaluate the topic-level conditions.

    Args:
        signals: Topic signals at T.
        params: Lifecycle thresholds.

    Returns:
        Conditions keyed by their docs/trend.md names.
    """

    if signals.previous_items is None:
        enough = UNKNOWN
    else:
        enough = _flag(signals.items + signals.previous_items >= params.min_items_enough_data)
    if signals.channels:
        outside = _flag(signals.outside_channels > 0)
    else:
        outside = UNKNOWN if signals.items else FALSE
    if signals.channels >= params.min_channels_spread:
        spread = TRUE
    elif signals.channels + signals.unknown_channel_items >= params.min_channels_spread:
        # Documents without a known author might come from further independent channels.
        spread = UNKNOWN
    else:
        spread = FALSE
    direction = signals.direction
    return {
        "enough_data": enough,
        "relevant_posts_found": _flag(signals.items > 0),
        "outside_seed_interest": outside,
        "independent_spread": spread,
        "activity_increasing": UNKNOWN if direction == "UNKNOWN" else _flag(direction == "INCREASING"),
        "activity_falling": UNKNOWN if direction == "UNKNOWN" else _flag(direction == "FALLING"),
    }


def evaluate_topic(signals: TopicSignals, params: LifecycleParameters, previous_directions: Sequence[str]) -> TopicEvaluation:
    """Classify a topic following flowchart 1 of docs/trend.md.

    Args:
        signals: Topic signals at T.
        params: Lifecycle thresholds.
        previous_directions: Directions of earlier observations of the topic, newest first.

    Returns:
        Status, conditions and reasons.
    """

    conditions = topic_conditions(signals, params)
    if conditions["enough_data"] != TRUE:
        return TopicEvaluation("INSUFFICIENT_DATA", conditions, [f"ENOUGH_DATA_{conditions['enough_data']}"])
    status, reasons = "POTENTIAL_TOPIC", []
    for name in ("relevant_posts_found", "outside_seed_interest", "independent_spread"):
        if conditions[name] == UNKNOWN:
            return TopicEvaluation("INSUFFICIENT_DATA", conditions, [f"{name.upper()}_UNKNOWN"])
        if conditions[name] == FALSE:
            status, reasons = "LOW_POTENTIAL", [f"{name.upper()}_FALSE"]
            break
    history = list(previous_directions[: params.stable_observations - 1])
    # STABLE_TOPIC needs several observations, never a single one (docs/trend.md section 7.1).
    if (signals.direction == "STABLE" and len(history) == params.stable_observations - 1
            and all(direction == "STABLE" for direction in history)):
        return TopicEvaluation("STABLE_TOPIC", conditions, ["STABLE_ACTIVITY"])
    return TopicEvaluation(status, conditions, reasons or ["SPREADING_OUTSIDE_SEED"])


def next_trend_status(
    current: str | None,
    topic: TopicEvaluation,
    *,
    inactive_streak: int,
    params: LifecycleParameters,
    opens: bool | None = None,
) -> tuple[str | None, list[str]]:
    """Advance the open trend of a topic, or start one.

    Args:
        current: Status of the topic's open trend before this run; None when there is none.
        topic: Topic evaluation of this run.
        inactive_streak: Consecutive observations, including this one, with falling or no activity.
        params: Lifecycle thresholds.
        opens: Trend detection's decision that the topic draws unusual attention (v0.3). It alone
            decides whether a new episode opens; None keeps the v0.2 rule (POTENTIAL_TOPIC), which
            backtests use to reproduce the old detector.

    Returns:
        New status (None when no trend exists or starts) and reasons.
    """

    conditions = topic.conditions
    increasing, falling = conditions["activity_increasing"], conditions["activity_falling"]
    reasons: list[str] = []
    if current is None:
        if not (topic.status == "POTENTIAL_TOPIC" if opens is None else opens):
            return None, []
        current, reasons = "CANDIDATE", ["TREND_CREATED"]
    if current == "CANDIDATE":
        if conditions["enough_data"] != TRUE or increasing == UNKNOWN:
            return "CANDIDATE", reasons + ["WAITING_FOR_DATA"]
        if increasing == TRUE:
            return "RISING", reasons + ["TREND_DETECTED"]
        if conditions["independent_spread"] == FALSE:
            return "DISMISSED", reasons + ["NOT_SPREADING"]
        return "CANDIDATE", reasons + ["STILL_SPREADING"]
    if increasing == UNKNOWN:
        return current, ["WAITING_FOR_DATA"]
    if current == "RISING":
        if falling == TRUE:
            return "FALLING", ["ACTIVITY_FALLING"]
        return ("RISING", ["ACTIVITY_INCREASING"]) if increasing == TRUE else ("PEAKED", ["GROWTH_STALLED"])
    if current == "PEAKED":
        if increasing == TRUE:
            return "RISING", ["ACTIVITY_INCREASING"]
        return ("FALLING", ["ACTIVITY_FALLING"]) if falling == TRUE else ("PEAKED", ["ACTIVITY_HIGH"])
    if current == "FALLING":
        if increasing == TRUE:
            return "RISING", ["ACTIVITY_INCREASING"]
        if inactive_streak >= params.falling_windows_to_end:
            return "ENDED", ["INACTIVE_LONG_ENOUGH"]
        return "FALLING", ["ACTIVITY_FALLING"]
    raise ValueError(f"trend status {current} is not open")


def inactive_streak_after(previous_streak: int, signals: TopicSignals) -> int:
    """Count consecutive falling or empty observations including this one.

    Args:
        previous_streak: Streak before this run.
        signals: Topic signals at T.

    Returns:
        Updated streak; unknown direction keeps the streak unchanged.
    """

    if signals.direction == "UNKNOWN":
        return previous_streak
    return previous_streak + 1 if signals.direction == "FALLING" or signals.items == 0 else 0
