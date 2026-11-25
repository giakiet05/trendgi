"""Match the clusters of one run to existing topics so topic IDs stay stable across runs.

Two matchers, chosen per run by `topic_match_mode`:

- `match_clusters` (centroid): adapted from BERTrend's cross-slice merge (cosine similarity of topic
  centroids), with two fixes: matches are one-to-one, and a matched topic takes the new centroid so it
  can follow a drifting event. Measured in v0.4 round 0, the centroids of unrelated topics are already
  0.91-0.96 alike, so its threshold rejects almost nothing.
- `match_by_shared_items` (shared_items): consecutive runs re-cluster an overlapping item window, so a
  cluster continues the topic whose previous members it contains (exact content item IDs, no vectors).
"""

from __future__ import annotations

import uuid
from collections import Counter
from collections.abc import Mapping, Sequence, Set
from dataclasses import dataclass

import numpy as np

# Fixed namespace: the same run and cluster label always produce the same new topic ID, so retries are idempotent.
TOPIC_NAMESPACE = uuid.UUID("7b8f3c1e-52a4-4d55-9c1e-2f6d0b4a9e31")


@dataclass(frozen=True)
class CandidateTopic:
    """An existing topic eligible for matching.

    Attributes:
        id: Topic ID.
        centroid: L2-normalized centroid as it was before this run.
        member_run_id: Run whose assignments hold the topic's latest members before this run; None
            when unknown (shared_items mode then cannot continue the topic).
    """

    id: str
    centroid: np.ndarray
    member_run_id: str | None = None


@dataclass(frozen=True)
class Match:
    """Topic chosen for one cluster.

    Attributes:
        label: Cluster label.
        topic_id: Existing or new topic ID.
        similarity: Match score: cosine similarity (centroid mode) or the share of the cluster's items
            that belonged to the topic (shared_items mode); None for a new topic.
    """

    label: int
    topic_id: str
    similarity: float | None

    @property
    def is_new(self) -> bool:
        """Return True when the cluster created a new topic."""

        return self.similarity is None


def new_topic_id(run_id: str, label: int) -> str:
    """Return the deterministic ID of a topic created by a run.

    Args:
        run_id: Pipeline run ID.
        label: Cluster label within the run.

    Returns:
        UUIDv5 string.
    """

    return str(uuid.uuid5(TOPIC_NAMESPACE, f"{run_id}:{label}"))


def match_clusters(
    centroids: Mapping[int, np.ndarray],
    candidates: Sequence[CandidateTopic],
    *,
    threshold: float,
    run_id: str,
) -> list[Match]:
    """Greedily pair clusters and topics by descending cosine similarity.

    Each cluster and each topic is used at most once; pairs below `threshold` are never matched,
    so an unmatched cluster becomes a new topic. Ties break on label, then topic ID.

    Args:
        centroids: L2-normalized centroid per cluster label.
        candidates: Existing topics (normalized centroids).
        threshold: Minimum cosine similarity for a match.
        run_id: Pipeline run ID used for new topic IDs.

    Returns:
        One match per cluster, ordered by label.
    """

    labels = sorted(centroids)
    pairs: list[tuple[float, int, str]] = []
    if labels and candidates:
        cluster_matrix = np.stack([centroids[label] for label in labels])
        topic_matrix = np.stack([candidate.centroid for candidate in candidates])
        similarity = cluster_matrix @ topic_matrix.T
        for row, label in enumerate(labels):
            for column, candidate in enumerate(candidates):
                if similarity[row, column] >= threshold:
                    pairs.append((float(similarity[row, column]), label, candidate.id))
    pairs.sort(key=lambda pair: (-pair[0], pair[1], pair[2]))
    chosen: dict[int, tuple[str, float]] = {}
    used: set[str] = set()
    for score, label, topic_id in pairs:
        if label not in chosen and topic_id not in used:
            chosen[label] = (topic_id, score)
            used.add(topic_id)
    return [Match(label, *chosen[label]) if label in chosen else Match(label, new_topic_id(run_id, label), None)
            for label in labels]


def shared_item_pairs(
    cluster_items: Mapping[int, Set[str]],
    topic_items: Mapping[str, Set[str]],
    *,
    min_overlap: float,
) -> list[tuple[int, float, int, str]]:
    """List every (cluster, topic) pair whose shared items reach `min_overlap`, best first.

    Args:
        cluster_items: Content item IDs per cluster label of this run.
        topic_items: Content item IDs per candidate topic at its latest appearance before this run.
        min_overlap: Minimum share of a cluster's items that must come from the topic.

    Returns:
        `(shared, overlap, label, topic_id)` tuples sorted by descending shared count, then overlap,
        then label and topic ID.
    """

    owner: dict[str, str] = {}
    for topic_id in sorted(topic_items):
        for item_id in topic_items[topic_id]:
            # An item belongs to one topic per run; across different member runs keep the first topic ID.
            owner.setdefault(item_id, topic_id)
    pairs: list[tuple[int, float, int, str]] = []
    for label in sorted(cluster_items):
        items = cluster_items[label]
        if not items:
            continue
        shared = Counter(owner[item_id] for item_id in items if item_id in owner)
        for topic_id, count in shared.items():
            overlap = count / len(items)
            if overlap >= min_overlap:
                pairs.append((count, overlap, label, topic_id))
    pairs.sort(key=lambda pair: (-pair[0], -pair[1], pair[2], pair[3]))
    return pairs


def match_by_shared_items(
    cluster_items: Mapping[int, Set[str]],
    topic_items: Mapping[str, Set[str]],
    *,
    min_overlap: float,
    run_id: str,
) -> list[Match]:
    """Greedily pair clusters and topics by the content items they share.

    `shared(C, T)` counts the items of cluster C that were members of topic T at T's latest
    appearance; `overlap = shared / |C|`. Pairs below `min_overlap` are dropped so a large new cluster
    that happens to hold a few old items cannot take the topic. Remaining pairs are taken by descending
    `shared` (absolute count), so when a topic splits, the part keeping most of its old items keeps
    the ID; ties break on overlap, then label, then topic ID. Each cluster and topic is used at most once.

    Args:
        cluster_items: Content item IDs per cluster label of this run.
        topic_items: Content item IDs per candidate topic at its latest appearance before this run.
        min_overlap: Minimum share of a cluster's items that must come from the topic, in (0, 1].
        run_id: Pipeline run ID used for new topic IDs.

    Returns:
        One match per cluster, ordered by label; `similarity` holds the overlap.
    """

    labels = sorted(cluster_items)
    pairs = shared_item_pairs(cluster_items, topic_items, min_overlap=min_overlap)
    chosen: dict[int, tuple[str, float]] = {}
    used: set[str] = set()
    for _count, overlap, label, topic_id in pairs:
        if label not in chosen and topic_id not in used:
            chosen[label] = (topic_id, overlap)
            used.add(topic_id)
    return [Match(label, *chosen[label]) if label in chosen else Match(label, new_topic_id(run_id, label), None)
            for label in labels]
