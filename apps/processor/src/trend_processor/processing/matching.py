"""Match the clusters of one run to existing topics so topic IDs stay stable across runs.

Adapted from BERTrend's cross-slice merge (cosine similarity of topic centroids), with two fixes:
matches are one-to-one, and a matched topic takes the new centroid so it can follow a drifting event.
"""

from __future__ import annotations

import uuid
from collections.abc import Mapping, Sequence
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
    """

    id: str
    centroid: np.ndarray


@dataclass(frozen=True)
class Match:
    """Topic chosen for one cluster.

    Attributes:
        label: Cluster label.
        topic_id: Existing or new topic ID.
        similarity: Cosine similarity to the matched topic; None for a new topic.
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
