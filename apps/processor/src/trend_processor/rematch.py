"""Replay only MATCH_TOPICS over the stored clusters of a lab series, in memory, for fast matching experiments.

Clustering does not depend on topics: the same documents and seed give the same clusters whatever the
matching mode. A finished series therefore holds everything a matching experiment needs (`run_clusters`
and the cluster labels in `run_documents`), and replaying the matcher on it takes seconds instead of
re-running the whole pipeline. Nothing is written to MongoDB; topics get the IDs MATCH_TOPICS would give.
"""

from __future__ import annotations

import itertools
import statistics
from collections import Counter, defaultdict
from collections.abc import Iterable, Mapping, Sequence
from dataclasses import dataclass, field, replace
from datetime import datetime, timedelta, timezone

import numpy as np
from pymongo.database import Database

from trend_processor.detection_backtest import (
    CONTINUITY_MIN_DOCUMENTS,
    Event,
    RunSnapshot,
    new_detections,
    run_totals,
)
from trend_processor.processing.detection import TRUE
from trend_processor.processing.embedding import from_binary
from trend_processor.processing.matching import (
    CandidateTopic,
    centred,
    join_split_clusters,
    match_by_shared_items,
    match_clusters,
    new_topic_id,
    shared_item_pairs,
)
from trend_processor.storage.processing import (
    ASSIGNMENTS,
    RUN_CLUSTERS,
    RUN_DOCUMENTS,
    TOPIC_ANALYSES,
    TOPICS,
)

RUNS = "pipeline_runs"
MODES = ("centroid", "shared_items")


@dataclass(frozen=True)
class RematchSetting:
    """One matching configuration to replay.

    The three optional knobs are the v0.7 round 2 experiments (docs/v0.7.0-plan.md, T2 and T4); they
    only apply to `shared_items` mode.

    Attributes:
        mode: `centroid` or `shared_items`.
        threshold: Cosine threshold (centroid mode).
        min_overlap: Minimum overlap (shared_items mode).
        join_overlap: Many-to-one: a cluster left unmatched by the one-to-one pass joins the topic it
            shares the most items with when that topic was already taken this run and the overlap
            reaches this value; None keeps one-to-one.
        supersede_share: A candidate topic not continued this run is retired (SUPERSEDED) when at least
            this share of its items now sit in one continued topic; None never retires.
        anchor_min: Meaning anchor: a cluster may continue a topic only when the centred cosine between
            the cluster and the topic's centroid at birth reaches this value; None disables it.
        join_min_cos: A joining cluster also needs this centred cosine to the cluster that kept the topic
            this run (a split half looks like its sibling); None skips the check.
        join_union: True stores the items and centroid of every cluster of the topic; False keeps only
            the cluster that kept the topic, so joined clusters cannot grow the topic for later runs.
        owner: Which candidate owns an item several candidates list (plan v0.7 section 3.11): ``id``
            (smallest topic ID, the pipeline rule), ``recent`` (seen last) or ``oldest`` (created first).
    """

    mode: str
    threshold: float = 0.75
    min_overlap: float = 0.3
    join_overlap: float | None = None
    supersede_share: float | None = None
    anchor_min: float | None = None
    join_min_cos: float | None = None
    join_union: bool = True
    owner: str = "id"

    @property
    def name(self) -> str:
        """Return a short label such as `shared_items:min_overlap=0.3,join=0.5`."""

        if self.mode == "centroid":
            return f"centroid:threshold={self.threshold:g}"
        extras = [f"{key}={value:g}" for key, value in (("join", self.join_overlap), ("supersede", self.supersede_share),
                                                         ("anchor", self.anchor_min), ("join_cos", self.join_min_cos))
                  if value is not None]
        if not self.join_union:
            extras.append("no_union")
        if self.owner != "id":
            extras.append(f"owner={self.owner}")
        return ",".join([f"shared_items:min_overlap={self.min_overlap:g}", *extras])

    @property
    def extended(self) -> bool:
        """Return True when a round 2 knob is set."""

        return (any(value is not None for value in (self.join_overlap, self.supersede_share, self.anchor_min, self.join_min_cos))
                or not self.join_union or self.owner != "id")


def owner_recency(times: Mapping[str, tuple[datetime, datetime]], rule: str) -> dict[str, str] | None:
    """Build the `item_owners` ordering key of a replay's candidates for one owner rule.

    Args:
        times: ``(created_at, last_seen)`` per candidate topic ID.
        rule: ``id`` (None: smallest topic ID), ``recent`` (seen last wins) or ``oldest`` (created first wins).

    Returns:
        Sortable key per topic ID, where the higher key owns the item; None for ``id``.

    Raises:
        ValueError: Unknown rule.
    """

    if rule == "id":
        return None
    if rule == "recent":
        return {topic_id: last_seen.isoformat() for topic_id, (_created, last_seen) in times.items()}
    if rule == "oldest":
        # Earlier creation must sort higher: invert the timestamp into a fixed-width, non-negative number.
        return {topic_id: f"{1e11 - created.timestamp():016.3f}" for topic_id, (created, _seen) in times.items()}
    raise ValueError(f"unknown owner rule: {rule}")


@dataclass(frozen=True)
class StoredCluster:
    """One cluster of a stored run.

    Attributes:
        label: Cluster label.
        centroid: Stored centroid.
        rows: Member rows (`document_id`, `content_item_id`, `source`, `published_at`).
    """

    label: int
    centroid: np.ndarray
    rows: tuple[dict, ...]


@dataclass(frozen=True)
class StoredRun:
    """The clusters of one run of a series.

    Attributes:
        run_id: Lab run ID.
        evaluated_at: Evaluation time T.
        max_item_age_hours: Candidate age limit of the run.
        clusters: Clusters ordered by label.
    """

    run_id: str
    evaluated_at: datetime
    max_item_age_hours: int
    clusters: tuple[StoredCluster, ...]


@dataclass
class _TopicState:
    """A replayed topic as MATCH_TOPICS would store it, plus its centred centroid at birth (anchor)."""

    centroid: np.ndarray
    items: frozenset[str]
    last_seen: datetime
    created_at: datetime
    anchor: np.ndarray | None = None


@dataclass
class RematchResult:
    """Outcome of one replay.

    Attributes:
        assigned: Topic ID per cluster label, per run ID.
        superseded: Retired topic ID -> (run ID, topic ID that took its items).
        joined: Clusters that joined an already taken topic (many-to-one), per run ID.
    """

    assigned: dict[str, dict[int, str]] = field(default_factory=dict)
    superseded: dict[str, tuple[str, str]] = field(default_factory=dict)
    joined: dict[str, int] = field(default_factory=dict)


def load_clusters(db: Database, run_ids: Iterable[str]) -> list[StoredRun]:
    """Read the stored clusters of a series, in increasing evaluation time.

    Args:
        db: Lab database.
        run_ids: Runs of the series.

    Returns:
        One stored run per run that has clusters.
    """

    runs = []
    for run in db[RUNS].find({"_id": {"$in": list(run_ids)}}, projection={"evaluated_at": 1, "parameters.max_item_age_hours": 1}):
        members: dict[int, list[dict]] = {}
        for row in db[RUN_DOCUMENTS].find({"run_id": run["_id"], "cluster_label": {"$gte": 0}},
                                          projection={"_id": 0, "document_id": 1, "content_item_id": 1, "source": 1,
                                                      "published_at": 1, "cluster_label": 1}).sort("document_id", 1):
            members.setdefault(row.pop("cluster_label"), []).append(row)
        clusters = tuple(StoredCluster(row["label"], from_binary(bytes(row["centroid"])), tuple(members.get(row["label"], ())))
                         for row in db[RUN_CLUSTERS].find({"run_id": run["_id"]}, projection={"label": 1, "centroid": 1}).sort("label", 1))
        runs.append(StoredRun(run["_id"], _aware(run["evaluated_at"]), int(run["parameters"]["max_item_age_hours"]), clusters))
    return sorted(runs, key=lambda stored: stored.evaluated_at)


def series_mean(runs: Sequence[StoredRun]) -> np.ndarray:
    """Return the mean of every cluster centroid of a series, used to centre vectors.

    Raw centroids of unrelated topics are 0.91-0.96 alike (v0.4 round 0); centring removes the shared
    direction so cosine separates subjects.

    Args:
        runs: Stored runs.

    Returns:
        Mean centroid; zeros when the series has no cluster.
    """

    vectors = [cluster.centroid for run in runs for cluster in run.clusters]
    return np.mean(np.stack(vectors), axis=0) if vectors else np.zeros(1, dtype=np.float32)


def rematch(runs: Sequence[StoredRun], setting: RematchSetting) -> dict[str, dict[int, str]]:
    """Replay MATCH_TOPICS over a series with one matching setting.

    Args:
        runs: Stored runs in increasing time.
        setting: Matching setting.

    Returns:
        Topic ID per cluster label, per run ID.

    Raises:
        ValueError: Unknown matching mode, or a round 2 knob with centroid mode.
    """

    return rematch_detail(runs, setting).assigned


def rematch_detail(runs: Sequence[StoredRun], setting: RematchSetting) -> RematchResult:
    """Replay MATCH_TOPICS over a series and report retired and joined topics too.

    Candidates follow `candidate_topics`: topics seen within the run's item-age limit, created no later
    than T and not retired; a matched topic takes the items of all its clusters and their size-weighted
    centroid, as MATCH_TOPICS stores one cluster.

    Args:
        runs: Stored runs in increasing time.
        setting: Matching setting.

    Returns:
        Assignments, superseded topics and many-to-one joins.

    Raises:
        ValueError: Unknown matching mode, or a round 2 knob with centroid mode.
    """

    if setting.mode not in MODES:
        raise ValueError(f"unknown matching mode {setting.mode!r}")
    if setting.mode == "centroid" and setting.extended:
        raise ValueError("join, supersede and anchor need shared_items mode")
    mean = series_mean(runs) if setting.anchor_min is not None else None
    topics: dict[str, _TopicState] = {}
    result = RematchResult()
    for run in runs:
        since = run.evaluated_at - timedelta(hours=run.max_item_age_hours)
        candidates = sorted(topic_id for topic_id, state in topics.items()
                            if state.last_seen >= since and state.created_at <= run.evaluated_at and topic_id not in result.superseded)
        items = {cluster.label: frozenset(row["content_item_id"] for row in cluster.rows) for cluster in run.clusters}
        centroids = {cluster.label: cluster.centroid for cluster in run.clusters}
        primary: dict[str, int] = {}
        if setting.mode == "centroid":
            chosen = {match.label: match.topic_id for match in
                      match_clusters(centroids, [CandidateTopic(topic_id, topics[topic_id].centroid) for topic_id in candidates],
                                     threshold=setting.threshold, run_id=run.run_id)}
        elif not setting.extended:
            chosen = {match.label: match.topic_id for match in
                      match_by_shared_items(items, {topic_id: topics[topic_id].items for topic_id in candidates},
                                            min_overlap=setting.min_overlap, run_id=run.run_id)}
        else:
            chosen = _extended_match(run, items, centroids, topics, candidates, setting, mean, result, primary)
        _store(run, chosen, items, centroids, topics, mean, None if setting.join_union else primary)
        if setting.supersede_share is not None:
            _supersede(run, chosen, candidates, topics, setting.supersede_share, result)
        result.assigned[run.run_id] = chosen
    return result


def _extended_match(run: StoredRun, items: Mapping[int, frozenset[str]], centroids: Mapping[int, np.ndarray],
                    topics: Mapping[str, _TopicState], candidates: Sequence[str], setting: RematchSetting,
                    mean: np.ndarray | None, result: RematchResult, primary: dict[str, int]) -> dict[int, str]:
    """Match one run with the anchor and many-to-one knobs; unmatched clusters become new topics.

    `primary` receives, per continued topic, the cluster that kept it in the one-to-one pass.
    """

    recency = owner_recency({topic_id: (topics[topic_id].created_at, topics[topic_id].last_seen) for topic_id in candidates}, setting.owner)
    pairs = shared_item_pairs(items, {topic_id: topics[topic_id].items for topic_id in candidates}, min_overlap=setting.min_overlap,
                              recency=recency)
    if setting.anchor_min is not None and mean is not None:
        pairs = [pair for pair in pairs
                 if float(centred(centroids[pair[2]], mean) @ topics[pair[3]].anchor) >= setting.anchor_min]
    chosen: dict[int, str] = {}
    used: set[str] = set()
    for _count, _overlap, label, topic_id in pairs:
        if label not in chosen and topic_id not in used:
            chosen[label] = topic_id
            used.add(topic_id)
            primary[topic_id] = label
    if setting.join_overlap is not None:
        # Same join as MATCH_TOPICS: the cosine guard centres on the mean centroid of the run.
        joins = join_split_clusters(pairs, chosen, primary, centroids, join_min_overlap=setting.join_overlap,
                                    join_min_cos=setting.join_min_cos)
        chosen.update(joins)
        result.joined[run.run_id] = len(joins)
    return {label: chosen.get(label, new_topic_id(run.run_id, label)) for label in sorted(items)}


def _store(run: StoredRun, chosen: Mapping[int, str], items: Mapping[int, frozenset[str]], centroids: Mapping[int, np.ndarray],
           topics: dict[str, _TopicState], mean: np.ndarray | None, primary: Mapping[str, int] | None = None) -> None:
    """Write the run's topics: union of their clusters' items and size-weighted centroid.

    With `primary`, a topic keeps only the items and centroid of the cluster that kept it.
    """

    by_topic: dict[str, list[int]] = defaultdict(list)
    for label, topic_id in chosen.items():
        by_topic[topic_id].append(label)
    if primary is not None:
        by_topic = {topic_id: [primary[topic_id]] if topic_id in primary else labels for topic_id, labels in by_topic.items()}
    for topic_id, labels in by_topic.items():
        if len(labels) == 1:
            centroid = centroids[labels[0]]
        else:
            weights = np.array([max(len(items[label]), 1) for label in labels], dtype=np.float32)
            centroid = np.average(np.stack([centroids[label] for label in labels]), axis=0, weights=weights)
            norm = float(np.linalg.norm(centroid))
            centroid = centroid / norm if norm else centroid
        member_items = frozenset().union(*(items[label] for label in labels))
        previous = topics.get(topic_id)
        anchor = previous.anchor if previous is not None else (centred(centroid, mean) if mean is not None else None)
        created_at = previous.created_at if previous is not None else run.evaluated_at
        topics[topic_id] = _TopicState(centroid, member_items, run.evaluated_at, created_at, anchor)


def _supersede(run: StoredRun, chosen: Mapping[int, str], candidates: Sequence[str], topics: Mapping[str, _TopicState],
               share: float, result: RematchResult) -> None:
    """Retire candidate topics not continued this run whose items mostly moved into one continued topic."""

    continued = set(chosen.values())
    for topic_id in candidates:
        if topic_id in continued or not topics[topic_id].items:
            continue
        own = topics[topic_id].items
        best, best_share = None, 0.0
        for other in sorted(continued):
            moved = len(own & topics[other].items) / len(own)
            if moved > best_share:
                best, best_share = other, moved
        if best is not None and best_share >= share:
            result.superseded[topic_id] = (run.run_id, best)


def assignment_rows(runs: Sequence[StoredRun], assigned: dict[str, dict[int, str]]) -> dict[str, list[dict]]:
    """Turn a replay into `topic_assignments`-shaped rows per run, for the backtest loaders.

    Args:
        runs: Stored runs.
        assigned: Output of `rematch`.

    Returns:
        Rows with `topic_id`, `document_id`, `content_item_id`, `source`, `published_at`, per run ID.
    """

    return {run.run_id: [{**row, "topic_id": assigned[run.run_id][cluster.label]} for cluster in run.clusters for row in cluster.rows]
            for run in runs}


def topic_metrics(runs: Sequence[StoredRun], assigned: Mapping[str, Mapping[int, str]], *,
                  duplicate_min: float = 0.8, long_lived_runs: int = 5, drifted_below: float = 0.5) -> dict:
    """Measure how many topics a replay keeps and how far they drift, without the LLM.

    Topic centroids per run are the size-weighted mean of their clusters, centred on the series mean.

    Args:
        runs: Stored runs in increasing time.
        assigned: Output of `rematch`.
        duplicate_min: Centred cosine from which two topics of the same run count as duplicates.
        long_lived_runs: Minimum appearances for a topic to enter the drift figures.
        drifted_below: Centred cosine (first vs last centroid) under which a topic counts as drifted.

    Returns:
        Topic count, topics born after the first run, one-run topics, median topics and duplicate pairs
        per run, and the drift of long-lived topics (median cosine first vs last, drifted share).
    """

    mean = series_mean(runs)
    appearances: dict[str, list[np.ndarray]] = defaultdict(list)
    per_run, duplicates = [], []
    for run in runs:
        vectors: dict[str, list[tuple[np.ndarray, int]]] = defaultdict(list)
        for cluster in run.clusters:
            topic_id = assigned[run.run_id][cluster.label]
            vectors[topic_id].append((cluster.centroid, max(len(cluster.rows), 1)))
        centroids = {}
        for topic_id, parts in vectors.items():
            weighted = np.average(np.stack([vector for vector, _ in parts]), axis=0, weights=[weight for _, weight in parts])
            centroids[topic_id] = centred(weighted, mean)
            appearances[topic_id].append(centroids[topic_id])
        per_run.append(len(centroids))
        duplicates.append(sum(1 for first, second in itertools.combinations(sorted(centroids), 2)
                              if float(centroids[first] @ centroids[second]) >= duplicate_min))
    first_run = set(assigned[runs[0].run_id].values()) if runs else set()
    drift = [float(path[0] @ path[-1]) for path in appearances.values() if len(path) >= long_lived_runs]
    return {
        "topics": len(appearances),
        "born_after_first_run": len(set(appearances) - first_run),
        "one_run_topics": sum(1 for path in appearances.values() if len(path) == 1),
        "topics_per_run_median": statistics.median(per_run) if per_run else None,
        "duplicate_pairs_per_run_median": statistics.median(duplicates) if duplicates else None,
        "long_lived_topics": len(drift),
        "drift_cos_median": round(statistics.median(drift), 3) if drift else None,
        "drifted_share": round(sum(value < drifted_below for value in drift) / len(drift), 3) if drift else None,
    }


def event_metrics(series: Sequence[RunSnapshot], events: Sequence[Event], min_documents: int = CONTINUITY_MIN_DOCUMENTS) -> list[dict]:
    """Measure, per benchmark event, how many topics hold it and how pure its main topic is.

    Purity (share of the main topic's members matching the event) falls when a larger topic swallows
    the event, the risk of many-to-one matching.

    Args:
        series: Snapshots in increasing time.
        events: Events and controls; only events are measured.
        min_documents: Runs with fewer matching clustered documents are skipped.

    Returns:
        One row per event: topics labelled with it in any run, and the median purity of its main topic.
    """

    rows = []
    for event in events:
        if event.kind != "event":
            continue
        labelled = {topic.topic_id for run in series for topic in run.topics if topic.event == event.id}
        purities = []
        for run in series:
            counts = Counter({topic.topic_id: topic.event_counts.get(event.id, 0) for topic in run.topics})
            if sum(counts.values()) < min_documents:
                continue
            main, top = counts.most_common(1)[0]
            size = next(len(topic.members) for topic in run.topics if topic.topic_id == main)
            purities.append(top / size if size else 0.0)
        rows.append({"event": event.id, "topics": len(labelled),
                     "main_purity_median": round(statistics.median(purities), 3) if purities else None})
    return rows


def borrowed_scopes(db: Database, run_ids: Iterable[str]) -> dict[tuple[str, str], str | None]:
    """Return the LLM scope each document's original topic had at each run of a pipeline series.

    A replay creates topics the LLM never saw; borrowing the scope of the original topics (from the
    `topic_analyses` history, or the latest analysis) lets the detection replay apply the GENERAL gate.

    Args:
        db: Database holding the series (read only).
        run_ids: Runs of the series.

    Returns:
        Scope per (run ID, document ID).
    """

    history: dict[str, list[tuple[datetime, str | None]]] = defaultdict(list)
    for row in db[TOPIC_ANALYSES].find({"run_id": {"$in": list(run_ids)}}, projection={"topic_id": 1, "evaluated_at": 1, "scope": 1}):
        history[row["topic_id"]].append((_aware(row["evaluated_at"]), row.get("scope")))
    latest = {row["_id"]: (row.get("analysis") or {}).get("scope")
              for row in db[TOPICS].find({"created_by_run_id": {"$in": list(run_ids)}}, projection={"analysis.scope": 1})}
    scopes: dict[tuple[str, str], str | None] = {}
    for run in db[RUNS].find({"_id": {"$in": list(run_ids)}}, projection={"evaluated_at": 1}):
        at = _aware(run["evaluated_at"])
        topic_scope: dict[str, str | None] = {}
        for row in db[ASSIGNMENTS].find({"run_id": run["_id"]}, projection={"topic_id": 1, "document_id": 1}):
            topic_id = row["topic_id"]
            if topic_id not in topic_scope:
                known = [scope for when, scope in sorted(history.get(topic_id, [])) if when <= at]
                topic_scope[topic_id] = known[-1] if known else latest.get(topic_id)
            scopes[(run["_id"], row["document_id"])] = topic_scope[topic_id]
    return scopes


def with_scopes(series: Sequence[RunSnapshot], rows_by_run: Mapping[str, list[dict]],
                scopes: Mapping[tuple[str, str], str | None]) -> list[RunSnapshot]:
    """Give each replayed topic the majority scope of its documents' original topics.

    Args:
        series: Snapshots of a replay (no analysis).
        rows_by_run: Output of `assignment_rows` for the same replay.
        scopes: Output of `borrowed_scopes`.

    Returns:
        Snapshots whose topics carry a borrowed scope.
    """

    out = []
    for run in series:
        votes: dict[str, Counter] = defaultdict(Counter)
        for row in rows_by_run.get(run.run_id, []):
            votes[row["topic_id"]][scopes.get((run.run_id, row["document_id"]))] += 1
        topics = tuple(replace(topic, scope=votes[topic.topic_id].most_common(1)[0][0] if votes[topic.topic_id] else None)
                       for topic in run.topics)
        out.append(replace(run, topics=topics))
    return out


def detected_topics(series: Sequence[RunSnapshot], events: Sequence[Event]) -> dict:
    """Replay trend detection with each run's own detection parameters and count detected topics.

    A topic detected at least once stands for one trend (EVALUATE_TRENDS opens one trend per topic).

    Args:
        series: Snapshots, ideally with borrowed scopes so the GENERAL gate applies.
        events: Events and controls.

    Returns:
        Detected topics in total, per event, those matching no event, and the hours from each event's
        start to its first detection (any run of the series, so early detections are negative).
    """

    if not series:
        return {"detected_topics": 0, "unmatched": 0, "per_event": {}}
    params = series[0].params.detection
    windows = set(params.windows_hours or ()) | {run.params.trend_window_hours for run in series}
    detections = new_detections(series, params, run_totals(series, sorted(windows), params.baseline_days))
    labels = {(run.run_id, topic.topic_id): topic.event for run in series for topic in run.topics}
    times = {run.run_id: run.evaluated_at for run in series}
    found: dict[str, str | None] = {}
    first: dict[str, datetime] = {}
    for key, detection in detections.items():
        if detection["decision"] == TRUE:
            topic_id, label = key[1], labels.get(key)
            found[topic_id] = found.get(topic_id) or label
            if label is not None and (label not in first or times[key[0]] < first[label]):
                first[label] = times[key[0]]
    kinds = {event.id: event.kind for event in events}
    starts = {event.id: event.start for event in events if event.kind == "event" and event.start is not None}
    per_event = Counter(label for label in found.values() if label is not None and kinds.get(label) == "event")
    delays = {event_id: round((first[event_id] - start) / timedelta(hours=1)) for event_id, start in starts.items() if event_id in first}
    return {"detected_topics": len(found), "unmatched": sum(1 for label in found.values() if label is None),
            "per_event": dict(sorted(per_event.items())), "first_detection_hours": delays}


def _aware(value: datetime) -> datetime:
    """Return a timezone-aware UTC time (MongoDB returns naive UTC)."""

    return value if value.tzinfo else value.replace(tzinfo=timezone.utc)
