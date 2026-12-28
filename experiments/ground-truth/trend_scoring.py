"""Score a backtest series against the trend label set (pure functions, standard library only).

Terms (plan v0.8 section 3.17):
    population   Labeled documents present in a run's `run_documents`; present but without a topic
                 assignment counts as unclustered. Documents marked `unsure` are dropped everywhere.
    main topic   For one trend label, the topic holding most of its (run, document) pairs over the
                 series; chosen by `scoring.topic_scores`, so ties break the same way as the old scorer.
    coverage     ("gom ve") share of the label's pairs inside its main topic.
    purity       ("do thuan") share of the main topic's labeled pairs that carry the label.
    fragments    ("so manh") topics holding at least 10% of the label's pairs.
    tracked label  of a stored trend: the most common trend label among the labeled documents of its
                 topic in the opening run, kept only when it has at least 3 documents there and either
                 makes up at least 20% of them or the topic holds at least half of that label's labeled
                 documents present in the run (a small story inside a diluted topic still counts).
    detection    the earliest stored trend of the series namespace whose tracked label is the label;
                 delay is measured from the label's onset time in `expectations.json`. The main topic
                 is not used: a story can be opened on another topic than the one holding most of its
                 pairs over the whole series.
    false positive  a topic with at least one stored trend that has no tracked label. Topics are counted, not trends:
                 since the pipeline overhaul a topic that heats up again opens a new trend, which used to be a wave.
Pairs are pooled over every run of the series: a document present in several runs counts once per run,
so long-lived stories weigh by how long the system had to cluster them.
"""

from __future__ import annotations

import json
import math
import re
from collections import Counter
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path

from scoring import OUTLIER, LabeledDocument, adjusted_rand_index, normalized_mutual_information, topic_scores
from trend_taxonomy import NOISE_LABEL, TREND_LABELS, VN_TZ, format_iso_utc, is_in_backtest_window, parse_iso_utc

# `scoring.LabeledDocument` treats `out_of_scope` as non-target, which is exactly how `noise` must behave.
_OLD_JUNK_LABEL = "out_of_scope"
TRACK_MIN_DOCUMENTS = 3
TRACK_MIN_SHARE = 0.2
TRACK_MIN_RECALL = 0.5
ONSET_FROM_LABELS = "from_labels"
# Onset derived from labels: first Vietnam-time day reaching this share of the peak day (and at least
# ONSET_MIN_DAILY documents), at 00:00 VN. Used for stories whose brief timeline says "read from the data".
ONSET_PEAK_SHARE = 0.25
ONSET_MIN_DAILY = 3


@dataclass(frozen=True)
class TrendLabel:
    """One row of a trend `labels.jsonl`.

    Attributes:
        content_item_id: Item ID.
        label: One of `TREND_LABELS` or `NOISE_LABEL`.
        unsure: Whether the annotator was unsure (dropped from every metric).
        source: Platform.
        published_at: Publication time in UTC, or None.
    """

    content_item_id: str
    label: str
    unsure: bool
    source: str
    published_at: datetime | None


@dataclass(frozen=True)
class RunResult:
    """What one pipeline run did with the documents it selected.

    Attributes:
        run_id: Pipeline run.
        evaluated_at: Evaluation time T (UTC).
        present: Content item IDs in the run's `run_documents`.
        topic_of: Topic ID per assigned content item; unassigned items are absent.
    """

    run_id: str
    evaluated_at: datetime
    present: frozenset[str]
    topic_of: Mapping[str, str]


@dataclass(frozen=True)
class StoredTrend:
    """One stored trend of the series namespace.

    Attributes:
        trend_id: Trend ID.
        topic_id: Topic the trend was opened on.
        created_at: Opening time (UTC).
        created_by_run_id: Run that opened it.
        title: Display title, for the report only.
        status: Current or final lifecycle status, or None when not loaded.
        wave: Wave count reached by the trend, or None when not loaded.
        ended_at: End timestamp in UTC, or None while open or not loaded.
    """

    trend_id: str
    topic_id: str
    created_at: datetime
    created_by_run_id: str | None
    title: str | None = None
    status: str | None = None
    wave: int | None = None
    ended_at: datetime | None = None


def with_population(run: RunResult, reference: RunResult, mode: str) -> RunResult:
    """Change the population a run is scored on, to compare series that select posts differently.

    Args:
        run: Run to score.
        reference: Run of the other series at the same evaluation time.
        mode: `union` also counts the posts only the reference selected, as unclustered; `intersect` scores the posts
            both selected.

    Returns:
        The run with the new population.

    Raises:
        ValueError: The runs have different evaluation times, or the mode is unknown.
    """

    if run.evaluated_at != reference.evaluated_at:
        raise ValueError(f"runs {run.run_id} and {reference.run_id} evaluate different times")
    if mode not in ("union", "intersect"):
        raise ValueError(f"unknown population mode {mode}")
    present = run.present | reference.present if mode == "union" else run.present & reference.present
    return RunResult(run.run_id, run.evaluated_at, present, {item: topic for item, topic in run.topic_of.items() if item in present})


def parse_labels(rows: Sequence[Mapping]) -> dict[str, TrendLabel]:
    """Parse `labels.jsonl` rows of the trend set.

    Args:
        rows: Parsed JSON objects, one per content item.

    Returns:
        Labels keyed by content item ID.

    Raises:
        ValueError: A label is outside the taxonomy or an ID repeats.
    """

    allowed = {*TREND_LABELS, NOISE_LABEL}
    labels: dict[str, TrendLabel] = {}
    for row in rows:
        item_id, label = row["content_item_id"], row["label"]
        if label not in allowed:
            raise ValueError(f"label {label!r} of {item_id} is not in the trend taxonomy")
        if item_id in labels:
            raise ValueError(f"content item {item_id} is labeled twice")
        labels[item_id] = TrendLabel(item_id, label, bool(row.get("unsure", False)), row.get("source") or "unknown",
                                     parse_iso_utc(row.get("published_at")))
    return labels


VALID_TIERS = frozenset({"core", "micro"})
VALID_DOMAINS = frozenset({"NEWS", "DRAMA", "ECONOMY", "TECH", "ENTERTAINMENT", "SPORTS", "LIFESTYLE", "OTHER"})
VALID_SCOPES = frozenset({"EVENT", "GENERAL", "NOISE"})


def _normalize_benchmark_v21(raw: Mapping) -> dict:
    """Normalize a unified `benchmark.json` (schema 2.1+) into the scorer's table structure.

    Args:
        raw: Parsed JSON payload of `benchmark.json`.

    Returns:
        Normalized expectation table containing `trends`, `x_points`, `y_false_positives`,
        `known_extra_events`, `negative_controls`, and `meta`.

    Raises:
        ValueError: Required sections or domain/scope values are missing or invalid.
    """

    events = raw.get("events")
    if not isinstance(events, Mapping):
        raise ValueError("benchmark.json lacks an 'events' mapping")
    thresholds = raw.get("thresholds") or {}
    if "x_points" not in thresholds or "y_false_positives" not in thresholds:
        raise ValueError("benchmark.json lacks thresholds.x_points or thresholds.y_false_positives")
    trends: dict[str, dict] = {}
    for name, entry in events.items():
        clustering = entry.get("clustering") or {}
        det = entry.get("detection") or {}
        topic_analysis = entry.get("topic_analysis") or {}
        if topic_analysis:
            if topic_analysis.get("scope") not in VALID_SCOPES:
                raise ValueError(f"event {name} has invalid topic_analysis.scope {topic_analysis.get('scope')!r}")
            if topic_analysis.get("domain") not in VALID_DOMAINS:
                raise ValueError(f"event {name} has invalid topic_analysis.domain {topic_analysis.get('domain')!r}")
        trends[name] = {
            "tier": entry.get("tier", "core"),
            "required": entry.get("required", entry.get("tier", "core") == "core"),
            "coverage_min": clustering["coverage_min"],
            "purity_min": clustering["purity_min"],
            "fragments_max": clustering["fragments_max"],
            "detection": det.get("rule"),
            "onset": det.get("onset"),
            "lifecycle": entry.get("lifecycle"),
            "topic_analysis": topic_analysis,
            "trend_analysis": entry.get("trend_analysis") or {},
        }
    extras = list(raw.get("known_extra_events") or ())
    for item in extras:
        if not item.get("id") or not item.get("title_patterns"):
            raise ValueError(f"known_extra_events entry is incomplete: {item!r}")
    return {
        "schema_version": raw.get("schema_version", "2.1"),
        "meta": raw.get("meta") or {},
        "x_points": thresholds["x_points"],
        "y_false_positives": thresholds["y_false_positives"],
        "trends": trends,
        "known_extra_events": extras,
        "negative_controls": list(raw.get("negative_controls") or ()),
    }


def load_expectations(path: Path) -> dict:
    """Read and validate `benchmark.json` (v2.1+) or legacy `expectations.json` (v1/v2.0).

    Args:
        path: Path to a JSON file or a label-set directory (prefers `benchmark.json` over `expectations.json`).

    Returns:
        Normalized expectation table.

    Raises:
        ValueError: The table does not cover exactly the 14 trend labels or has invalid fields.
    """

    if path.is_dir():
        benchmark_file = path / "benchmark.json"
        path = benchmark_file if benchmark_file.exists() else path / "expectations.json"
    raw = json.loads(path.read_text(encoding="utf-8"))
    table = _normalize_benchmark_v21(raw) if "events" in raw else raw
    trends = table.get("trends", {})
    if set(trends) != set(TREND_LABELS):
        missing, extra = set(TREND_LABELS) - set(trends), set(trends) - set(TREND_LABELS)
        raise ValueError(f"expectations must cover the trend labels exactly (missing {sorted(missing)}, extra {sorted(extra)})")
    for name, entry in trends.items():
        for field in ("coverage_min", "purity_min", "fragments_max", "detection", "onset"):
            if field not in entry:
                raise ValueError(f"expectation {name} lacks {field}")
        if "tier" in entry and entry["tier"] not in VALID_TIERS:
            raise ValueError(f"expectation {name} has invalid tier {entry['tier']!r}")
        lifecycle = entry.get("lifecycle")
        if lifecycle is not None:
            for field in ("expected_waves", "expected_trends"):
                bounds = lifecycle.get(field)
                if bounds is not None and (not isinstance(bounds, list) or len(bounds) != 2 or bounds[0] > bounds[1]):
                    raise ValueError(f"expectation {name} has invalid lifecycle.{field} {bounds!r}")
        for facet in (entry.get("topic_analysis") or {}).get("required_facets") or ():
            if not facet.get("name") or not facet.get("patterns"):
                raise ValueError(f"expectation {name} has an incomplete required facet {facet!r}")
    for field in ("x_points", "y_false_positives"):
        if field not in table:
            raise ValueError(f"expectations lack {field}")
    return table


def load_known_extra_events(path: Path | None) -> list[dict]:
    """Read `known_extra_events.json` when present; return an empty list if absent.

    Args:
        path: Optional path to the known extra events file.

    Returns:
        Validated list of extra event descriptors (`id`, `title`, `title_patterns`).

    Raises:
        ValueError: The file exists but an event entry is missing `id` or `title_patterns`.
    """

    if path is None or not path.exists():
        return []
    payload = json.loads(path.read_text(encoding="utf-8"))
    events = payload.get("events", [])
    for entry in events:
        if not entry.get("id") or not entry.get("title_patterns"):
            raise ValueError(f"known extra event entry is incomplete: {entry!r}")
    return list(events)


def _match_title_patterns(title: str | None, entries: Sequence[Mapping]) -> str | None:
    """Return the first entry ID whose regex `title_patterns` match `title` (case-insensitive)."""

    if not title:
        return None
    for entry in entries:
        for pattern in entry.get("title_patterns") or ():
            if re.search(pattern, title, flags=re.IGNORECASE):
                return str(entry["id"])
    return None


def onset_from_labels(labels: Mapping[str, TrendLabel], label: str) -> datetime | None:
    """Derive an onset time from the daily curve of one label inside the backtest window.

    Args:
        labels: Parsed labels.
        label: Trend label.

    Returns:
        00:00 Vietnam time (as UTC) of the first day reaching `ONSET_PEAK_SHARE` of the peak day and
        `ONSET_MIN_DAILY` documents, or None when the label has no dated document in the window.
    """

    days = Counter(row.published_at.astimezone(VN_TZ).date() for row in labels.values()
                   if row.label == label and not row.unsure and is_in_backtest_window(row.published_at))
    if not days:
        return None
    threshold = max(ONSET_MIN_DAILY, math.ceil(ONSET_PEAK_SHARE * max(days.values())))
    first = min(day for day, count in days.items() if count >= threshold) if max(days.values()) >= threshold else min(days)
    return datetime(first.year, first.month, first.day, tzinfo=VN_TZ).astimezone(timezone.utc)


def resolve_onsets(expectations: Mapping, labels: Mapping[str, TrendLabel]) -> dict[str, datetime | None]:
    """Turn the onset field of every expectation into a UTC time.

    Args:
        expectations: Output of `load_expectations`.
        labels: Parsed labels (only used for `from_labels` onsets).

    Returns:
        Onset per trend label; None when the expectation has no onset.
    """

    onsets: dict[str, datetime | None] = {}
    for name, entry in expectations["trends"].items():
        onset = entry["onset"]
        onsets[name] = onset_from_labels(labels, name) if onset == ONSET_FROM_LABELS else parse_iso_utc(onset)
    return onsets


def pooled_documents(labels: Mapping[str, TrendLabel], runs: Sequence[RunResult]) -> list[LabeledDocument]:
    """Build one `scoring.LabeledDocument` per (run, labeled document present in that run).

    Args:
        labels: Parsed labels.
        runs: Runs of the series.

    Returns:
        Pairs without unsure documents; `noise` is mapped to the old scorer's junk label.
    """

    documents = []
    for run in runs:
        for item_id in sorted(run.present):
            row = labels.get(item_id)
            if row is None or row.unsure:
                continue
            documents.append(LabeledDocument(
                content_item_id=f"{run.run_id}:{item_id}", label=_OLD_JUNK_LABEL if row.label == NOISE_LABEL else row.label,
                sub_label=None, related_label=None, unsure=False, stratum="", weight=None, query_group=None,
                source=row.source, cluster=run.topic_of.get(item_id)))
    return documents


def label_scores(documents: Sequence[LabeledDocument]) -> dict[str, dict]:
    """Score every trend label against its main topic.

    Args:
        documents: Output of `pooled_documents`.

    Returns:
        Per trend label (all 14, even without documents): pairs, main topic, coverage, purity,
        fragments and clustered share.
    """

    scores = topic_scores(documents)
    result = {}
    for name in TREND_LABELS:
        entry = scores.get(name)
        if entry is None:
            result[name] = {"pairs": 0, "main_topic": None, "coverage": None, "purity": None, "fragments": 0, "clustered_share": None}
            continue
        result[name] = {"pairs": entry["documents"], "main_topic": entry["best_cluster"], "coverage": entry["recall"],
                        "purity": entry["precision"], "fragments": entry["fragments"], "clustered_share": entry["clustered_share"]}
    return result


def detection(profiles: Sequence[Mapping], label: str, onset: datetime | None) -> dict:
    """Describe whether and when a stored trend tracking the label was opened.

    Args:
        profiles: Output of `trend_profiles` (sorted by opening time).
        label: Trend label.
        onset: Onset time of the label, or None.

    Returns:
        Detected flag, trend ID, opening time and delay in hours (negative when it opened before the onset).
    """

    tracking = [profile for profile in profiles if profile["tracked_label"] == label]
    if not tracking:
        return {"detected": False, "trend_id": None, "opened_at": None, "delay_hours": None}
    first = min(tracking, key=lambda profile: (parse_iso_utc(profile["opened_at"]), profile["trend_id"]))
    opened_at = parse_iso_utc(first["opened_at"])
    delay = round((opened_at - onset).total_seconds() / 3600, 2) if onset is not None else None
    return {"detected": True, "trend_id": first["trend_id"], "opened_at": first["opened_at"], "delay_hours": delay}


def tracked_label(inside: Counter, in_run: Counter) -> tuple[str | None, float | None]:
    """Pick the trend label a topic tracks in one run.

    Args:
        inside: Label counts of the topic's labeled documents in the run.
        in_run: Label counts of every labeled document present in the run.

    Returns:
        The tracked label and its share of the topic's labeled documents, or (None, share of the most
        common trend label) when no label qualifies; (None, None) for a topic without trend labels.
    """

    trend_counts = sorted(((count, name) for name, count in inside.items() if name != NOISE_LABEL), key=lambda item: (-item[0], item[1]))
    if not trend_counts:
        return None, None
    count, name = trend_counts[0]
    share = round(count / sum(inside.values()), 4)
    recall = count / in_run[name]
    qualifies = count >= TRACK_MIN_DOCUMENTS and (share >= TRACK_MIN_SHARE or recall >= TRACK_MIN_RECALL)
    return (name if qualifies else None), share


def check_expectations(entry: Mapping, expectation: Mapping, *, detection_measured: bool) -> list[dict]:
    """Compare one label's scores with its expectation row.

    Args:
        entry: One value of `label_scores`, plus `detection` and optional `lifecycle` sections.
        expectation: Row of `expectations.json`.
        detection_measured: False when no trends were read (lab runs without a namespace); detection
            and lifecycle checks then report `met: None` and leave the denominator.

    Returns:
        Checks with name, target, value and met (True, False, or None when not measured).
    """

    checks = [
        {"check": "coverage", "target": f">= {expectation['coverage_min']}", "value": entry["coverage"],
         "met": entry["coverage"] is not None and entry["coverage"] >= expectation["coverage_min"]},
        {"check": "purity", "target": f">= {expectation['purity_min']}", "value": entry["purity"],
         "met": entry["purity"] is not None and entry["purity"] >= expectation["purity_min"]},
        {"check": "fragments", "target": f"<= {expectation['fragments_max']}", "value": entry["fragments"],
         "met": entry["main_topic"] is not None and entry["fragments"] <= expectation["fragments_max"]},
    ]
    rule = expectation["detection"]
    if rule is not None:
        found = entry["detection"]
        if "max_delay_hours" in rule:
            target = f"delay <= {rule['max_delay_hours']}h"
            met = found["detected"] and found["delay_hours"] is not None and found["delay_hours"] <= rule["max_delay_hours"]
        else:
            target = f"opened before {rule['before']}"
            met = found["detected"] and parse_iso_utc(found["opened_at"]) <= parse_iso_utc(rule["before"])
        checks.append({"check": "detection", "target": target, "value": found["delay_hours"] if found["detected"] else None,
                       "met": bool(met) if detection_measured else None})
    lifecycle_rule = expectation.get("lifecycle")
    if lifecycle_rule is not None:
        lc = entry.get("lifecycle") or {}
        max_dups = lifecycle_rule.get("max_duplicate_trends")
        if max_dups is not None:
            trend_count = lc.get("trend_count", 0)
            checks.append({"check": "duplicate_trends", "target": f"<= {max_dups}", "value": trend_count,
                           "met": (trend_count <= max_dups) if detection_measured else None})
        wave_bounds = lifecycle_rule.get("expected_waves")
        max_wave = lc.get("max_wave")
        if wave_bounds is not None and max_wave is not None:
            lo, hi = wave_bounds
            checks.append({"check": "waves", "target": f"{lo}..{hi}", "value": max_wave,
                           "met": (lo <= max_wave <= hi) if detection_measured else None})
        trend_bounds = lifecycle_rule.get("expected_trends")
        if trend_bounds is not None:
            # An event that opened no trend already fails detection, so only an actual trend is judged here.
            per_topic = lc.get("trends_per_topic")
            checks.append({"check": "trends_per_topic", "target": f"{trend_bounds[0]}..{trend_bounds[1]}", "value": per_topic,
                           "met": (trend_bounds[0] <= per_topic <= trend_bounds[1]) if detection_measured and per_topic is not None else None})
    required = (expectation.get("topic_analysis") or {}).get("required_facets")
    if required:
        names = entry.get("facet_names")
        missing = [facet["name"] for facet in required
                   if not any(re.search(pattern, name, re.IGNORECASE) for name in names or () for pattern in facet["patterns"])]
        checks.append({"check": "facets", "target": ", ".join(facet["name"] for facet in required),
                       "value": None if names is None else list(names), "met": None if names is None else not missing})
    return checks


def lifecycle_summary(profiles: Sequence[Mapping], label: str) -> dict:
    """Summarize stored trend count, waves and final statuses tracking one label.

    Args:
        profiles: Output of `trend_profiles`.
        label: Trend label.

    Returns:
        `trend_count` (topics with a trend on the label, so two of them are duplicates), `max_wave` (hot periods of one
        topic, None without a trend), `trends_per_topic` (most trends stored on one topic, None without a trend), and `statuses`.
    """

    tracking = [profile for profile in profiles if profile["tracked_label"] == label]
    periods = Counter(profile["topic_id"] for profile in tracking)
    # Before the overhaul one trend counted its waves; since then every hot period of a topic is its own trend.
    waves = [max(profile.get("wave") or 0, periods[profile["topic_id"]]) for profile in tracking]
    statuses = [profile["status"] for profile in tracking if profile.get("status") is not None]
    return {"trend_count": len(periods), "max_wave": max(waves) if waves else None,
            "trends_per_topic": max(periods.values()) if periods else None, "statuses": statuses}


def trend_profiles(trends: Sequence[StoredTrend], labels: Mapping[str, TrendLabel], runs: Sequence[RunResult], *,
                   extra_events: Sequence[Mapping] = (), negative_controls: Sequence[Mapping] = ()) -> list[dict]:
    """Describe the labeled make-up of every stored trend's topic in its opening run.

    Args:
        trends: Stored trends of the series namespace.
        labels: Parsed labels.
        runs: Runs of the series.
        extra_events: Optional known valid micro-events (`known_extra_events.json`) excluded from false positives.
        negative_controls: Optional GENERAL container patterns (`expectations.json`) flagged on match.

    Returns:
        Per trend: labeled documents, majority label, noise share, tracked label and its share,
        optional extra-event/negative-control matches, lifecycle metadata, and false-positive flag.
    """

    by_run = {run.run_id: run for run in runs}
    profiles = []
    for trend in sorted(trends, key=lambda trend: (trend.created_at, trend.trend_id)):
        run = by_run.get(trend.created_by_run_id or "")
        present = [labels[item_id] for item_id in run.present if item_id in labels and not labels[item_id].unsure] if run else []
        members = [labels[item_id] for item_id, topic in run.topic_of.items()
                   if topic == trend.topic_id and item_id in labels and not labels[item_id].unsure] if run else []
        counts = Counter(row.label for row in members)
        noise_share = round(counts[NOISE_LABEL] / len(members), 4) if members else None
        majority = sorted(counts.items(), key=lambda item: (-item[1], item[0]))[0][0] if counts else None
        tracked, tracked_share = tracked_label(counts, Counter(row.label for row in present))
        extra_id = _match_title_patterns(trend.title, extra_events) if tracked is None else None
        neg_id = _match_title_patterns(trend.title, negative_controls) if tracked is None and extra_id is None else None
        if extra_id is not None:
            noise_share = None  # The labels call every extra event noise, so the share would only repeat that.
        is_fp = None if not members else (tracked is None and extra_id is None)
        profile = {"trend_id": trend.trend_id, "topic_id": trend.topic_id, "opened_at": format_iso_utc(trend.created_at),
                   "title": trend.title, "labeled": len(members), "majority": majority, "noise_share": noise_share,
                   "tracked_label": tracked, "tracked_share": tracked_share, "extra_event": extra_id,
                   "negative_control": neg_id, "false_positive": is_fp}
        if trend.status is not None:
            profile["status"] = trend.status
        if trend.wave is not None:
            profile["wave"] = trend.wave
        if trend.ended_at is not None:
            profile["ended_at"] = format_iso_utc(trend.ended_at)
        profiles.append(profile)
    return profiles


def run_summary(run: RunResult, labels: Mapping[str, TrendLabel]) -> dict:
    """Count one run's labeled population and its partition agreement on trend documents.

    Args:
        run: One run.
        labels: Parsed labels.

    Returns:
        Population, unsure dropped, unclustered counts, trend documents and ARI/NMI on them.
    """

    labeled = [labels[item_id] for item_id in sorted(run.present) if item_id in labels]
    sure = [row for row in labeled if not row.unsure]
    trend_rows = [row for row in sure if row.label != NOISE_LABEL]
    truth = [row.label for row in trend_rows]
    predicted = [run.topic_of.get(row.content_item_id, OUTLIER) for row in trend_rows]
    return {"run_id": run.run_id, "evaluated_at": format_iso_utc(run.evaluated_at), "population": len(sure),
            "unsure_dropped": len(labeled) - len(sure),
            "unclustered": sum(row.content_item_id not in run.topic_of for row in sure),
            "trend_documents": len(trend_rows),
            "trend_unclustered": sum(row.content_item_id not in run.topic_of for row in trend_rows),
            "ari": round(adjusted_rand_index(truth, predicted), 4) if trend_rows else None,
            "nmi": round(normalized_mutual_information(truth, predicted), 4) if trend_rows else None}


def score_series(labels: Mapping[str, TrendLabel], runs: Sequence[RunResult], trends: Sequence[StoredTrend] | None,
                 expectations: Mapping, *, extra_events: Sequence[Mapping] = (),
                 facets: Mapping[str, Sequence[str]] | None = None) -> dict:
    """Score a series of runs against the trend labels and the expectation table.

    Args:
        labels: Parsed labels.
        runs: Runs of the series, any order.
        trends: Stored trends of the series namespace, or None when detection cannot be measured.
        expectations: Output of `load_expectations`.
        extra_events: Optional list from `load_known_extra_events` (excluded from false positives).
        facets: Facet names per topic, or None when the series ran without content facets.

    Returns:
        Report with per-label scores and checks, core expectations met, optional micro-events summary,
        false positives, negative-control violations, pooled ARI/NMI on trend documents and per-run summaries.
    """

    runs = sorted(runs, key=lambda run: run.evaluated_at)
    measured = trends is not None
    stored = list(trends or [])
    effective_extras = tuple(extra_events) if extra_events else tuple(expectations.get("known_extra_events") or ())
    negative_controls = expectations.get("negative_controls") or ()
    onsets = resolve_onsets(expectations, labels)
    documents = pooled_documents(labels, runs)
    per_label = label_scores(documents)
    profiles = trend_profiles(stored, labels, runs, extra_events=effective_extras, negative_controls=negative_controls) if measured else []
    met_total, checked_total, core_labels_total, core_all_met = 0, 0, 0, 0
    micro_labeled_names: list[str] = []
    micro_labeled_detected: list[str] = []
    for name, entry in per_label.items():
        exp = expectations["trends"][name]
        tier = exp.get("tier", "core")
        entry["tier"] = tier
        entry["onset"] = format_iso_utc(onsets[name])
        entry["detection"] = detection(profiles, name, onsets[name])
        entry["lifecycle"] = lifecycle_summary(profiles, name)
        if facets is not None and entry["main_topic"] is not None:
            entry["facet_names"] = list(facets.get(entry["main_topic"], ()))
        entry["checks"] = check_expectations(entry, exp, detection_measured=measured)
        judged = [check for check in entry["checks"] if check["met"] is not None]
        entry["met"] = sum(check["met"] for check in judged)
        entry["checked"] = len(judged)
        entry["all_met"] = entry["met"] == entry["checked"]
        if tier == "core":
            core_labels_total += 1
            met_total += entry["met"]
            checked_total += entry["checked"]
            if entry["all_met"]:
                core_all_met += 1
        else:
            micro_labeled_names.append(name)
            if entry["detection"]["detected"]:
                micro_labeled_detected.append(name)
    scored = [document for document in documents if document.is_target]
    truth = [document.label for document in scored]
    predicted = [document.cluster or OUTLIER for document in scored]
    unsure = sum(row.unsure for row in labels.values())
    extra_detected = sorted({profile["extra_event"] for profile in profiles if profile.get("extra_event")})
    neg_violations = sorted({profile["negative_control"] for profile in profiles if profile.get("negative_control")})
    extra_fp_excluded = sum(profile.get("extra_event") is not None for profile in profiles) if measured else None
    return {
        "runs": len(runs),
        "first_evaluated_at": format_iso_utc(runs[0].evaluated_at) if runs else None,
        "last_evaluated_at": format_iso_utc(runs[-1].evaluated_at) if runs else None,
        "labels": {"documents": len(labels), "unsure_dropped": unsure,
                   "by_label": dict(sorted(Counter(row.label for row in labels.values() if not row.unsure).items()))},
        "pairs": len(documents),
        "detection_measured": measured,
        "expectations_met": {"met": met_total, "checked": checked_total,
                             "percent": round(100 * met_total / checked_total, 2) if checked_total else None,
                             "labels_all_met": core_all_met,
                             "labels_scored": core_labels_total},
        "micro_events": {"labeled_detected": sorted(micro_labeled_detected),
                         "labeled_total": len(micro_labeled_names),
                         "extra_detected": extra_detected,
                         "extra_total": len(effective_extras),
                         "total_detected": len(micro_labeled_detected) + len(extra_detected),
                         "total_known": len(micro_labeled_names) + len(effective_extras)},
        "false_positives": {"count": len({profile["topic_id"] for profile in profiles if profile["false_positive"] is True}) if measured else None,
                            "extra_valid_events": extra_fp_excluded,
                            "unknown": sum(profile["false_positive"] is None for profile in profiles) if measured else None,
                            "trends": len(profiles) if measured else None},
        "negative_control_violations": neg_violations if measured else None,
        "partition": {"pairs": len(scored), "ari": round(adjusted_rand_index(truth, predicted), 4) if scored else None,
                      "nmi": round(normalized_mutual_information(truth, predicted), 4) if scored else None},
        "trends_by_label": per_label,
        "stored_trends": profiles,
        "per_run": [run_summary(run, labels) for run in runs],
        "thresholds": {"x_points": expectations["x_points"], "y_false_positives": expectations["y_false_positives"]},
    }


def parameter_summary(parameters: Sequence[Mapping]) -> dict:
    """Summarize the processing parameters of a series' runs for its report.

    A series reads the live configuration at each run, so a configuration change in the middle of a series
    makes its runs differ; `changed` exposes that instead of hiding it behind the first run's values.

    Args:
        parameters: The stored `parameters` of each run, in run order (nested sections allowed).

    Returns:
        `{"first": flat parameters of the first run, "changed": {key: distinct values in run order}}`;
        `changed` only holds keys whose value differs between runs. Empty input gives empty sections.
    """

    flat = [_flatten(entry) for entry in parameters]
    if not flat:
        return {"first": {}, "changed": {}}
    changed: dict[str, list] = {}
    for key in sorted(set().union(*flat)):
        values: list = []
        for entry in flat:
            value = entry.get(key)
            if value not in values:
                values.append(value)
        if len(values) > 1:
            changed[key] = values
    return {"first": dict(sorted(flat[0].items())), "changed": changed}


def _flatten(values: Mapping, prefix: str = "") -> dict:
    """Flatten nested parameter sections into dotted keys (`detection.z_threshold`); times become ISO strings."""

    out: dict = {}
    for key, value in values.items():
        if isinstance(value, Mapping):
            out.update(_flatten(value, f"{prefix}{key}."))
        elif isinstance(value, datetime):
            out[f"{prefix}{key}"] = format_iso_utc(value if value.tzinfo else value.replace(tzinfo=timezone.utc))
        else:
            out[f"{prefix}{key}"] = value
    return out


def compare(baseline: Mapping, candidate: Mapping) -> dict:
    """Apply the plan's decision rule to two series reports.

    A candidate wins when its share of expectations met rises by at least X points, no label that met all
    its expectations in the baseline loses one, and false positives rise by at most Y (unknown when either
    side did not measure detection).

    Args:
        baseline: Report of the current configuration.
        candidate: Report of the changed configuration.

    Returns:
        Point gain, labels that regressed, false-positive increase and the verdict flags.
    """

    x, y = baseline["thresholds"]["x_points"], baseline["thresholds"]["y_false_positives"]
    before, after = baseline["expectations_met"]["percent"], candidate["expectations_met"]["percent"]
    gain = round(after - before, 2) if before is not None and after is not None else None
    regressed = sorted(name for name, entry in baseline["trends_by_label"].items()
                       if entry.get("tier", "core") == "core"
                       and entry["all_met"] and not candidate["trends_by_label"][name]["all_met"])
    fp_before, fp_after = baseline["false_positives"]["count"], candidate["false_positives"]["count"]
    fp_increase = fp_after - fp_before if fp_before is not None and fp_after is not None else None
    return {"points_gained": gain, "x_points": x, "regressed_labels": regressed, "false_positive_increase": fp_increase,
            "y_false_positives": y,
            "accept": gain is not None and gain >= x and not regressed and fp_increase is not None and fp_increase <= y}


def format_table(report: Mapping) -> str:
    """Render a series report as a plain-text table.

    Args:
        report: Output of `score_series` (optionally with `name` and `namespace`).

    Returns:
        Multi-line table: one row per trend label, then the global numbers.
    """

    lines = [f"series {report.get('name', '-')}  runs={report['runs']}  {report['first_evaluated_at']} .. {report['last_evaluated_at']}  "
             f"pairs={report['pairs']}  unsure dropped={report['labels']['unsure_dropped']}"]
    lines.append(f"{'label':<20}{'tier':<6}{'pairs':>7}{'cover':>8}{'purity':>8}{'frags':>6}{'delay h':>9}  {'met':>5}  main topic")
    for name, entry in report["trends_by_label"].items():
        tier = entry.get("tier", "core")
        cells = [f"{entry[key]:.3f}" if entry[key] is not None else "-" for key in ("coverage", "purity")]
        found = entry["detection"]
        delay = "-" if not found["detected"] else (f"{found['delay_hours']:.1f}" if found["delay_hours"] is not None else "yes")
        failed = [check["check"] for check in entry["checks"] if check["met"] is False]
        lines.append(f"{name:<20}{tier:<6}{entry['pairs']:>7}{cells[0]:>8}{cells[1]:>8}{entry['fragments']:>6}{delay:>9}  "
                     f"{entry['met']}/{entry['checked']:<3}  {(entry['main_topic'] or '-')[:8]}"
                     + (f"  missed: {', '.join(failed)}" if failed else ""))
    met = report["expectations_met"]
    scored_labels = met.get("labels_scored", len(TREND_LABELS))
    lines.append(f"expectations met: {met['met']}/{met['checked']} = {met['percent']}%  labels fully met: {met['labels_all_met']}/{scored_labels}"
                 + ("" if report["detection_measured"] else "  (detection not measured: no trend namespace)"))
    micro = report.get("micro_events")
    if micro and micro.get("total_known"):
        lines.append(f"micro events detected: {micro['total_detected']}/{micro['total_known']} "
                     f"(labeled {len(micro['labeled_detected'])}/{micro['labeled_total']}, "
                     f"extra {len(micro['extra_detected'])}/{micro['extra_total']})")
    fp = report["false_positives"]
    if report["detection_measured"]:
        extra_note = f", extra valid {fp['extra_valid_events']}" if fp.get("extra_valid_events") else ""
        lines.append(f"false positives: {fp['count']} of {fp['trends']} stored trends (unknown {fp['unknown']}{extra_note})")
        if report.get("negative_control_violations"):
            lines.append(f"negative control violations: {', '.join(report['negative_control_violations'])}")
    lines.append(f"partition on {report['partition']['pairs']} trend pairs: ARI={report['partition']['ari']} NMI={report['partition']['nmi']}")
    return "\n".join(lines)

