"""Offline evaluation of trend detectors on a lab backtest series (docs/v0.3.0-plan.md section 3.5, step 4).

A series is a list of lab runs that replayed SELECT_DOCUMENTS..MATCH_TOPICS at increasing times T.
For every run and topic three detectors decide whether the topic is trending:

- `old`: the v0.2 rule, a topic becomes POTENTIAL_TOPIC (a trend episode opens).
- `bertrend`: the BERTrend-style baseline labels the topic a strong signal.
- `new:<params>`: seasonal baseline + Poisson z-score, over a grid of parameters.

Detections are scored against benchmark events (`experiments/trend-detection/events.json`): a topic
matches an event when enough of its members' text matches the event's regex, so scoring never
depends on topic IDs staying stable across runs.
"""

from __future__ import annotations

import itertools
import json
import logging
import re
import statistics
from collections import defaultdict
from collections.abc import Iterable, Mapping, Sequence
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from pathlib import Path

from pymongo.database import Database

from trend_processor.backtest import write_csv
from trend_processor.processing.baseline_bertrend import classify_signals
from trend_processor.processing.detection import TRUE, detect_windows, window_totals
from trend_processor.processing.lifecycle import evaluate_topic
from trend_processor.processing.signals import Member, compute_signals
from trend_processor.steps.evaluate_trends import window_series
from trend_processor.storage.mongo import DOCUMENTS
from trend_processor.storage.processing import (
    ASSIGNMENTS,
    RUN_DOCUMENTS,
    TOPICS,
    item_channels,
)
from trend_processor.worker.schemas import DetectionParameters, ProcessingParameters

RUNS = "pipeline_runs"
logger = logging.getLogger("trend_processor.detection_backtest")
# An event counts as found when detected from one day before its start (pre-event buzz, A5) to two days after.
EARLY_TOLERANCE = timedelta(hours=24)
RECALL_HORIZON = timedelta(hours=48)
DEFAULT_GRID = {"z_threshold": (3.0, 4.0, 5.0, 6.0, 8.0), "min_items": (5, 10, 20), "min_channels": (2, 3),
                "baseline_mode": ("count", "share"), "windows_hours": ((), (24,), (6, 24))}


@dataclass(frozen=True)
class Event:
    """A benchmark event or an ongoing control topic.

    Attributes:
        id: Stable ID.
        kind: "event" (has an onset to detect) or "ongoing" (a control that should not be detected).
        start: Onset time for events; None for controls.
        pattern: Compiled case-insensitive rule matched against document text.
    """

    id: str
    kind: str
    start: datetime | None
    pattern: re.Pattern[str]


@dataclass(frozen=True)
class TopicSnapshot:
    """One topic of one run, with what detectors and scoring need.

    Attributes:
        topic_id: Topic ID (stable across runs while MATCH_TOPICS links them).
        name: Topic name for reports.
        members: Clustered documents of the topic.
        event: Benchmark event or control the topic matches, or None.
        flagged: LLM incoherence flag, or None when not analyzed.
    """

    topic_id: str
    name: str
    members: tuple[Member, ...]
    event: str | None
    flagged: bool | None


@dataclass(frozen=True)
class RunSnapshot:
    """One run of the series.

    Attributes:
        run_id: Lab run ID.
        evaluated_at: Evaluation time T.
        params: Processing parameters of the run.
        selected: Publication times of every document selected at T (collection volume).
        seed_channels: Channel keys of seed channels.
        topics: Topics of the run.
    """

    run_id: str
    evaluated_at: datetime
    params: ProcessingParameters
    selected: tuple[datetime, ...]
    seed_channels: frozenset[str]
    topics: tuple[TopicSnapshot, ...]


def load_events(path: Path) -> tuple[list[Event], float]:
    """Read benchmark events and controls.

    Args:
        path: `events.json`.

    Returns:
        Events then controls, and the member share needed to match a topic.
    """

    raw = json.loads(path.read_text(encoding="utf-8"))
    events = [Event(row["id"], row.get("kind", "event"), datetime.fromisoformat(row["start"]) if row.get("start") else None,
                    re.compile(row["rule"], re.IGNORECASE)) for row in raw["events"] + raw.get("controls", [])]
    return events, float(raw["match_share"])


def match_event(texts: Sequence[str], events: Sequence[Event], share: float) -> str | None:
    """Return the event whose rule matches the largest share of texts, if that share reaches `share`.

    Args:
        texts: Member texts of a topic.
        events: Events and controls.
        share: Minimum share of matching members.

    Returns:
        Event ID or None.
    """

    return majority_event([matching_events(text, events) for text in texts], events, share)


def matching_events(text: str, events: Sequence[Event]) -> frozenset[str]:
    """Return the IDs of the events whose rule matches one document text."""

    return frozenset(event.id for event in events if event.pattern.search(text))


def majority_event(matches: Sequence[frozenset[str]], events: Sequence[Event], share: float) -> str | None:
    """Return the event matched by the largest share of members, if that share reaches `share`.

    Args:
        matches: Matching event IDs per member (see `matching_events`).
        events: Events and controls, in tie-break order.
        share: Minimum share of matching members.

    Returns:
        Event ID or None.
    """

    if not matches:
        return None
    best, best_share = None, 0.0
    for event in events:
        current = sum(1 for found in matches if event.id in found) / len(matches)
        if current > best_share:
            best, best_share = event.id, current
    return best if best_share >= share else None


def old_detections(runs: Sequence[RunSnapshot]) -> dict[tuple[str, str], bool]:
    """The v0.2 rule: a topic opens a trend when its evaluation is POTENTIAL_TOPIC.

    Directions of earlier runs feed the STABLE_TOPIC check exactly as `EVALUATE_TRENDS` does.

    Args:
        runs: Series in increasing time.

    Returns:
        Detection per (run ID, topic ID).
    """

    history: dict[str, list[str]] = defaultdict(list)
    result = {}
    for run in runs:
        params = run.params
        coverage_start = params.coverage_start or min(run.selected, default=run.evaluated_at)
        for topic in run.topics:
            signals = compute_signals(topic.members, evaluated_at=run.evaluated_at, params=params,
                                      coverage_start=coverage_start, seed_channels=run.seed_channels)
            evaluation = evaluate_topic(signals, params.lifecycle, history[topic.topic_id][::-1])
            result[(run.run_id, topic.topic_id)] = evaluation.status == "POTENTIAL_TOPIC"
            history[topic.topic_id].append(signals.direction)
    return result


def bertrend_detections(runs: Sequence[RunSnapshot]) -> dict[tuple[str, str], bool]:
    """BERTrend-style baseline: a topic is detected when it is a strong signal at T."""

    result = {}
    for run in runs:
        labels = classify_signals({topic.topic_id: window_series(list(topic.members), run.evaluated_at, run.params)
                                   for topic in run.topics})
        for topic in run.topics:
            result[(run.run_id, topic.topic_id)] = labels.get(topic.topic_id, {}).get("signal") == "strong"
    return result


def run_totals(runs: Sequence[RunSnapshot], windows: Iterable[int], baseline_days: int) -> dict[str, dict[int, list[int]]]:
    """Collection volume per run and window length, computed once for the whole grid."""

    return {run.run_id: {hours: window_totals(run.selected, run.evaluated_at, hours, baseline_days) for hours in windows} for run in runs}


def new_detections(runs: Sequence[RunSnapshot], params: DetectionParameters,
                   totals: Mapping[str, Mapping[int, Sequence[int]]]) -> dict[tuple[str, str], dict]:
    """Seasonal baseline + Poisson z-score for one parameter set.

    Args:
        runs: Series.
        params: Detection parameters.
        totals: Output of `run_totals` covering every window length of `params`.

    Returns:
        Stored detection form per (run ID, topic ID).
    """

    result = {}
    for run in runs:
        for topic in run.topics:
            detection = detect_windows(topic.members, evaluated_at=run.evaluated_at, trend_window_hours=run.params.trend_window_hours,
                                       params=params, totals=totals[run.run_id], flagged=topic.flagged)
            result[(run.run_id, topic.topic_id)] = detection.to_document()
    return result


def parameter_grid(grid: Mapping[str, Sequence[object]]) -> list[DetectionParameters]:
    """Expand a grid of detection parameters into every combination."""

    names = list(grid)
    return [DetectionParameters.model_validate(dict(zip(names, values, strict=True))) for values in itertools.product(*grid.values())]


def score(
    runs: Sequence[RunSnapshot],
    detected: Mapping[tuple[str, str], bool],
    labels: Mapping[tuple[str, str], str | None],
    events: Sequence[Event],
) -> dict:
    """Score one detector against the benchmark.

    Events count as found when one of their topics is detected in any run between
    `start - EARLY_TOLERANCE` and `start + RECALL_HORIZON`; delay is measured to the first such
    detection (negative when early). Detection, not onset, decides recall: a detector that already
    flags a slowly heating subject before the tolerance window keeps flagging it, and that must not
    count as a miss. Events whose start lies outside the series are not scored.
    False alarms are onsets (a detection of a topic not detected in the previous run) of topics
    matching no event, plus onsets of control topics.

    Args:
        runs: Series in increasing time.
        detected: Detection per (run ID, topic ID).
        labels: Matched event ID per (run ID, topic ID), or None.
        events: Events and controls.

    Returns:
        Recall, delays, false alarms per day and per-event first detection.
    """

    onsets: list[tuple[datetime, str, str | None]] = []
    hits_by_event: dict[str, list[datetime]] = defaultdict(list)
    previous: set[str] = set()
    for run in runs:
        current = {topic.topic_id for topic in run.topics if detected.get((run.run_id, topic.topic_id))}
        for topic_id in current:
            label = labels.get((run.run_id, topic_id))
            if label is not None:
                hits_by_event[label].append(run.evaluated_at)
        onsets.extend((run.evaluated_at, topic_id, labels.get((run.run_id, topic_id))) for topic_id in sorted(current - previous))
        previous = current
    kinds = {event.id: event.kind for event in events}
    first: dict[str, float | None] = {}
    first_run, last_run = (runs[0].evaluated_at, runs[-1].evaluated_at) if runs else (None, None)
    for event in events:
        if event.kind != "event" or event.start is None or first_run is None or not first_run <= event.start <= last_run:
            continue
        hits = [at for at in hits_by_event[event.id] if event.start - EARLY_TOLERANCE <= at <= event.start + RECALL_HORIZON]
        first[event.id] = (min(hits) - event.start) / timedelta(hours=1) if hits else None
    days = max(1.0, (runs[-1].evaluated_at - runs[0].evaluated_at) / timedelta(days=1)) if runs else 1.0
    unmatched = sum(1 for _at, _topic, label in onsets if label is None)
    controls = sum(1 for _at, _topic, label in onsets if label is not None and kinds.get(label) == "ongoing")
    delays = [delay for delay in first.values() if delay is not None]
    return {
        "recall": round(len(delays) / len(first), 3) if first else None,
        "events_found": len(delays), "events": len(first),
        "median_delay_hours": statistics.median(delays) if delays else None,
        "false_alarms_per_day": round((unmatched + controls) / days, 2),
        "unmatched_onsets": unmatched, "control_onsets": controls, "onsets": len(onsets),
        "first_detection_hours": first,
    }


def pick_best(rows: Sequence[dict], max_false_alarms_per_day: float) -> dict | None:
    """Choose the new-detector setting with the best recall under a false-alarm budget.

    Ties prefer a shorter median delay, then fewer false alarms.
    """

    allowed = [row for row in rows if row["detector"].startswith("new:") and row["false_alarms_per_day"] <= max_false_alarms_per_day]
    if not allowed:
        return None
    return max(allowed, key=lambda row: (row["recall"] or 0, -(row["median_delay_hours"] if row["median_delay_hours"] is not None else 1e9),
                                         -row["false_alarms_per_day"]))


def evaluate_series(runs: Sequence[RunSnapshot], events: Sequence[Event],
                    grid: Mapping[str, Sequence[object]] = DEFAULT_GRID) -> tuple[list[dict], list[dict]]:
    """Run every detector on a series and score it.

    Returns:
        Summary rows (one per detector setting) and detection rows of the new detector at its
        default parameters, the old rule and BERTrend, for inspection.
    """

    labels = {(run.run_id, topic.topic_id): topic.event for run in runs for topic in run.topics}
    summary = []
    detail = []
    for name, detected in (("old", old_detections(runs)), ("bertrend", bertrend_detections(runs))):
        summary.append({"detector": name, **score(runs, detected, labels, events)})
        detail.extend({"detector": name, "run_id": key[0], "topic_id": key[1], "decision": value} for key, value in detected.items() if value)
    settings = parameter_grid(grid)
    windows = {hours for params in settings for hours in params.windows_hours} | {run.params.trend_window_hours for run in runs}
    totals = {days: run_totals(runs, windows, days) for days in {params.baseline_days for params in settings}}
    for params in settings:
        found = new_detections(runs, params, totals[params.baseline_days])
        detected = {key: value["decision"] == TRUE for key, value in found.items()}
        name = "new:" + ",".join(f"{key}={getattr(params, key)}" for key in grid)
        summary.append({"detector": name, **score(runs, detected, labels, events)})
        if params == DetectionParameters():
            detail.extend({"detector": name, "run_id": key[0], "topic_id": key[1], **value} for key, value in found.items())
    names = {(run.run_id, topic.topic_id): (run.evaluated_at.isoformat(), topic.name) for run in runs for topic in run.topics}
    for row in detail:
        key = (row["run_id"], row["topic_id"])
        row["evaluated_at"], row["topic"], row["event"] = *names[key], labels.get(key)
    # Old and BERTrend rows carry fewer fields than new-detector rows; one CSV needs one column set.
    columns = list(dict.fromkeys(column for row in detail for column in row))
    return summary, [{column: row.get(column) for column in columns} for row in detail]


def _parse_run_parameters(raw: Mapping[str, object]) -> ProcessingParameters:
    """Validate stored lab run parameters, ignoring retired keys such as `detection.z_cap`."""

    cleaned = dict(raw)
    detection = cleaned.get("detection")
    if isinstance(detection, Mapping) and "z_cap" in detection:
        cleaned["detection"] = {k: v for k, v in detection.items() if k != "z_cap"}
    return ProcessingParameters.model_validate(cleaned)


def load_series(db: Database, run_ids: Iterable[str], events: Sequence[Event], share: float) -> list[RunSnapshot]:
    """Read a lab series from MongoDB, in increasing evaluation time, labelling topics with events.

    Document texts are matched once and dropped: a series repeats the same documents in many runs,
    and keeping long texts (transcripts) for every run exhausts memory.

    Args:
        db: Lab database.
        run_ids: Runs of the series.
        events: Events and controls.
        share: Minimum share of matching members for a topic to match an event.

    Returns:
        Snapshots ready for the detectors.
    """

    matched: dict[str, frozenset[str]] = {}
    runs = []
    for run in db[RUNS].find({"_id": {"$in": list(run_ids)}}):
        params = _parse_run_parameters(run["parameters"])
        selected = tuple(_utc(row["published_at"]) for row in db[RUN_DOCUMENTS].find({"run_id": run["_id"]}, projection={"published_at": 1}))
        rows = list(db[ASSIGNMENTS].find({"run_id": run["_id"]}, projection={"topic_id": 1, "document_id": 1, "content_item_id": 1,
                                                                               "source": 1, "published_at": 1}))
        channels = item_channels(db, sorted({row["content_item_id"] for row in rows}))
        unseen = [row["document_id"] for row in rows if row["document_id"] not in matched]
        for document in db[DOCUMENTS].find({"_id": {"$in": unseen}}, projection={"analysis_text": 1}):
            matched[document["_id"]] = matching_events(document.get("analysis_text") or "", events)
        grouped: dict[str, list[dict]] = defaultdict(list)
        for row in rows:
            grouped[row["topic_id"]].append(row)
        topic_rows = {row["_id"]: row for row in db[TOPICS].find({"_id": {"$in": list(grouped)}}, projection={"name": 1, "analysis": 1})}
        topics = []
        for topic_id, members in sorted(grouped.items()):
            info = topic_rows.get(topic_id, {})
            analysis = info.get("analysis") or {}
            topics.append(TopicSnapshot(
                topic_id=topic_id, name=analysis.get("name") or info.get("name", topic_id),
                members=tuple(Member(_utc(row["published_at"]), row["source"],
                                     channels[row["content_item_id"]].channel if row["content_item_id"] in channels else None)
                              for row in members),
                event=majority_event([matched.get(row["document_id"], frozenset()) for row in members], events, share),
                flagged=analysis.get("flagged") if analysis else None))
        seeds = frozenset(channel.channel for channel in channels.values() if channel.seed and channel.channel)
        runs.append(RunSnapshot(run["_id"], _utc(run["evaluated_at"]), params, selected, seeds, tuple(topics)))
    return sorted(runs, key=lambda run: run.evaluated_at)


def write_report(output: Path, summary: Sequence[dict], detail: Sequence[dict], best: dict | None, budget: float) -> None:
    """Write `summary.csv`, `detections.csv` and `summary.json` into `output`."""

    output.mkdir(parents=True, exist_ok=True)
    write_csv(output / "summary.csv", [{key: value for key, value in row.items() if key != "first_detection_hours"} for row in summary])
    write_csv(output / "detections.csv", list(detail))
    reference = [row for row in summary if row["detector"] in ("old", "bertrend")]
    (output / "summary.json").write_text(json.dumps({"false_alarm_budget_per_day": budget, "best_new": best, "reference": reference},
                                                    ensure_ascii=False, indent=2, default=str), encoding="utf-8")


def _utc(value: datetime | str) -> datetime:
    """Return a timezone-aware UTC datetime; naive values are UTC as stored by the pipeline."""

    if isinstance(value, str):
        value = datetime.fromisoformat(value)
    return value if value.tzinfo else value.replace(tzinfo=timezone.utc)
