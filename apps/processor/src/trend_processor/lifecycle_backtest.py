"""Lifecycle ground truth and lifecycle scores on a lab backtest series (docs/v0.4.0-plan.md round 1).

Every benchmark event gets waves (start, peak, end) read from the share of documents matching its rule,
per day. Days are used instead of 6-hour windows because the windows follow a strong daily cycle (the
night window is always low), and shares instead of counts because the crawl grows about 15 times over
the series. A stored series' trends (statuses per run, written by EVALUATE_TRENDS) are then scored
against the waves: detected waves, peak and end delays, false ENDED, trends per event.
"""

from __future__ import annotations

import json
import statistics
from collections import Counter, defaultdict
from collections.abc import Iterable, Mapping, Sequence
from dataclasses import dataclass
from datetime import date, datetime, timedelta, timezone
from pathlib import Path

from pymongo.database import Database

from trend_processor.detection_backtest import Event, RunSnapshot
from trend_processor.processing.detection import TRUE, detect_windows, window_totals
from trend_processor.processing.lifecycle import (
    LifecycleState,
    next_trend_state,
    open_trend,
)
from trend_processor.processing.signals import lifecycle_shares
from trend_processor.worker.schemas import LifecycleParameters

DISPLAY_ZONE = timezone(timedelta(hours=7))
WINDOW = timedelta(hours=6)
DAY = timedelta(days=1)
TRENDS = "trends"
TREND_OBSERVATIONS = "trend_observations"
DOCUMENT_COLLECTION = "item_documents"
BASELINE_DAYS = 3
END_FACTOR = 2.0
DIP_RATIO = 0.67
RISE_RATIO = 1.5
DETECTION_EARLY = timedelta(hours=24)
DETECTION_LATE = timedelta(hours=12)
END_TOLERANCE = timedelta(hours=12)
OPEN = frozenset({"CANDIDATE", "RISING", "STABLE", "FALLING"})
# Lifecycle v2 settings tried by `lab lifecycle --replay --grid` (ADR-0019 calibration).
LIFECYCLE_GRID = {"dip_ratio": (0.6, 0.67, 0.75), "rise_ratio": (1.3, 1.5, 2.0), "end_peak_fraction": (0.1, 0.15, 0.2, 0.25)}


@dataclass(frozen=True)
class Wave:
    """One wave of attention of a benchmark event.

    Attributes:
        start: Start of the wave's first 6-hour window (UTC), the convention of the events' `start`.
        peak: Start of the window with the most matching documents in the wave's busiest day.
        end: Start of the first day back under the end level; None when the event is still active at the end
            of the data or the next wave starts first.
    """

    start: datetime
    peak: datetime
    end: datetime | None


@dataclass(frozen=True)
class TrendPath:
    """Statuses of one stored trend over the runs of a series.

    Attributes:
        trend_id: Trend ID.
        event: Benchmark event of the trend's topic, by majority over its runs; None when it matches none.
        statuses: (evaluation time, status) per observed run, ascending.
    """

    trend_id: str
    event: str | None
    statuses: tuple[tuple[datetime, str], ...]


def window_counts(db: Database, events: Sequence[Event], *, version: str, anchor: datetime, since: datetime,
                  until: datetime) -> tuple[dict[str, Counter[datetime]], Counter[datetime]]:
    """Count content items matching each event rule, and all content items, per 6-hour window (keyed by start).

    Args:
        db: Lab database.
        events: Events and controls.
        version: Preprocessing version of the documents to count.
        anchor: Any run time; windows end at `anchor + k * 6h`.
        since: Earliest publication time counted.
        until: Latest publication time counted.

    Returns:
        Matching items per event and window end, and all items per window end.
    """

    matched: dict[str, dict[datetime, set[str]]] = defaultdict(lambda: defaultdict(set))
    totals: dict[datetime, set[str]] = defaultdict(set)
    anchor = _utc(anchor)
    query = {"preprocessing_version": version, "published_at": {"$gt": since, "$lte": until}}
    for document in db[DOCUMENT_COLLECTION].find(query, {"analysis_text": 1, "published_at": 1, "content_item_id": 1}):
        window = window_start(_utc(document["published_at"]), anchor)
        item = document.get("content_item_id") or document["_id"]
        totals[window].add(item)
        text = document.get("analysis_text") or ""
        for event in events:
            if event.pattern.search(text):
                matched[event.id][window].add(item)
    return ({event_id: Counter({window: len(items) for window, items in windows.items()}) for event_id, windows in matched.items()},
            Counter({window: len(items) for window, items in totals.items()}))


def window_start(published_at: datetime, anchor: datetime) -> datetime:
    """Return the start of the 6-hour window `(start, start + 6h]` holding a publication time.

    Windows follow the runs: a run at T counts the window `(T - 6h, T]`, named here by its start `T - 6h`.

    Args:
        published_at: Publication time (aware).
        anchor: Any run time (window end).

    Returns:
        Window start (aware, UTC).
    """

    steps = -((anchor - published_at) // WINDOW)
    return anchor + (steps - 1) * WINDOW


def propose_waves(counts: Mapping[datetime, int], totals: Mapping[datetime, int], *, onset: datetime, data_end: datetime,
                  baseline_days: int = BASELINE_DAYS, end_factor: float = END_FACTOR, dip_ratio: float = DIP_RATIO,
                  rise_ratio: float = RISE_RATIO) -> list[Wave]:
    """Propose the waves of one event from its daily share of matching documents.

    Times follow the convention of the events' `start`: a 6-hour window is named by its start, so a local day
    holds the windows starting at 00h, 06h, 12h and 18h. Rules:

    - Pre-event level: share over the `baseline_days` days before the onset day.
    - End: the first full day whose share is under `end_factor` times the pre-event level (24 hours back at
      the old level, Q3 of the plan); the wave ends at the start of that day.
    - New wave: after the share has dipped to `dip_ratio` of the current peak or lower, a day reaching
      `rise_ratio` times that dip starts a new wave at the start of the day.

    Args:
        counts: Matching items per window start.
        totals: All items per window start.
        onset: Start of the first wave (the event's `start`).
        data_end: Start of the last window with complete data; incomplete days are ignored.
        baseline_days: Days before the onset day for the pre-event level.
        end_factor: End level as a multiple of the pre-event level.
        dip_ratio: Share of the peak the activity must fall to before a new wave.
        rise_ratio: Rise over the dip that starts a new wave.

    Returns:
        Waves in time order; the first starts at `onset`.
    """

    day_counts, day_totals, day_windows = _days(counts, totals)
    onset_day = _local_day(onset)
    before = [onset_day - timedelta(days=offset) for offset in range(1, baseline_days + 1)]
    end_level = end_factor * _share(sum(day_counts.get(day, 0) for day in before), sum(day_totals.get(day, 0) for day in before))
    last_day = _local_day(data_end)
    if _local_day(data_end + WINDOW) == last_day:
        last_day -= DAY  # the last day is incomplete
    waves: list[Wave] = []
    start: datetime | None = _utc(onset)
    peak_day, peak_share, dip = onset_day, 0.0, None
    day = onset_day
    while day <= last_day:
        share = _share(day_counts.get(day, 0), day_totals.get(day, 0))
        if start is None:
            if share >= end_level and share >= rise_ratio * (dip or 0.0):
                start, peak_day, peak_share, dip = _day_start(day), day, share, None
            else:
                dip = share if dip is None else min(dip, share)
        elif day > onset_day and share < end_level:
            waves.append(Wave(start, _peak_window(day_windows, peak_day, counts), _day_start(day)))
            start, dip = None, share
        elif dip is not None and dip <= dip_ratio * peak_share and share >= rise_ratio * dip:
            waves.append(Wave(start, _peak_window(day_windows, peak_day, counts), None))
            start, peak_day, peak_share, dip = _day_start(day), day, share, None
        elif share >= peak_share:
            peak_day, peak_share, dip = day, share, None
        else:
            dip = share if dip is None else min(dip, share)
        day += DAY
    if start is not None:
        waves.append(Wave(start, _peak_window(day_windows, peak_day, counts), None))
    return waves


def load_waves(path: Path) -> dict[str, tuple[Wave, ...]]:
    """Read the reviewed waves of each event from `events.json`.

    Args:
        path: `events.json`.

    Returns:
        Waves per event ID; events without `waves` are left out.
    """

    raw = json.loads(path.read_text(encoding="utf-8"))
    return {row["id"]: tuple(Wave(_parse(wave["start"]), _parse(wave["peak"]), _parse(wave["end"]) if wave.get("end") else None)
                             for wave in row["waves"])
            for row in raw["events"] if row.get("waves")}


def load_trend_paths(db: Database, series: Sequence[RunSnapshot], namespace: str | None = None) -> list[TrendPath]:
    """Read the trends a series' runs created, with their statuses and benchmark event.

    Args:
        db: Lab database.
        series: Series snapshots (topics labelled with events) from `load_series`.
        namespace: Trend namespace of the evaluation to read; None reads trends without one.

    Returns:
        Trend paths ordered by first observation.
    """

    times = {run.run_id: run.evaluated_at for run in series}
    events_by_run = {(run.run_id, topic.topic_id): topic.event for run in series for topic in run.topics}
    trends = list(db[TRENDS].find({"created_by_run_id": {"$in": list(times)}, "namespace": namespace}, {"topic_id": 1}))
    observed: dict[str, list[tuple[datetime, str, str]]] = defaultdict(list)
    for row in db[TREND_OBSERVATIONS].find({"trend_id": {"$in": [trend["_id"] for trend in trends]}, "run_id": {"$in": list(times)}},
                                           {"trend_id": 1, "run_id": 1, "status": 1, "topic_id": 1}):
        observed[row["trend_id"]].append((times[row["run_id"]], row["status"], events_by_run.get((row["run_id"], row["topic_id"]))))
    paths = []
    for trend in trends:
        rows = sorted(observed.get(trend["_id"], []))
        if not rows:
            continue
        labels = Counter(event for _, _, event in rows if event)
        paths.append(TrendPath(trend["_id"], labels.most_common(1)[0][0] if labels else None,
                               tuple((time, status) for time, status, _ in rows)))
    return sorted(paths, key=lambda path: (path.statuses[0][0], path.trend_id))


def score_lifecycle(waves: Mapping[str, Sequence[Wave]], paths: Sequence[TrendPath],
                    data_end: datetime) -> tuple[list[dict], list[dict], dict]:
    """Score trend lifecycles against event waves.

    - A wave is detected when one of the event's trends turns RISING (first RISING of a trend, or RISING
      again after STABLE, FALLING or ENDED) from 24h before the wave start to 12h after its peak.
    - Peak delay: first STABLE or FALLING of an event trend from 6h before the peak, until the next wave.
    - End delay: first ENDED of an event trend from 12h before the event's end.
    - False ENDED: an event trend turns ENDED while the event is still active (before its end minus 12h,
      or at any time when the event does not end in the data).
    - Rises against waves: every RISING onset of the event's trends; more rises than waves means the status
      follows the daily cycle instead of the waves. Status changes per day measure the same flapping.

    Args:
        waves: Reviewed waves per event.
        paths: Stored trend paths from `load_trend_paths`.
        data_end: Last evaluation time of the series.

    Returns:
        One row per wave, one row per event, and the summary.
    """

    wave_rows, event_rows = [], []
    for event_id, event_waves in waves.items():
        own = [path for path in paths if path.event == event_id]
        rises = sorted(time for path in own for time in _rise_times(path))
        peaks = sorted(time for path in own for time, status in path.statuses if status in ("STABLE", "PEAKED", "FALLING"))
        endings = sorted(time for path in own for time, status, previous in _transitions(path) if status == "ENDED" and previous != "ENDED")
        event_end = event_waves[-1].end
        for index, wave in enumerate(event_waves):
            if wave.start > data_end:
                continue
            until = event_waves[index + 1].start if index + 1 < len(event_waves) else data_end
            rise = next((time for time in rises if wave.start - DETECTION_EARLY <= time <= wave.peak + DETECTION_LATE), None)
            peak = next((time for time in peaks if wave.peak - WINDOW <= time <= until), None)
            wave_rows.append({"event": event_id, "wave": index + 1, "start": _local(wave.start), "peak": _local(wave.peak),
                              "end": _local(wave.end) if wave.end else None, "detected": rise is not None,
                              "detection_delay_hours": _hours(rise - wave.start) if rise else None,
                              "peak_delay_hours": _hours(peak - wave.peak) if peak else None})
        false_ended = [time for time in endings if event_end is None or time < event_end - END_TOLERANCE]
        ended = next((time for time in endings if event_end is not None and time >= event_end - END_TOLERANCE), None)
        rows = [row for row in wave_rows if row["event"] == event_id]
        changes = sum(1 for path in own for _, status, previous in _transitions(path) if previous and status != previous)
        observed_days = sum((path.statuses[-1][0] - path.statuses[0][0]) / DAY for path in own if len(path.statuses) > 1)
        event_rows.append({"event": event_id, "waves": len(rows), "waves_detected": sum(row["detected"] for row in rows),
                           "rises": len(rises), "status_changes_per_day": round(changes / observed_days, 2) if observed_days else None,
                           "trends": len(own), "event_end": _local(event_end) if event_end else None,
                           "end_delay_hours": _hours(ended - event_end) if ended and event_end else None,
                           "false_ended": len(false_ended),
                           "false_ended_at": " ".join(_local(time) for time in false_ended)})
    summary = {
        "waves": len(wave_rows), "waves_detected": sum(row["detected"] for row in wave_rows),
        "median_detection_delay_hours": _median(row["detection_delay_hours"] for row in wave_rows),
        "peaks_reported": sum(row["peak_delay_hours"] is not None for row in wave_rows),
        "median_peak_delay_hours": _median(row["peak_delay_hours"] for row in wave_rows),
        "events_ending": sum(row["event_end"] is not None for row in event_rows),
        "ends_reported": sum(row["end_delay_hours"] is not None for row in event_rows),
        "median_end_delay_hours": _median(row["end_delay_hours"] for row in event_rows),
        "false_ended": sum(row["false_ended"] for row in event_rows),
        "extra_rises": sum(max(row["rises"] - row["waves"], 0) for row in event_rows),
        "median_status_changes_per_day": _median(row["status_changes_per_day"] for row in event_rows),
        "events_split": sum(row["trends"] > 1 for row in event_rows),
        "extra_trends": sum(max(row["trends"] - 1, 0) for row in event_rows),
    }
    return wave_rows, event_rows, summary


def _rise_times(path: TrendPath) -> list[datetime]:
    """Return the times a trend turns RISING (first RISING, or RISING again after another status)."""

    return [time for time, status, previous in _transitions(path) if status == "RISING" and previous != "RISING"]


def _transitions(path: TrendPath) -> list[tuple[datetime, str, str | None]]:
    """Return (time, status, previous status) for every observation of a trend."""

    previous: str | None = None
    rows = []
    for time, status in path.statuses:
        rows.append((time, status, previous))
        previous = status
    return rows


def _days(counts: Mapping[datetime, int], totals: Mapping[datetime, int]) -> tuple[Counter[date], Counter[date], dict[date, list[datetime]]]:
    """Group window counts into local days."""

    day_counts: Counter[date] = Counter()
    day_totals: Counter[date] = Counter()
    day_windows: dict[date, list[datetime]] = defaultdict(list)
    for window, total in totals.items():
        day = _local_day(window)
        day_totals[day] += total
        day_counts[day] += counts.get(window, 0)
        day_windows[day].append(window)
    return day_counts, day_totals, day_windows


def _peak_window(day_windows: Mapping[date, list[datetime]], day: date, counts: Mapping[datetime, int]) -> datetime:
    """Return the window of a day with the most matching documents (earliest on ties)."""

    windows = sorted(day_windows.get(day, [])) or [_day_start(day)]
    return max(windows, key=lambda window: (counts.get(window, 0), -window.timestamp()))


def _local_day(window: datetime) -> date:
    """Return the local day of a window start."""

    return _utc(window).astimezone(DISPLAY_ZONE).date()


def _day_start(day: date) -> datetime:
    """Return the start of a local day (its first window), in UTC."""

    return datetime(day.year, day.month, day.day, tzinfo=DISPLAY_ZONE).astimezone(timezone.utc)


def _share(count: int, total: int) -> float:
    """Return count / total, 0 for an empty day."""

    return count / total if total else 0.0


def _median(values: Iterable[float | None]) -> float | None:
    """Return the median of the known values, None when there is none."""

    known = [value for value in values if value is not None]
    return round(statistics.median(known), 1) if known else None


def _hours(delta: timedelta) -> float:
    """Return a duration in hours."""

    return round(delta.total_seconds() / 3600, 1)


def _local(value: datetime) -> str:
    """Format a time in UTC+7 ISO format."""

    return _utc(value).astimezone(DISPLAY_ZONE).isoformat()


def _parse(value: str) -> datetime:
    """Parse an ISO time with zone into UTC."""

    return _utc(datetime.fromisoformat(value))


def _utc(value: datetime) -> datetime:
    """Return an aware UTC time; naive values are UTC as stored by the pipeline."""

    return (value if value.tzinfo else value.replace(tzinfo=timezone.utc)).astimezone(timezone.utc)


def replay_lifecycle(series: Sequence[RunSnapshot], params: LifecycleParameters) -> list[TrendPath]:
    """Replay trend opening and lifecycle v2 over a series in memory, as EVALUATE_TRENDS would in v2 mode.

    Opening uses each run's own detection parameters (`detect_windows`, ADR-0016); open trends advance with
    `next_trend_state`; an ended trend whose topic appears again is passed to it for a next wave. Nothing is
    read from or written to the stored trends.

    Args:
        series: Series snapshots from `load_series`, ascending.
        params: Lifecycle parameters (v2 thresholds).

    Returns:
        Trend paths labelled with benchmark events, like `load_trend_paths`.
    """

    open_trends: dict[str, tuple[str, LifecycleState]] = {}
    ended: dict[str, tuple[str, LifecycleState]] = {}
    observed: dict[str, list[tuple[datetime, str, str | None]]] = defaultdict(list)
    for run in series:
        detection = run.params.detection
        totals = {hours: window_totals(run.selected, run.evaluated_at, hours, detection.baseline_days)
                  for hours in detection.windows_hours or (run.params.trend_window_hours,)}
        topics = {topic.topic_id: topic for topic in run.topics}
        for topic_id in sorted(set(topics) | set(open_trends)):
            topic = topics.get(topic_id)
            members = topic.members if topic else ()
            share, pre_trend = lifecycle_shares([member.published_at for member in members], run.selected, run.evaluated_at)
            opens = topic is not None and detect_windows(
                list(members), evaluated_at=run.evaluated_at, trend_window_hours=run.params.trend_window_hours, params=detection,
                totals=totals, flagged=topic.flagged, scope=topic.scope).decision == TRUE
            if topic_id in open_trends:
                trend_id, state = open_trends.pop(topic_id)
                state, _ = next_trend_state(state, share, run.evaluated_at, params, opens=opens)
            elif topic is not None and topic_id in ended:
                trend_id, before = ended[topic_id]
                state, _ = next_trend_state(before, share, run.evaluated_at, params, opens=opens)
                if state.status == "ENDED":
                    ended[topic_id] = (trend_id, state)
                    continue
                del ended[topic_id]
            elif opens:
                trend_id, state = f"{run.run_id}:{topic_id}", open_trend(run.evaluated_at, share, pre_trend)
            else:
                continue
            observed[trend_id].append((run.evaluated_at, state.status, topic.event if topic else None))
            if state.status in OPEN:
                open_trends[topic_id] = (trend_id, state)
            elif state.status == "ENDED":
                ended[topic_id] = (trend_id, state)
    paths = []
    for trend_id, rows in observed.items():
        labels = Counter(event for _, _, event in rows if event)
        paths.append(TrendPath(trend_id, labels.most_common(1)[0][0] if labels else None, tuple((time, status) for time, status, _ in rows)))
    return sorted(paths, key=lambda path: (path.statuses[0][0], path.trend_id))


def restrict(waves: Mapping[str, Sequence[Wave]], paths: Sequence[TrendPath], since: datetime, until: datetime
             ) -> tuple[dict[str, tuple[Wave, ...]], list[TrendPath]]:
    """Keep the waves starting in `[since, until]` and the trend statuses observed from 24h before `since` to `until`.

    Used to score the calibration and test halves of a series separately.

    Args:
        waves: Waves per event.
        paths: Trend paths.
        since: First time of the part.
        until: Last time of the part.

    Returns:
        Waves and paths of the part; events and trends left empty are dropped.
    """

    kept_waves = {event: tuple(wave for wave in event_waves if since <= wave.start <= until) for event, event_waves in waves.items()}
    kept_paths = []
    for path in paths:
        statuses = tuple(row for row in path.statuses if since - DETECTION_EARLY <= row[0] <= until)
        if statuses:
            kept_paths.append(TrendPath(path.trend_id, path.event, statuses))
    return {event: event_waves for event, event_waves in kept_waves.items() if event_waves}, kept_paths
