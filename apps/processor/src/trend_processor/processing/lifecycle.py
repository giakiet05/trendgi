"""Three-valued conditions, topic status and trend lifecycle of docs/trend.md sections 6-9.

Two trend lifecycles live here: v1 (`next_trend_status`, the v0.2 rules on 6-hour directions) and v2
(`open_trend` / `next_trend_state`, ADR-0019, on the 24-hour share against the pre-trend share).

UNKNOWN is never turned into FALSE: missing coverage keeps a trend in its current status.
"""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from dataclasses import dataclass, replace
from datetime import datetime, timedelta, timezone

from trend_processor.processing.signals import TopicSignals
from trend_processor.worker.schemas import LifecycleParameters

TRUE, FALSE, UNKNOWN = "TRUE", "FALSE", "UNKNOWN"
OPEN_TREND_STATUSES = frozenset({"CANDIDATE", "RISING", "STABLE", "FALLING"})
CLOSED_TREND_STATUSES = frozenset({"ENDED", "DISMISSED"})
# Legacy status stored before renaming PEAKED to STABLE.
_LEGACY_STATUS_MAP = {"PEAKED": "STABLE"}


def normalize_trend_status(status: str) -> str:
    """Map legacy trend status names to their current canonical value.

    Args:
        status: Stored or incoming trend status string.

    Returns:
        Canonical trend status (`PEAKED` becomes `STABLE`; all others pass through unchanged).
    """

    return _LEGACY_STATUS_MAP.get(status, status)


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
    if current is not None:
        current = normalize_trend_status(current)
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
        return ("RISING", ["ACTIVITY_INCREASING"]) if increasing == TRUE else ("STABLE", ["GROWTH_STALLED"])
    if current == "STABLE":
        if increasing == TRUE:
            return "RISING", ["ACTIVITY_INCREASING"]
        return ("FALLING", ["ACTIVITY_FALLING"]) if falling == TRUE else ("STABLE", ["ACTIVITY_HIGH"])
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


@dataclass(frozen=True)
class WaveRecord:
    """One wave of a v2 trend.

    Attributes:
        wave: Wave number, from 1.
        started_at: Evaluation time the wave started (trend opened or heated up again).
        peak_at: Evaluation time of the wave's highest 24-hour share so far.
        peak_share: That share.
    """

    wave: int
    started_at: datetime
    peak_at: datetime
    peak_share: float

    def to_document(self) -> dict:
        """Return the stored form."""

        return {"wave": self.wave, "started_at": self.started_at, "peak_at": self.peak_at, "peak_share": self.peak_share}


@dataclass(frozen=True)
class LifecycleState:
    """State of a v2 trend after an evaluation (ADR-0019).

    Attributes:
        status: Trend status.
        wave: Current wave number.
        pre_trend_share: 24-hour share level before the trend opened, frozen at opening.
        peak_share: Highest 24-hour share of the current wave.
        dip_share: Lowest 24-hour share since the current wave started falling; None while not falling.
        share: 24-hour share at this evaluation.
        candidate_since: When the trend opened as CANDIDATE.
        ended_at: When the trend ended; None while open.
        waves: Every wave so far.
        below_end_streak: Consecutive FALLING evaluations with share below the effective end level.
    """

    status: str
    wave: int
    pre_trend_share: float
    peak_share: float
    dip_share: float | None
    share: float
    candidate_since: datetime
    ended_at: datetime | None
    waves: tuple[WaveRecord, ...]
    below_end_streak: int = 0

    def to_document(self) -> dict:
        """Return the fields stored on the trend document."""

        return {"status": self.status, "wave": self.wave, "pre_trend_share": self.pre_trend_share, "peak_share": self.peak_share,
                "dip_share": self.dip_share, "share_24h": self.share, "candidate_since": self.candidate_since,
                "ended_at": self.ended_at, "waves": [wave.to_document() for wave in self.waves],
                "below_end_streak": self.below_end_streak}

    @classmethod
    def from_document(cls, row: Mapping) -> LifecycleState | None:
        """Read a v2 state from a trend document (or its `lifecycle_before`); None for a trend without one (v1)."""

        if row.get("pre_trend_share") is None or row.get("candidate_since") is None:
            return None
        waves = tuple(WaveRecord(wave["wave"], _aware(wave["started_at"]), _aware(wave["peak_at"]), wave["peak_share"])
                      for wave in row.get("waves") or [])
        return cls(normalize_trend_status(row["status"]), row.get("wave") or 1, row["pre_trend_share"], row.get("peak_share") or 0.0,
                   row.get("dip_share"), row.get("share_24h") or 0.0, _aware(row["candidate_since"]),
                   _aware(row["ended_at"]) if row.get("ended_at") else None, waves, int(row.get("below_end_streak") or 0))


def effective_end_level(pre_trend_share: float, peak_share: float, params: LifecycleParameters) -> float:
    """Compute the 24-hour share threshold below which a falling trend counts toward ending.

    Caps the raw level at half of the dip threshold (`0.5 * dip_ratio * peak_share`) so a topic that
    warmed up before opening never ends immediately upon entering FALLING.

    Args:
        pre_trend_share: Frozen 24-hour share before the trend opened.
        peak_share: Highest 24-hour share of the current wave.
        params: Lifecycle thresholds.

    Returns:
        Effective 24-hour share threshold in `[0, 1]`.
    """

    raw = max(params.end_factor * pre_trend_share, params.end_peak_fraction * peak_share)
    if peak_share > 0:
        return min(raw, 0.5 * params.dip_ratio * peak_share)
    return raw


def open_trend(evaluated_at: datetime, share: float, pre_trend_share: float) -> LifecycleState:
    """Start a v2 trend as CANDIDATE, freezing the pre-trend share.

    Args:
        evaluated_at: Evaluation time T.
        share: 24-hour share at T.
        pre_trend_share: Share over the days before the last 24 hours.

    Returns:
        The new state, wave 1.
    """

    return LifecycleState("CANDIDATE", 1, pre_trend_share, share, None, share, evaluated_at, None,
                          (WaveRecord(1, evaluated_at, evaluated_at, share),), 0)


def next_trend_state(state: LifecycleState, share: float, evaluated_at: datetime, params: LifecycleParameters, *,
                     opens: bool = False) -> tuple[LifecycleState, list[str]]:
    """Advance a v2 trend with this evaluation's 24-hour share (ADR-0019).

    - CANDIDATE: RISING once the share grows; STABLE if detection confirms again while share stays above
      `dip_ratio * peak_share` (or still holds above it at `candidate_max_hours`); DISMISSED after
      `candidate_max_hours` without holding up.
    - RISING / STABLE: RISING on a new peak, FALLING at `dip_ratio` of the peak or lower, else STABLE.
    - FALLING: next wave (RISING, reason REVIVED) at `rise_ratio` times the lowest share since the peak;
      ENDED after `end_confirm_runs` consecutive evaluations under the effective end level.
    - ENDED: next wave within `revive_days` on the same rise rule, or when detection opens the topic again.

    Args:
        state: State before this evaluation.
        share: 24-hour share at T.
        evaluated_at: Evaluation time T.
        params: Lifecycle thresholds.
        opens: Trend detection's decision that the topic draws unusual attention at T.

    Returns:
        New state and reasons.
    """

    status = normalize_trend_status(state.status)
    end_level = effective_end_level(state.pre_trend_share, state.peak_share, params)
    dip_threshold = params.dip_ratio * state.peak_share
    if status == "CANDIDATE":
        if share > state.share:
            return _peak(replace(state, status="RISING", below_end_streak=0), share, evaluated_at), ["TREND_DETECTED"]
        holding = share > 0 and share >= dip_threshold and share >= end_level
        if opens and holding:
            return replace(state, status="STABLE", share=share, below_end_streak=0), ["TREND_CONFIRMED"]
        if evaluated_at - state.candidate_since >= timedelta(hours=params.candidate_max_hours):
            if holding:
                return replace(state, status="STABLE", share=share, below_end_streak=0), ["TREND_CONFIRMED"]
            return replace(state, status="DISMISSED", share=share, below_end_streak=0), ["NOT_RISING"]
        return replace(state, share=share, below_end_streak=0), ["WAITING_FOR_RISE"]
    if status in ("RISING", "STABLE"):
        if share > state.peak_share:
            return _peak(replace(state, status="RISING", below_end_streak=0), share, evaluated_at), ["ACTIVITY_INCREASING"]
        if share <= dip_threshold:
            return replace(state, status="FALLING", dip_share=share, share=share, below_end_streak=0), ["ACTIVITY_FALLING"]
        return replace(state, status="STABLE", share=share, below_end_streak=0), ["GROWTH_STALLED"]
    if status in ("FALLING", "ENDED"):
        # A single 0-share run (e.g. clustering miss) must not zero out dip_share and trigger a false revival.
        if share == 0 and state.dip_share is not None and status == "FALLING":
            dip = state.dip_share
        else:
            dip = share if state.dip_share is None else min(state.dip_share, share)
        revivable = status == "FALLING" or (state.ended_at is not None
                                            and evaluated_at - state.ended_at <= timedelta(days=params.revive_days))
        if revivable and share >= end_level and (share >= params.rise_ratio * dip or (status == "ENDED" and opens)):
            wave = state.wave + 1
            revived = replace(state, status="RISING", wave=wave, peak_share=share, dip_share=None, share=share, ended_at=None,
                              waves=(*state.waves, WaveRecord(wave, evaluated_at, evaluated_at, share)), below_end_streak=0)
            return revived, ["REVIVED", "ACTIVITY_INCREASING"]
        if status == "FALLING":
            if share < end_level:
                streak = state.below_end_streak + 1
                if streak >= params.end_confirm_runs:
                    return replace(state, status="ENDED", dip_share=dip, share=share, ended_at=evaluated_at,
                                   below_end_streak=streak), ["BACK_TO_PRE_TREND_LEVEL"]
                return replace(state, dip_share=dip, share=share, below_end_streak=streak), ["BELOW_END_LEVEL_CONFIRMING"]
            return replace(state, dip_share=dip, share=share, below_end_streak=0), ["ACTIVITY_FALLING"]
        return replace(state, dip_share=dip, share=share), ["STILL_ENDED"]
    raise ValueError(f"trend status {status} cannot advance")


def _peak(state: LifecycleState, share: float, evaluated_at: datetime) -> LifecycleState:
    """Record a new peak of the current wave."""

    waves = state.waves[:-1] + (replace(state.waves[-1], peak_at=evaluated_at, peak_share=share),) if state.waves else state.waves
    return replace(state, peak_share=share, dip_share=None, share=share, waves=waves)


def _aware(value: datetime) -> datetime:
    """Treat naive times from MongoDB as UTC."""

    return value if value.tzinfo else value.replace(tzinfo=timezone.utc)
