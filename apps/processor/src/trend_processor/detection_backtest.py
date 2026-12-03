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
from collections import Counter, defaultdict
from collections.abc import Iterable, Mapping, Sequence
from dataclasses import dataclass, field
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
# Only the production setting, for checks that do not re-choose detection parameters (scope gate, continuity).
PRODUCTION_GRID = {key: (getattr(DetectionParameters(), key),) for key in DEFAULT_GRID}
GRIDS = {"full": DEFAULT_GRID, "production": PRODUCTION_GRID}
# Ways to treat GENERAL-scoped topics (v0.4 round 0), scored on top of the default detection parameters
# rather than multiplied into the grid: the grid already fixed z, items, channels, mode and windows.
SCOPE_VARIANTS = ({"general_scope": "allow"}, {"general_scope": "block"},
                  {"general_scope": "raise", "general_z_threshold": 8.0}, {"general_scope": "raise", "general_z_threshold": 10.0},
                  {"general_scope": "raise", "general_z_threshold": 12.0})
ALLOW_VARIANT = "scope:general_scope=allow"
# Topic continuity ignores runs where an event has fewer matching clustered documents than this.
CONTINUITY_MIN_DOCUMENTS = 5
# A topic counts as holding an event in a run when it has at least this share of the event's documents.
CONTINUITY_HOLDER_SHARE = 0.2
# Share of a topic's members matching the event from which the main topic counts as the event's own topic.
CONTINUITY_OWN_PURITY = 0.5
# A continued topic whose current items overlap its previous members below this share is a suspect link.
SUSPECT_OVERLAP = 0.1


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
        scope: LLM topic scope (EVENT, GENERAL, NOISE; COMMERCIAL or CHITCHAT before v5), or None when not analyzed.
        scope_probabilities: LLM probability per scope, empty when not analyzed.
        event_counts: Members matching each event or control rule, for topic continuity.
        items: Content item IDs of the members, for matching quality across runs.
    """

    topic_id: str
    name: str
    members: tuple[Member, ...]
    event: str | None
    flagged: bool | None
    scope: str | None = None
    scope_probabilities: Mapping[str, float] = field(default_factory=dict)
    event_counts: Mapping[str, int] = field(default_factory=dict)
    items: frozenset[str] = frozenset()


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
                                       params=params, totals=totals[run.run_id], flagged=topic.flagged, scope=topic.scope)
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
                    grid: Mapping[str, Sequence[object]] = DEFAULT_GRID,
                    scope_variants: Sequence[Mapping[str, object]] = SCOPE_VARIANTS) -> tuple[list[dict], list[dict]]:
    """Run every detector on a series and score it.

    Args:
        runs: Series in increasing time.
        events: Events and controls.
        grid: Parameter grid of the new detector.
        scope_variants: GENERAL-scope settings scored on top of the default detection parameters,
            reported as `scope:<setting>` rows.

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
    base = DetectionParameters().model_dump()
    for variant in scope_variants:
        params = DetectionParameters.model_validate({**base, **variant})
        found = new_detections(runs, params, totals.get(params.baseline_days) or run_totals(runs, windows, params.baseline_days))
        detected = {key: value["decision"] == TRUE for key, value in found.items()}
        name = "scope:" + ",".join(f"{key}={value}" for key, value in variant.items())
        summary.append({"detector": name, **score(runs, detected, labels, events)})
        # The audit lists what a scope gate acts on, so it needs the detections that let every scope open.
        if variant.get("general_scope") == "allow":
            detail.extend({"detector": name, "run_id": key[0], "topic_id": key[1], **value} for key, value in found.items())
    names = {(run.run_id, topic.topic_id): (run.evaluated_at.isoformat(), topic.name, topic.scope) for run in runs for topic in run.topics}
    for row in detail:
        key = (row["run_id"], row["topic_id"])
        row["evaluated_at"], row["topic"], row["scope"], row["event"] = *names[key], labels.get(key)
    # Old and BERTrend rows carry fewer fields than new-detector rows; one CSV needs one column set.
    columns = list(dict.fromkeys(column for row in detail for column in row))
    return summary, [{column: row.get(column) for column in columns} for row in detail]


def scope_audit(runs: Sequence[RunSnapshot], detail: Sequence[dict]) -> list[dict]:
    """List every topic the new detector opens when GENERAL topics are allowed, for a human scope review.

    Uses the `scope:general_scope=allow` detections (production parameters with the scope gate open),
    so the list shows exactly the topics a scope gate acts on, events and ongoing subjects alike.

    Args:
        runs: Series in increasing time.
        detail: Detection rows from `evaluate_series`.

    Returns:
        One row per topic, most often detected first, with an empty `review_scope` column for the
        reviewer (EVENT, GENERAL or NOISE). Empty when the allow variant was not scored.
    """

    hits: dict[str, list[str]] = defaultdict(list)
    for row in detail:
        if row["detector"] == ALLOW_VARIANT and row.get("decision") == TRUE:
            hits[row["topic_id"]].append(row["evaluated_at"])
    latest: dict[str, TopicSnapshot] = {}
    for run in runs:
        for topic in run.topics:
            latest[topic.topic_id] = topic
    rows = []
    for topic_id, times in hits.items():
        topic = latest[topic_id]
        probabilities = ";".join(f"{name}={value:.2f}" for name, value in sorted(topic.scope_probabilities.items(), key=lambda item: -item[1]))
        rows.append({"topic_id": topic_id, "topic": topic.name, "event": topic.event, "scope": topic.scope,
                     "scope_probabilities": probabilities, "runs_detected": len(times), "first_detected": min(times),
                     "review_scope": ""})
    return sorted(rows, key=lambda row: (-row["runs_detected"], row["first_detected"]))


def topic_continuity(runs: Sequence[RunSnapshot], events: Sequence[Event],
                     min_documents: int = CONTINUITY_MIN_DOCUMENTS, holder_share: float = CONTINUITY_HOLDER_SHARE,
                     own_purity: float = CONTINUITY_OWN_PURITY) -> list[dict]:
    """Measure whether MATCH_TOPICS keeps each event in one topic ID across runs.

    Per run, the event's clustered documents (members matching its rule) are spread over topics;
    the main topic holds the most. A stable event keeps one main topic ID with a high share.

    Args:
        runs: Series in increasing time.
        events: Events and controls; only events are measured.
        min_documents: Runs with fewer matching clustered documents are skipped.
        holder_share: Share of the event's documents from which a topic counts as holding it.
        own_purity: Share of the main topic's members that match the event from which the topic is
            the event's own (not a general topic holding its first posts); changes after the first such
            run are what breaks a trend's lifecycle.

    Returns:
        One row per event: runs measured, distinct holding topics, distinct main topics, main
        topic changes between consecutive measured runs, the changes after the event first has its own
        topic (None if it never has), the median share of the main topic, and
        the run-length encoded sequence of main topics (first 8 characters of the ID, `id*runs`).
    """

    rows = []
    for event in events:
        if event.kind != "event":
            continue
        holders: set[str] = set()
        mains: list[str] = []
        shares: list[float] = []
        own_from: int | None = None
        for run in runs:
            counts = Counter({topic.topic_id: topic.event_counts.get(event.id, 0) for topic in run.topics})
            sizes = {topic.topic_id: len(topic.members) for topic in run.topics}
            total = sum(counts.values())
            if total < min_documents:
                continue
            main, top = counts.most_common(1)[0]
            if own_from is None and sizes[main] and top / sizes[main] >= own_purity:
                own_from = len(mains)
            mains.append(main)
            shares.append(top / total)
            holders.update(topic_id for topic_id, count in counts.items() if count / total >= holder_share)
        changes = sum(1 for previous, current in itertools.pairwise(mains) if previous != current)
        after_own = None if own_from is None else sum(
            1 for previous, current in itertools.pairwise(mains[own_from:]) if previous != current)
        sequence = " ".join(f"{topic_id[:8]}*{len(list(group))}" for topic_id, group in itertools.groupby(mains))
        rows.append({"event": event.id, "runs_measured": len(mains), "holding_topics": len(holders), "main_topics": len(set(mains)),
                     "main_topic_changes": changes, "changes_after_own_topic": after_own, "median_main_share": round(statistics.median(shares), 3) if shares else None,
                     "main_sequence": sequence})
    return rows


def match_quality(runs: Sequence[RunSnapshot], suspect_overlap: float = SUSPECT_OVERLAP) -> list[dict]:
    """Measure how MATCH_TOPICS linked topics run by run, independently of the matching mode.

    A topic that appeared before is continued; its overlap is the share of its current items that were
    its members at its previous appearance. A continued topic with almost no shared items was linked
    on something other than its content (the centroid failure measured in v0.4 round 0).

    Args:
        runs: Series in increasing time.
        suspect_overlap: Overlap below which a continued topic counts as a suspect link.

    Returns:
        One row per run after the first: topics, continued, new and vanished topics, the median and
        minimum overlap of continued topics, and the number of suspect links.
    """

    last_items: dict[str, frozenset[str]] = {}
    previous: set[str] = set()
    rows = []
    for index, run in enumerate(runs):
        current = {topic.topic_id for topic in run.topics}
        overlaps = [len(topic.items & last_items[topic.topic_id]) / len(topic.items)
                    for topic in run.topics if topic.topic_id in last_items and topic.items]
        if index:
            rows.append({"evaluated_at": run.evaluated_at.isoformat(), "topics": len(current),
                         "continued": len(overlaps), "new": sum(topic.topic_id not in last_items for topic in run.topics),
                         "vanished": len(previous - current),
                         "median_overlap": round(statistics.median(overlaps), 3) if overlaps else None,
                         "min_overlap": round(min(overlaps), 3) if overlaps else None,
                         "suspect_links": sum(overlap < suspect_overlap for overlap in overlaps)})
        for topic in run.topics:
            last_items[topic.topic_id] = topic.items
        previous = current
    return rows


def _parse_run_parameters(raw: Mapping[str, object]) -> ProcessingParameters:
    """Validate stored lab run parameters, ignoring retired keys such as `detection.z_cap`."""

    cleaned = dict(raw)
    detection = cleaned.get("detection")
    if isinstance(detection, Mapping) and "z_cap" in detection:
        cleaned["detection"] = {k: v for k, v in detection.items() if k != "z_cap"}
    return ProcessingParameters.model_validate(cleaned)


def load_series(db: Database, run_ids: Iterable[str], events: Sequence[Event], share: float, *,
                rows_by_run: Mapping[str, list[dict]] | None = None,
                text_matches: dict[str, frozenset[str]] | None = None) -> list[RunSnapshot]:
    """Read a lab series from MongoDB, in increasing evaluation time, labelling topics with events.

    Document texts are matched once and dropped: a series repeats the same documents in many runs,
    and keeping long texts (transcripts) for every run exhausts memory.

    Args:
        db: Lab database.
        run_ids: Runs of the series.
        events: Events and controls.
        share: Minimum share of matching members for a topic to match an event.
        rows_by_run: Topic assignment rows per run to use instead of `topic_assignments` (a `lab rematch`
            replay); topics then carry no stored analysis.
        text_matches: Cache of event matches per document, shared across calls on the same series.

    Returns:
        Snapshots ready for the detectors.
    """

    matched: dict[str, frozenset[str]] = {} if text_matches is None else text_matches
    # One string object per content item across all runs; a series repeats most items in every run.
    interned: dict[str, str] = {}
    runs = []
    for run in db[RUNS].find({"_id": {"$in": list(run_ids)}}):
        params = _parse_run_parameters(run["parameters"])
        selected = tuple(_utc(row["published_at"]) for row in db[RUN_DOCUMENTS].find({"run_id": run["_id"]}, projection={"published_at": 1}))
        if rows_by_run is not None:
            rows = rows_by_run.get(run["_id"], [])
        else:
            rows = list(db[ASSIGNMENTS].find({"run_id": run["_id"]}, projection={"topic_id": 1, "document_id": 1, "content_item_id": 1,
                                                                                   "source": 1, "published_at": 1}))
        channels = item_channels(db, sorted({row["content_item_id"] for row in rows}))
        unseen = [row["document_id"] for row in rows if row["document_id"] not in matched]
        for document in db[DOCUMENTS].find({"_id": {"$in": unseen}}, projection={"analysis_text": 1}):
            matched[document["_id"]] = matching_events(document.get("analysis_text") or "", events)
        grouped: dict[str, list[dict]] = defaultdict(list)
        for row in rows:
            grouped[row["topic_id"]].append(row)
        topic_rows = {} if rows_by_run is not None else {
            row["_id"]: row for row in db[TOPICS].find({"_id": {"$in": list(grouped)}}, projection={"name": 1, "analysis": 1})}
        topics = []
        for topic_id, members in sorted(grouped.items()):
            info = topic_rows.get(topic_id, {})
            analysis = {} if params.analysis_mode == "none" else info.get("analysis") or {}
            member_matches = [matched.get(row["document_id"], frozenset()) for row in members]
            topics.append(TopicSnapshot(
                topic_id=topic_id, name=analysis.get("name") or info.get("name", topic_id),
                members=tuple(Member(_utc(row["published_at"]), row["source"],
                                     channels[row["content_item_id"]].channel if row["content_item_id"] in channels else None)
                              for row in members),
                event=majority_event(member_matches, events, share),
                flagged=analysis.get("flagged") if analysis else None,
                scope=analysis.get("scope"), scope_probabilities=analysis.get("scope_probabilities") or {},
                event_counts=Counter(event_id for found in member_matches for event_id in found),
                items=frozenset(interned.setdefault(row["content_item_id"], row["content_item_id"]) for row in members)))
        seeds = frozenset(channel.channel for channel in channels.values() if channel.seed and channel.channel)
        runs.append(RunSnapshot(run["_id"], _utc(run["evaluated_at"]), params, selected, seeds, tuple(topics)))
    return sorted(runs, key=lambda run: run.evaluated_at)


def write_report(output: Path, summary: Sequence[dict], detail: Sequence[dict], best: dict | None, budget: float,
                 audit: Sequence[dict] = (), continuity: Sequence[dict] = (), matching: Sequence[dict] = ()) -> None:
    """Write `summary.csv`, `detections.csv`, `summary.json` and, when given, `scope-audit.csv`, `continuity.csv`
    and `matching.csv`."""

    output.mkdir(parents=True, exist_ok=True)
    if matching:
        write_csv(output / "matching.csv", list(matching))
    if audit:
        write_csv(output / "scope-audit.csv", list(audit))
    if continuity:
        write_csv(output / "continuity.csv", list(continuity))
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
