"""Replay a series with sticky topic membership (docs/v0.7.0-plan.md section 3.9, option C), in memory.

The pipeline re-clusters the whole 7-day window every run and MATCH_TOPICS guesses which cluster
continues which topic, so a document may change topic at any run. When HDBSCAN puts two topics into one
cluster, the one-to-one match gives the cluster to one of them and the other silently stops
(`bt-66k-v07r3`: the Lao dong and Laos topics, docs/investigations/2026-11-25-ecco-laos-trend.md).

Sticky membership keeps the clustering but changes what a cluster decides: a content item keeps the topic
it was first assigned to; only items without a topic follow their cluster, which hands them to the live
topic holding the largest share of its items when that share reaches `join_min`, or to a new topic
otherwise. A merged cluster therefore cannot move the items of either topic. Nothing is written to MongoDB.
"""

from __future__ import annotations

import itertools
import statistics
from collections import Counter, defaultdict
from collections.abc import Iterable, Mapping, Sequence
from dataclasses import dataclass, field
from datetime import datetime, timedelta

import numpy as np
from pymongo.database import Database

from trend_processor.processing.matching import (
    centred,
    guard_merged_clusters,
    match_by_shared_items,
    new_topic_id,
)
from trend_processor.rematch import StoredRun, owner_recency, series_mean
from trend_processor.storage.processing import ASSIGNMENTS, RUN_DOCUMENTS

OUTLIER_LABEL = -1


@dataclass(frozen=True)
class StickySetting:
    """One sticky-membership configuration to replay.

    Attributes:
        join_min: Minimum share of a cluster's items owned by one live topic for the cluster's items
            without a topic to join it, in (0, 1].
        keep_outliers: True keeps an assigned item in its topic in runs where HDBSCAN marks it as an
            outlier; False counts only clustered items, as MATCH_TOPICS does.
    """

    join_min: float
    keep_outliers: bool = True

    def __post_init__(self) -> None:
        """Reject a share outside (0, 1].

        Raises:
            ValueError: `join_min` out of range.
        """

        if not 0 < self.join_min <= 1:
            raise ValueError(f"join_min must be in (0, 1], got {self.join_min}")

    @property
    def name(self) -> str:
        """Return a short label such as `sticky:join=0.5`."""

        return f"sticky:join={self.join_min:g}" + ("" if self.keep_outliers else ",clustered_only")


@dataclass
class _Topic:
    """Replayed topic state: when it was created and last seen in a cluster."""

    created_at: datetime
    last_seen: datetime


@dataclass
class StickyResult:
    """Outcome of one sticky replay.

    Attributes:
        rows: `topic_assignments`-shaped rows per run ID (one per member document).
        new_items_joined: Items without a topic that joined a live topic, per run ID.
        new_topics: Topics created, per run ID.
        contested_clusters: Clusters holding items of at least two live topics, per run ID; their items
            stayed with their own topics instead of following the cluster.
    """

    rows: dict[str, list[dict]] = field(default_factory=dict)
    new_items_joined: dict[str, int] = field(default_factory=dict)
    new_topics: dict[str, int] = field(default_factory=dict)
    contested_clusters: dict[str, int] = field(default_factory=dict)


def load_outliers(db: Database, run_ids: Iterable[str]) -> dict[str, tuple[dict, ...]]:
    """Read the documents HDBSCAN marked as outliers in each run of a series.

    Args:
        db: Database holding the series (read only).
        run_ids: Runs of the series.

    Returns:
        Outlier rows (`document_id`, `content_item_id`, `source`, `published_at`) per run ID.
    """

    outliers: dict[str, list[dict]] = defaultdict(list)
    for row in db[RUN_DOCUMENTS].find({"run_id": {"$in": list(run_ids)}, "cluster_label": OUTLIER_LABEL},
                                      projection={"_id": 0, "run_id": 1, "document_id": 1, "content_item_id": 1, "source": 1,
                                                  "published_at": 1}).sort("document_id", 1):
        outliers[row.pop("run_id")].append(row)
    return {run_id: tuple(rows) for run_id, rows in outliers.items()}


def sticky_replay(runs: Sequence[StoredRun], setting: StickySetting,
                  outliers: Mapping[str, Sequence[dict]] | None = None) -> StickyResult:
    """Replay a series where a content item never leaves the topic it was first assigned to.

    Live topics follow `candidate_topics`: seen in a cluster within the run's item-age limit. Per cluster,
    items whose topic is live keep it; the rest join the live topic owning the largest share of the
    cluster (ties: more items, then topic ID) when that share reaches `join_min`, else a new topic with
    the ID MATCH_TOPICS would give the cluster.

    Args:
        runs: Stored runs in increasing time.
        setting: Sticky setting.
        outliers: Outlier rows per run ID (`load_outliers`); needed for `keep_outliers`.

    Returns:
        Member rows per run and per-run counters.
    """

    topics: dict[str, _Topic] = {}
    owner: dict[str, str] = {}
    result = StickyResult()
    for run in runs:
        since = run.evaluated_at - timedelta(hours=run.max_item_age_hours)
        live = {topic_id for topic_id, state in topics.items() if state.last_seen >= since}
        rows: list[dict] = []
        seen: set[str] = set()
        joined = created = contested = 0
        for cluster in sorted(run.clusters, key=lambda stored: stored.label):
            items = [row["content_item_id"] for row in cluster.rows]
            votes = Counter(owner[item] for item in set(items) if owner.get(item) in live)
            if len(votes) >= 2:
                contested += 1
            target = None
            if votes:
                best, count = min(votes.items(), key=lambda pair: (-pair[1], pair[0]))
                if count / len(set(items)) >= setting.join_min:
                    target = best
            fresh = [item for item in items if owner.get(item) not in live]
            if fresh and target is None:
                target = new_topic_id(run.run_id, cluster.label)
                topics[target] = _Topic(run.evaluated_at, run.evaluated_at)
                created += 1
            for item in set(fresh):
                owner[item] = target
            joined += len(set(fresh)) if target in live else 0
            for row in cluster.rows:
                topic_id = owner[row["content_item_id"]]
                rows.append({**row, "topic_id": topic_id})
                seen.add(topic_id)
        if setting.keep_outliers and outliers:
            rows.extend({**row, "topic_id": owner[row["content_item_id"]]} for row in outliers.get(run.run_id, ())
                        if owner.get(row["content_item_id"]) in live | seen)
        for topic_id in seen:
            topics[topic_id].last_seen = run.evaluated_at
        result.rows[run.run_id] = rows
        result.new_items_joined[run.run_id] = joined
        result.new_topics[run.run_id] = created
        result.contested_clusters[run.run_id] = contested
    return result


@dataclass(frozen=True)
class GuardSetting:
    """Pipeline matching plus a merge guard: only clusters merging live topics are split back.

    Attributes:
        min_overlap: `topic_match_min_overlap` of the matcher.
        join_overlap: `topic_join_min_overlap`; None keeps one-to-one.
        join_cos: `topic_join_min_cos`; None skips the cosine guard of the join.
        guard_items: Minimum items of a topic in a cluster for the topic to count as merged.
        guard_share: Minimum share of the cluster from that topic for it to count as merged.
        owner: Owner rule of matching, as `RematchSetting.owner` (plan v0.7 section 3.11).
    """

    min_overlap: float = 0.2
    join_overlap: float | None = 0.5
    join_cos: float | None = 0.5
    guard_items: int = 20
    guard_share: float = 0.2
    owner: str = "id"

    @property
    def name(self) -> str:
        """Return a short label such as `guard:items=20,share=0.2`."""

        join = "" if (self.join_overlap, self.join_cos) == (0.5, 0.5) else f",join={self.join_overlap:g},join_cos={self.join_cos:g}"
        return (f"guard:items={self.guard_items},share={self.guard_share:g}{join}"
                + (f",owner={self.owner}" if self.owner != "id" else ""))


def guard_setting(spec: str, owner: str = "id") -> GuardSetting:
    """Parse one `--guards` entry: `items:share`, or `items:share:join:join_cos` to guard over another join.

    Args:
        spec: Entry such as `30:0.3` or `30:0.3:0.5:0.4`.
        owner: Owner rule of matching.

    Returns:
        The guard setting; the join stays at the deploy 0.5 / 0.5 when the entry has two parts.

    Raises:
        ValueError: The entry has neither two nor four parts, or a part is not a number.
    """

    parts = [part.strip() for part in spec.split(":")]
    if len(parts) not in (2, 4):
        raise ValueError(f"guard entry {spec!r} must be items:share or items:share:join:join_cos")
    join = {"join_overlap": float(parts[2]), "join_cos": float(parts[3])} if len(parts) == 4 else {}
    return GuardSetting(guard_items=int(parts[0]), guard_share=float(parts[1]), owner=owner, **join)


@dataclass
class GuardResult:
    """Outcome of one guarded replay.

    Attributes:
        rows: `topic_assignments`-shaped rows per run ID.
        guarded_clusters: Clusters split back because they merged live topics, per run ID.
        kept_topics: Topics kept alive by the guard (merged into another topic's cluster), per run ID.
    """

    rows: dict[str, list[dict]] = field(default_factory=dict)
    guarded_clusters: dict[str, int] = field(default_factory=dict)
    kept_topics: dict[str, int] = field(default_factory=dict)


def guarded_replay(runs: Sequence[StoredRun], setting: GuardSetting) -> GuardResult:
    """Replay MATCH_TOPICS, then split back every cluster that merged two or more live topics.

    Matching is the pipeline's (`match_by_shared_items` with the join). A cluster counts as a merge when
    at least two live topics each own `guard_items` of its items and `guard_share` of the cluster; their
    items go back to them and only the other items follow the matched topic. Topics store the items they
    hold this run, as MATCH_TOPICS stores the items of their clusters.

    Args:
        runs: Stored runs in increasing time.
        setting: Guard setting.

    Returns:
        Member rows per run and per-run counters.
    """

    items_of: dict[str, frozenset[str]] = {}
    state: dict[str, _Topic] = {}
    result = GuardResult()
    for run in runs:
        since = run.evaluated_at - timedelta(hours=run.max_item_age_hours)
        live = sorted(topic_id for topic_id, topic in state.items() if topic.last_seen >= since)
        cluster_items = {cluster.label: frozenset(row["content_item_id"] for row in cluster.rows) for cluster in run.clusters}
        topic_items = {topic_id: items_of[topic_id] for topic_id in live}
        recency = {topic_id: state[topic_id].last_seen.isoformat() for topic_id in live}
        matches = match_by_shared_items(cluster_items, topic_items, min_overlap=setting.min_overlap, run_id=run.run_id,
                                        join_min_overlap=setting.join_overlap, join_min_cos=setting.join_cos,
                                        centroids={cluster.label: cluster.centroid for cluster in run.clusters},
                                        recency=owner_recency({topic_id: (state[topic_id].created_at, state[topic_id].last_seen)
                                                               for topic_id in live}, setting.owner))
        chosen = {match.label: match.topic_id for match in matches}
        moved = guard_merged_clusters(cluster_items, topic_items, chosen,
                                      recency=recency,
                                      min_items=setting.guard_items, min_share=setting.guard_share)
        rows = [{**row, "topic_id": moved.get(cluster.label, {}).get(row["content_item_id"], chosen[cluster.label])}
                for cluster in run.clusters for row in cluster.rows]
        kept = {topic_id for label, items in moved.items() for topic_id in items.values() if topic_id != chosen[label]}
        guarded = len(moved)
        members: dict[str, set[str]] = defaultdict(set)
        for row in rows:
            members[row["topic_id"]].add(row["content_item_id"])
        for topic_id, topic_members in members.items():
            items_of[topic_id] = frozenset(topic_members)
            if topic_id in state:
                state[topic_id].last_seen = run.evaluated_at
            else:
                state[topic_id] = _Topic(run.evaluated_at, run.evaluated_at)
        result.rows[run.run_id] = rows
        result.guarded_clusters[run.run_id] = guarded
        result.kept_topics[run.run_id] = len(kept)
    return result


def merge_events(runs: Sequence[StoredRun], rows_by_run: Mapping[str, Sequence[dict]], *,
                 min_items: int = 20, min_share: float = 0.2) -> list[dict]:
    """List clusters that hold a large part of two or more topics of the previous run, and what it cost.

    A topic counts in a cluster when at least `min_items` of the cluster's items, and `min_share` of the
    cluster, were its members at the previous run. Clustering is the same for every matching setting,
    so measuring this on the pipeline's own assignments tells how often HDBSCAN merges topics. A merged
    topic is swallowed when, after the run, less than half of the items it brought into the cluster are
    still its members: the cluster went to another topic and it lost them.

    Args:
        runs: Stored runs in increasing time.
        rows_by_run: Member rows per run (`assignment_rows` or `StickyResult.rows`).
        min_items: Minimum items of a topic in the cluster.
        min_share: Minimum share of the cluster's items from that topic.

    Returns:
        One row per merging cluster: run, evaluation time, label, size, the topics with their counts and
        how many of them were swallowed.
    """

    events = []
    previous: dict[str, str] = {}
    for run in runs:
        current = {row["content_item_id"]: row["topic_id"] for row in rows_by_run.get(run.run_id, ())}
        for cluster in run.clusters:
            items = {row["content_item_id"] for row in cluster.rows}
            counts = Counter(previous[item] for item in items if item in previous)
            parts = sorted(((topic_id, count) for topic_id, count in counts.items()
                            if count >= min_items and count / len(items) >= min_share), key=lambda pair: (-pair[1], pair[0]))
            if len(parts) >= 2:
                swallowed = sum(1 for topic_id, count in parts
                                if sum(1 for item in items if previous.get(item) == topic_id and current.get(item) == topic_id) * 2 < count)
                events.append({"run_id": run.run_id, "evaluated_at": run.evaluated_at.isoformat(), "label": cluster.label,
                               "size": len(items), "topics": len(parts), "swallowed": swallowed,
                               "parts": ";".join(f"{topic_id}:{count}" for topic_id, count in parts)})
        previous = current
    return events


def stored_rows(db: Database, run_ids: Iterable[str]) -> dict[str, list[dict]]:
    """Read a series' own `topic_assignments`, to measure what the pipeline did without replaying it.

    Args:
        db: Database holding the series (read only).
        run_ids: Runs of the series.

    Returns:
        `topic_assignments`-shaped rows per run ID.
    """

    rows: dict[str, list[dict]] = defaultdict(list)
    for row in db[ASSIGNMENTS].find({"run_id": {"$in": list(run_ids)}},
                                    projection={"_id": 0, "run_id": 1, "topic_id": 1, "document_id": 1, "content_item_id": 1,
                                                "source": 1, "published_at": 1}).sort("document_id", 1):
        rows[row.pop("run_id")].append(row)
    return dict(rows)


def row_topic_metrics(runs: Sequence[StoredRun], rows_by_run: Mapping[str, Sequence[dict]], *,
                      duplicate_min: float = 0.8, long_lived_runs: int = 5, drifted_below: float = 0.5) -> dict:
    """Measure topic count and drift from per-document assignments, for replays that split clusters.

    A topic's centroid in a run is the mean of its clusters' centroids weighted by how many of its
    clustered members each cluster holds, centred on the series mean; outlier members carry no centroid.
    When every cluster goes to one topic this equals `rematch.topic_metrics`.

    Args:
        runs: Stored runs in increasing time.
        rows_by_run: Member rows per run.
        duplicate_min: Centred cosine from which two topics of the same run count as duplicates.
        long_lived_runs: Minimum appearances for a topic to enter the drift figures.
        drifted_below: Centred cosine (first vs last centroid) under which a topic counts as drifted.

    Returns:
        The same keys as `rematch.topic_metrics`.
    """

    mean = series_mean(runs)
    appearances: dict[str, list[np.ndarray]] = defaultdict(list)
    per_run, duplicates = [], []
    first_run: set[str] = set()
    for index, run in enumerate(runs):
        topic_of = {row["document_id"]: row["topic_id"] for row in rows_by_run.get(run.run_id, ())}
        parts: dict[str, list[tuple[np.ndarray, int]]] = defaultdict(list)
        for cluster in run.clusters:
            counts = Counter(topic_of[row["document_id"]] for row in cluster.rows if row["document_id"] in topic_of)
            for topic_id, count in counts.items():
                parts[topic_id].append((cluster.centroid, count))
        centroids = {}
        for topic_id, weighted in parts.items():
            vector = np.average(np.stack([vector for vector, _ in weighted]), axis=0, weights=[weight for _, weight in weighted])
            centroids[topic_id] = centred(vector, mean)
            appearances[topic_id].append(centroids[topic_id])
        if index == 0:
            first_run = set(centroids)
        per_run.append(len(centroids))
        duplicates.append(sum(1 for first, second in itertools.combinations(sorted(centroids), 2)
                              if float(centroids[first] @ centroids[second]) >= duplicate_min))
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


def item_fates(rows_by_run: Mapping[str, Sequence[dict]], run_ids: Sequence[str], items: Iterable[str]) -> list[dict]:
    """Follow which topic holds a set of items at each run, to trace a case such as ECCO and Laos.

    Args:
        rows_by_run: Member rows per run.
        run_ids: Runs in increasing time.
        items: Content item IDs to follow.

    Returns:
        One row per run: how many of the items are members, and the topics holding them with counts.
    """

    wanted = set(items)
    out = []
    for run_id in run_ids:
        counts = Counter(row["topic_id"] for row in rows_by_run.get(run_id, ()) if row["content_item_id"] in wanted)
        out.append({"run_id": run_id, "members": sum(counts.values()),
                    "topics": ";".join(f"{topic_id}:{count}" for topic_id, count in counts.most_common())})
    return out
