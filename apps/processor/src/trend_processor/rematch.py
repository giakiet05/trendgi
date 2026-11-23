"""Replay only MATCH_TOPICS over the stored clusters of a lab series, in memory, for fast matching experiments.

Clustering does not depend on topics: the same documents and seed give the same clusters whatever the
matching mode. A finished series therefore holds everything a matching experiment needs (`run_clusters`
and the cluster labels in `run_documents`), and replaying the matcher on it takes seconds instead of
re-running the whole pipeline. Nothing is written to MongoDB; topics get the IDs MATCH_TOPICS would give.
"""

from __future__ import annotations

from collections.abc import Iterable, Sequence
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone

import numpy as np
from pymongo.database import Database

from trend_processor.processing.embedding import from_binary
from trend_processor.processing.matching import (
    CandidateTopic,
    match_by_shared_items,
    match_clusters,
)
from trend_processor.storage.processing import RUN_CLUSTERS, RUN_DOCUMENTS

RUNS = "pipeline_runs"
MODES = ("centroid", "shared_items")


@dataclass(frozen=True)
class RematchSetting:
    """One matching configuration to replay.

    Attributes:
        mode: `centroid` or `shared_items`.
        threshold: Cosine threshold (centroid mode).
        min_overlap: Minimum overlap (shared_items mode).
    """

    mode: str
    threshold: float = 0.75
    min_overlap: float = 0.3

    @property
    def name(self) -> str:
        """Return a short label such as `shared_items:min_overlap=0.3`."""

        if self.mode == "centroid":
            return f"centroid:threshold={self.threshold:g}"
        return f"shared_items:min_overlap={self.min_overlap:g}"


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
    """A replayed topic as MATCH_TOPICS would store it."""

    centroid: np.ndarray
    items: frozenset[str]
    last_seen: datetime
    created_at: datetime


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


def rematch(runs: Sequence[StoredRun], setting: RematchSetting) -> dict[str, dict[int, str]]:
    """Replay MATCH_TOPICS over a series with one matching setting.

    Candidates follow `candidate_topics`: topics seen within the run's item-age limit and created no
    later than T; a matched topic takes the cluster's centroid and items, as MATCH_TOPICS stores them.

    Args:
        runs: Stored runs in increasing time.
        setting: Matching setting.

    Returns:
        Topic ID per cluster label, per run ID.

    Raises:
        ValueError: Unknown matching mode.
    """

    if setting.mode not in MODES:
        raise ValueError(f"unknown matching mode {setting.mode!r}")
    topics: dict[str, _TopicState] = {}
    assigned: dict[str, dict[int, str]] = {}
    for run in runs:
        since = run.evaluated_at - timedelta(hours=run.max_item_age_hours)
        candidates = sorted(topic_id for topic_id, state in topics.items()
                            if state.last_seen >= since and state.created_at <= run.evaluated_at)
        items = {cluster.label: frozenset(row["content_item_id"] for row in cluster.rows) for cluster in run.clusters}
        if setting.mode == "shared_items":
            matches = match_by_shared_items(items, {topic_id: topics[topic_id].items for topic_id in candidates},
                                            min_overlap=setting.min_overlap, run_id=run.run_id)
        else:
            matches = match_clusters({cluster.label: cluster.centroid for cluster in run.clusters},
                                     [CandidateTopic(topic_id, topics[topic_id].centroid) for topic_id in candidates],
                                     threshold=setting.threshold, run_id=run.run_id)
        centroids = {cluster.label: cluster.centroid for cluster in run.clusters}
        for match in matches:
            created_at = topics[match.topic_id].created_at if match.topic_id in topics else run.evaluated_at
            topics[match.topic_id] = _TopicState(centroids[match.label], items[match.label], run.evaluated_at, created_at)
        assigned[run.run_id] = {match.label: match.topic_id for match in matches}
    return assigned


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


def _aware(value: datetime) -> datetime:
    """Return a timezone-aware UTC time (MongoDB returns naive UTC)."""

    return value if value.tzinfo else value.replace(tzinfo=timezone.utc)
