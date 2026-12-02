"""Two-sided topic continuation for lab replays of MATCH_TOPICS (ECCO investigation, not pipeline code).

The deploy matcher pairs a cluster with a topic when the shared items reach `min_overlap` of the *cluster*. A
small event cluster that carries a few items of a broad topic (ECCO: 20 of 173 items of a labour topic, 31% of
the 64-item ECCO cluster) therefore takes over the broad topic's ID, history and baseline. Two-sided
continuation also asks that the shared items reach `min_topic_share` of the *topic*; otherwise the cluster starts
a new topic. Everything else (greedy pairing by shared count, many-to-one join, merge guard) is the deploy logic.
"""

from __future__ import annotations

from collections import defaultdict
from collections.abc import Mapping, Sequence, Set
from dataclasses import dataclass
from datetime import timedelta

from trend_processor.processing.matching import (
    Match,
    guard_merged_clusters,
    join_split_clusters,
    new_topic_id,
    shared_item_pairs,
)
from trend_processor.rematch import StoredRun, owner_recency
from trend_processor.sticky import GuardResult, _Topic


@dataclass(frozen=True)
class TwoSidedSetting:
    """Deploy matcher settings plus the topic-side share.

    Attributes:
        min_topic_share: Minimum share of the topic's items a cluster must carry to continue it; 0 is the deploy rule.
        min_overlap: Minimum share of the cluster's items from the topic (deploy 0.2).
        join_overlap: Many-to-one join overlap (deploy 0.5); None disables joins.
        join_cos: Cosine guard of the join (deploy 0.4).
        guard_items: Merge guard items (deploy 30).
        guard_share: Merge guard share (deploy 0.3).
    """

    min_topic_share: float
    min_overlap: float = 0.2
    join_overlap: float | None = 0.5
    join_cos: float | None = 0.4
    guard_items: int = 30
    guard_share: float = 0.3


def two_sided_match(cluster_items: Mapping[int, Set[str]], topic_items: Mapping[str, Set[str]], *, setting: TwoSidedSetting,
                    run_id: str, centroids: Mapping[int, object] | None = None,
                    recency: Mapping[str, str] | None = None) -> list[Match]:
    """Pair clusters with topics like `match_by_shared_items`, dropping pairs below the topic-side share.

    Args:
        cluster_items: Content item IDs per cluster label of this run.
        topic_items: Content item IDs per candidate topic at its latest appearance.
        setting: Matching setting.
        run_id: Run ID used for new topic IDs.
        centroids: Cluster centroids (needed by the join cosine guard).
        recency: Topic recency for item owners.

    Returns:
        One match per cluster, ordered by label.
    """

    pairs = shared_item_pairs(cluster_items, topic_items, min_overlap=setting.min_overlap, recency=recency)
    continuing = [pair for pair in pairs
                  if topic_items[pair[3]] and pair[0] / len(topic_items[pair[3]]) >= setting.min_topic_share]
    chosen: dict[int, str] = {}
    primary: dict[str, int] = {}
    overlap_of = {(label, topic_id): overlap for _count, overlap, label, topic_id in pairs}
    for _count, _overlap, label, topic_id in continuing:
        if label not in chosen and topic_id not in primary:
            chosen[label] = topic_id
            primary[topic_id] = label
    # Joins keep the deploy rule: a leftover cluster joins the topic it split from when most of it came from there.
    joins = join_split_clusters(pairs, chosen, primary, centroids, join_min_overlap=setting.join_overlap,
                                join_min_cos=setting.join_cos) if setting.join_overlap else {}
    matches = []
    for label in sorted(cluster_items):
        topic_id = chosen.get(label) or joins.get(label)
        if topic_id is None:
            matches.append(Match(label, new_topic_id(run_id, label), None))
        else:
            matches.append(Match(label, topic_id, overlap_of[(label, topic_id)], joined=label in joins))
    return matches


def two_sided_replay(runs: Sequence[StoredRun], setting: TwoSidedSetting) -> GuardResult:
    """Replay MATCH_TOPICS with two-sided continuation and the deploy merge guard, as `sticky.guarded_replay`.

    Args:
        runs: Stored runs in increasing time.
        setting: Matching setting.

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
        matches = two_sided_match(cluster_items, topic_items, setting=setting, run_id=run.run_id,
                                  centroids={cluster.label: cluster.centroid for cluster in run.clusters},
                                  recency=owner_recency({topic_id: (state[topic_id].created_at, state[topic_id].last_seen)
                                                         for topic_id in live}, "id"))
        chosen = {match.label: match.topic_id for match in matches}
        moved = guard_merged_clusters(cluster_items, topic_items, chosen, recency=recency,
                                      min_items=setting.guard_items, min_share=setting.guard_share)
        rows = [{**row, "topic_id": moved.get(cluster.label, {}).get(row["content_item_id"], chosen[cluster.label])}
                for cluster in run.clusters for row in cluster.rows]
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
        result.guarded_clusters[run.run_id] = len(moved)
    return result
