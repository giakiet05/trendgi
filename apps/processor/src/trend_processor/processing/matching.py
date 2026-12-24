"""Decide which topic every cluster and every loose post of a run belongs to.

A cluster has no identity of its own: each run clusters the window again. These rules tell whether a cluster is an
existing topic, a new one, or not worth a topic. They are pure, so the exact thresholds can be tested and replayed.
"""

from __future__ import annotations

import uuid
from collections.abc import Mapping, Sequence, Set
from dataclasses import dataclass, field

import numpy as np

from trend_processor.processing.centering import center
from trend_processor.worker.schemas import MatchingParameters

JOINED, CREATED, DROPPED, SKIPPED = "JOINED", "CREATED", "DROPPED", "SKIPPED"
# Why a cluster was dropped or skipped.
NOT_VIETNAMESE, NOT_ONE_STORY, ADVERTISING, LLM_FAILED = "NOT_VIETNAMESE", "NOT_ONE_STORY", "ADVERTISING", "LLM_FAILED"
# Posts of these clusters may still belong to a topic one by one; the others are not worth counting at all.
LOOSE_REASONS = frozenset({NOT_ONE_STORY, LLM_FAILED})
BY_CLUSTER, BY_POST = "CLUSTER", "LOOSE"
TOPIC_NAMESPACE = uuid.UUID("6b9d2c1e-7a54-4c1b-9f0e-2d8a41c7e3b5")


@dataclass(frozen=True)
class CandidateTopic:
    """An existing topic as it was before this run.

    Attributes:
        id: Topic ID.
        centroid: Mean of the original vectors of its last clusters.
        members: Documents its last clusters held, limited to the analysis window.
    """

    id: str
    centroid: np.ndarray
    members: Set[str] = frozenset()


@dataclass(frozen=True)
class Proposal:
    """One existing topic a cluster may continue.

    Attributes:
        topic_id: Topic ID.
        shared: Documents both hold.
        cluster_share: Part of the cluster that came from the topic.
        topic_share: Part of the topic that is in the cluster.
        similarity: Cosine of the two mean vectors.
    """

    topic_id: str
    shared: int
    cluster_share: float
    topic_share: float
    similarity: float


@dataclass(frozen=True)
class ClusterVerdict:
    """Probabilities the language model gave for one cluster.

    Attributes:
        one_story: The cluster is about one specific story or one named occasion.
        advertising: Most posts are advertising.
        same: Probability per proposed topic ID that the cluster continues it.
    """

    one_story: float
    advertising: float
    same: Mapping[str, float] = field(default_factory=dict)


@dataclass(frozen=True)
class Decision:
    """What happens to one cluster.

    Attributes:
        action: `JOINED`, `CREATED`, `DROPPED` or `SKIPPED` (left for the next run).
        topic_id: Topic of a joined or created cluster.
        reason: Why it was dropped or skipped.
        confirmed: The language model confirmed one story, so the topic may get a permanent identity.
    """

    action: str
    topic_id: str | None = None
    reason: str | None = None
    confirmed: bool = False


def new_topic_id(run_id: str, label: int) -> str:
    """Return the ID of a topic born from a cluster; retrying the run gives the same one."""

    return str(uuid.uuid5(TOPIC_NAMESPACE, f"{run_id}:{label}"))


def propose(centroid: np.ndarray, members: Set[str], candidates: Sequence[CandidateTopic], limit: int) -> list[Proposal]:
    """Pick the existing topics worth comparing with a cluster.

    The topic sharing most documents always comes first. The rest are the nearest in meaning, which finds a story that
    returns with entirely new posts; nearness only proposes, because two stories of one field are just as near.

    Args:
        centroid: Mean of the cluster's original vectors, L2-normalized.
        members: Document IDs of the cluster.
        candidates: Existing topics.
        limit: Topics to return at most.

    Returns:
        Proposals, best overlap first, then by descending similarity.
    """

    if not candidates:
        return []
    similarity = np.stack([candidate.centroid for candidate in candidates]) @ centroid
    proposals = []
    for candidate, cosine in zip(candidates, similarity, strict=True):
        shared = len(members & candidate.members)
        proposals.append(Proposal(candidate.id, shared, shared / len(members) if members else 0.0,
                                  shared / len(candidate.members) if candidate.members else 0.0, float(cosine)))
    nearest = sorted(proposals, key=lambda entry: (-entry.similarity, entry.topic_id))
    overlapping = best_overlap(proposals)
    if overlapping is None:
        return nearest[:limit]
    return [overlapping, *(entry for entry in nearest if entry is not overlapping)][:limit]


def propose_removed(centroid: np.ndarray, members: Set[str], removed: Sequence[CandidateTopic], min_shared: float, limit: int) -> list[Proposal]:
    """Pick the topics taken down recently that a new cluster is probably made of.

    Only shared documents count here: a new story close in meaning to one that was taken down must stay a new story.

    Args:
        centroid: Mean of the cluster's original vectors, L2-normalized.
        members: Document IDs of the cluster.
        removed: Topics taken down; `members` holds every document they had in the window.
        min_shared: Share of the smaller of the two that both must hold.
        limit: Topics to return at most.

    Returns:
        Proposals, best overlap first.
    """

    near = [entry for entry in propose(centroid, members, removed, len(removed)) if entry.shared and
            max(entry.cluster_share, entry.topic_share) >= min_shared]
    return sorted(near, key=lambda entry: (-entry.shared, -entry.topic_share, entry.topic_id))[:limit]


def best_overlap(proposals: Sequence[Proposal]) -> Proposal | None:
    """Return the topic sharing most documents with the cluster, or None when no topic shares any."""

    sharing = [entry for entry in proposals if entry.shared]
    return min(sharing, key=lambda entry: (-entry.shared, -entry.topic_share, entry.topic_id)) if sharing else None


def overlap_match(proposals: Sequence[Proposal], params: MatchingParameters) -> Proposal | None:
    """Return the topic a cluster continues judging by shared documents alone.

    Both shares are required: the first stops a broad cluster from swallowing a small topic, the second stops a small
    story from taking over the broad topic it split from.
    """

    best = best_overlap(proposals)
    if best and best.cluster_share >= params.min_cluster_share and best.topic_share >= params.min_topic_share:
        return best
    return None


def decide_without_llm(proposals: Sequence[Proposal], new_id: str, params: MatchingParameters) -> Decision:
    """Decide a cluster when analysis is switched off: continue a topic by overlap, otherwise start one."""

    match = overlap_match(proposals, params)
    return Decision(JOINED, match.topic_id) if match else Decision(CREATED, new_id)


def decide_after_failure(proposals: Sequence[Proposal], params: MatchingParameters) -> Decision:
    """Decide a cluster whose language model call failed: never create a topic nobody checked."""

    match = overlap_match(proposals, params)
    return Decision(JOINED, match.topic_id) if match else Decision(SKIPPED, reason=LLM_FAILED)


def decide_with_llm(verdict: ClusterVerdict, proposals: Sequence[Proposal], new_id: str, params: MatchingParameters) -> Decision:
    """Decide a cluster from the language model's verdict.

    Args:
        verdict: Probabilities for the cluster.
        proposals: Topics it was compared with.
        new_id: ID to use for a new topic.
        params: Matching rules.

    Returns:
        The decision; ties between topics go to the larger overlap.
    """

    one_story = verdict.one_story >= params.llm_min_probability
    # Asked first: a cluster of a known story is never lost because it looks broad this time.
    same = [entry for entry in proposals if verdict.same.get(entry.topic_id, 0.0) >= params.llm_min_probability]
    if same:
        best = min(same, key=lambda entry: (-verdict.same[entry.topic_id], -entry.shared, -entry.similarity, entry.topic_id))
        return Decision(JOINED, best.topic_id, confirmed=one_story)
    if not one_story:
        return Decision(DROPPED, reason=NOT_ONE_STORY)
    if verdict.advertising >= params.llm_min_probability:
        return Decision(DROPPED, reason=ADVERTISING)
    return Decision(CREATED, new_id, confirmed=True)


def main_clusters(clusters: Mapping[int, Set[str]], candidates: Sequence[CandidateTopic]) -> dict[str, tuple[int, float]]:
    """Find the cluster of this run that holds most posts of each existing topic.

    Args:
        clusters: Document IDs per cluster label.
        candidates: Existing topics.

    Returns:
        Cluster label and the share of the topic's posts in it, per topic ID; topics no cluster shares a post with are absent.
    """

    found = {}
    for candidate in candidates:
        shared, label = max(((len(members & candidate.members), -label) for label, members in clusters.items()), default=(0, 0))
        if shared:
            found[candidate.id] = (-label, shared / len(candidate.members))
    return found


def holds_two_topics(members: Set[str], candidates: Sequence[CandidateTopic], min_share: float) -> bool:
    """Tell whether two existing topics each make up a large part of a cluster.

    Such a cluster is dropped whole when the language model sees no single story; counting them shows whether that
    loss is common enough to split clusters instead.
    """

    if not members:
        return False
    return sum(len(members & candidate.members) >= min_share * len(members) for candidate in candidates) >= 2


def assign_loose_posts(vectors: np.ndarray, topic_ids: Sequence[str], centroids: np.ndarray, window_mean: np.ndarray,
                       params: MatchingParameters) -> list[str | None]:
    """Attach single posts to the topic they clearly belong to, for counting only.

    Args:
        vectors: Original unit vectors of the posts `(n, d)`.
        topic_ids: Topics, aligned with `centroids`.
        centroids: Mean vectors of the topics `(m, d)`.
        window_mean: Mean vector of the window, subtracted from both sides.
        params: Matching rules (`loose_min_similarity`, `loose_min_margin`).

    Returns:
        Topic ID per post, or None when no topic is close enough or two are about equally close.
    """

    if not len(vectors) or not topic_ids:
        return [None] * len(vectors)
    posts, _ = center(vectors, window_mean)
    topics, _ = center(centroids, window_mean)
    similarity = posts @ topics.T
    best = similarity.argmax(axis=1)
    top = similarity[np.arange(len(vectors)), best]
    if len(topic_ids) > 1:
        second = np.partition(similarity, -2, axis=1)[:, -2]
    else:
        second = np.full(len(vectors), -1.0)
    # Rounded so a similarity stored as 0.7 in float32 still reaches a threshold of 0.70.
    clear = (np.round(top, 6) >= params.loose_min_similarity) & (np.round(top - second, 6) >= params.loose_min_margin)
    return [topic_ids[index] if ok else None for index, ok in zip(best, clear, strict=True)]
