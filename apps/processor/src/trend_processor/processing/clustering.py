"""Cluster one evaluation window: center the vectors, reduce them with UMAP, group them with HDBSCAN.

Vectors of one window share a common direction, which makes unrelated posts look alike; subtracting the window mean
removes it. Centered vectors are only used to cluster. Stored centroids are means of the original vectors, because
every window has its own mean and centered vectors of two runs cannot be compared.
"""

from __future__ import annotations

import logging
import time
from collections import Counter
from collections.abc import Callable, Sequence
from dataclasses import dataclass, field

import numpy as np

from trend_processor.processing.centering import centered_unit_rows, unit_rows
from trend_processor.worker.schemas import ProcessingParameters

logger = logging.getLogger("trend_processor.processing.clustering")

Reducer = Callable[[np.ndarray, ProcessingParameters], np.ndarray]

# DBCV and silhouette are quadratic in the number of points; a fixed-seed sample keeps them to seconds.
VALIDITY_SAMPLE = 5000
# Scores are reported as integer counters (the Backend stores counts as int64), scaled by this factor.
VALIDITY_SCALE = 1000
REPRESENTATIVE_DOCUMENTS = 3
# Random members show a reader what the cluster really holds; centroid-near documents always look coherent.
SAMPLE_DOCUMENTS = 10


@dataclass(frozen=True)
class Cluster:
    """One discovered cluster.

    Attributes:
        label: Label within this run (>= 0), 0 being the largest cluster.
        members: Indices of member documents in the input order.
        centroid: L2-normalized mean embedding of the members.
        representative: Member indices closest to the centroid.
        sample: Seeded random member indices.
    """

    label: int
    members: list[int]
    centroid: np.ndarray
    representative: list[int]
    sample: list[int]


@dataclass(frozen=True)
class ClusteringResult:
    """Clusters of one run.

    Attributes:
        clusters: Clusters ordered by label.
        labels: Label per input document; -1 marks an outlier.
        skipped_reason: Set when too few documents made clustering impossible.
        validity: Cluster quality counters from `cluster_validity` (scores times 1000); empty when not computable.
    """

    clusters: list[Cluster]
    labels: list[int]
    skipped_reason: str | None = None
    validity: dict[str, int] = field(default_factory=dict)


def normalize(vector: np.ndarray) -> np.ndarray:
    """Return the L2-normalized vector (zero vectors stay zero).

    Args:
        vector: Input vector.

    Returns:
        Normalized float32 vector.
    """

    norm = float(np.linalg.norm(vector))
    return (vector / norm if norm else vector).astype(np.float32)


def too_few_documents(count: int, params: ProcessingParameters) -> bool:
    """Tell whether a window is too small: UMAP needs more points than neighbors, HDBSCAN one possible cluster.

    Args:
        count: Number of documents to cluster.
        params: Run parameters.

    Returns:
        True when clustering must be skipped.
    """

    return count < max(params.min_cluster_size, params.umap_neighbors + 1, params.umap_components + 2)


def reduce(embeddings: np.ndarray, params: ProcessingParameters) -> np.ndarray:
    """Reduce embeddings before HDBSCAN: UMAP exactly as BERTopic does inside `fit_transform`, PCA, or none.

    Args:
        embeddings: L2-normalized float32 matrix `(n, d)`.
        params: Run parameters (UMAP neighbors, components and seed).

    Returns:
        Reduced matrix `(n, umap_components)`; NaN values become 0 like in BERTopic.
    """

    if params.reduction == "pca":
        from sklearn.decomposition import PCA

        components = min(params.umap_components, embeddings.shape[0], embeddings.shape[1])
        return np.asarray(PCA(n_components=components, random_state=params.seed).fit_transform(embeddings), dtype=np.float32)
    if params.reduction == "none":
        # Unit vectors: euclidean distance orders pairs exactly like cosine distance.
        return np.asarray(embeddings, dtype=np.float32)
    from umap import UMAP

    model = UMAP(n_neighbors=params.umap_neighbors, n_components=params.umap_components, min_dist=0.0,
                 metric="cosine", random_state=params.seed, n_jobs=1)
    return np.nan_to_num(model.fit_transform(embeddings))


def cluster(reduced: np.ndarray, params: ProcessingParameters) -> np.ndarray:
    """Cluster reduced embeddings with HDBSCAN.

    Args:
        reduced: Output of `reduce`.
        params: Run parameters (minimum cluster size and samples).

    Returns:
        Raw HDBSCAN label per document; -1 marks an outlier. Labels are not ordered by size yet.
    """

    from hdbscan import HDBSCAN

    model = HDBSCAN(min_cluster_size=params.min_cluster_size, min_samples=params.min_samples,
                    metric="euclidean", cluster_selection_method=params.cluster_selection_method)
    model.fit(reduced)
    return np.asarray(model.labels_, dtype=int)


# Burst pass bounds (plan v0.8 3.4): the second HDBSCAN's min_cluster_size and what a kept burst cluster must show.
BURST_MIN_SIZE, BURST_MAX_SIZE = 15, 40
BURST_TIME_SHARE = 0.7
# A burst cluster may leave its parent cluster only when less than half of the parent falls in the burst window.
BURST_PARENT_RECENT_SHARE = 0.5
# A burst cluster this close (centered cosine) to a main cluster is a part of it, not a new story.
BURST_MAX_MAIN_COSINE = 0.5


def merge(labels: np.ndarray, embeddings: np.ndarray, params: ProcessingParameters, reduced: np.ndarray | None = None,
          ages_hours: np.ndarray | None = None) -> np.ndarray:
    """Adjust the HDBSCAN labels: the burst pass when enabled, otherwise unchanged.

    Args:
        labels: Labels from `cluster`.
        embeddings: Original embeddings in the same order.
        params: Run parameters.
        reduced: Reduced embeddings HDBSCAN clustered (needed by the burst pass).
        ages_hours: Hours between each document's publication and T (needed by the burst pass).

    Returns:
        Labels, with burst clusters appended after the existing ones.
    """

    if params.burst_mode != "on" or reduced is None or ages_hours is None:
        return labels
    return burst_pass(labels, reduced, embeddings, ages_hours, params)


def burst_pass(labels: np.ndarray, reduced: np.ndarray, embeddings: np.ndarray, ages_hours: np.ndarray,
               params: ProcessingParameters) -> np.ndarray:
    """Find small, time-concentrated clusters the main HDBSCAN left as outliers or swallowed (plan v0.8 3.4, ADR-0036).

    The pool is every outlier plus every document of the last `burst_window_hours`. HDBSCAN runs on it again with
    min_cluster_size = clamp(burst_alpha x documents in the window, 15, 40). A burst cluster is kept when at least
    70% of it falls in the window and either it lies mostly inside one main cluster whose posts are mostly older than
    the window (a fresh burst inside a long-running topic), or, spread over outliers and several clusters, its
    centered centroid stays below `BURST_MAX_MAIN_COSINE` to every main cluster. Kept clusters take their outliers, and
    members of a main cluster only while that cluster keeps `min_cluster_size` documents.

    Args:
        labels: Main labels (-1 outliers).
        reduced: Reduced embeddings the main pass clustered.
        embeddings: Normalized embeddings, same order.
        ages_hours: Hours from publication to T per document.
        params: Run parameters.

    Returns:
        New labels; burst clusters get labels after the largest main label.
    """

    from hdbscan import HDBSCAN

    labels = np.asarray(labels, dtype=int).copy()
    in_window = ages_hours <= params.burst_window_hours
    pool = np.flatnonzero((labels < 0) | in_window)
    size = int(min(BURST_MAX_SIZE, max(BURST_MIN_SIZE, round(params.burst_alpha * int(in_window.sum())))))
    if len(pool) < size * 2:
        return labels
    burst = HDBSCAN(min_cluster_size=size, min_samples=params.min_samples, metric="euclidean",
                    cluster_selection_method="eom").fit(reduced[pool]).labels_
    mean = embeddings.mean(axis=0)
    mains = {label: _centered_row(embeddings[labels == label].mean(axis=0), mean) for label in sorted(set(labels) - {-1})}
    remaining = {label: int((labels == label).sum()) for label in mains}
    next_label = max(mains, default=-1) + 1
    for burst_label in sorted(set(burst) - {-1}):
        members = pool[burst == burst_label]
        if in_window[members].mean() < BURST_TIME_SHARE:
            continue
        owners = labels[members]
        dominant, dominant_count = max(((label, int((owners == label).sum())) for label in mains), key=lambda pair: pair[1],
                                       default=(-1, 0))
        if dominant >= 0 and dominant_count * 2 >= len(members):
            # Mostly inside one main cluster: split it out only when that cluster is mostly older posts, i.e. a fresh
            # burst inside a long-running topic (the ecco case); otherwise it is the main cluster's own recent core.
            if in_window[labels == dominant].mean() >= BURST_PARENT_RECENT_SHARE:
                continue
        else:
            centroid = _centered_row(embeddings[members].mean(axis=0), mean)
            if any(float(np.dot(centroid, main)) >= BURST_MAX_MAIN_COSINE for main in mains.values()):
                continue
        taken = []
        for index in members:
            owner = labels[index]
            if owner < 0:
                taken.append(index)
            elif remaining[owner] - 1 >= params.min_cluster_size:
                remaining[owner] -= 1
                taken.append(index)
        if len(taken) < size:
            continue
        labels[taken] = next_label
        logger.info("burst cluster kept", extra={"documents": len(taken), "min_cluster_size": size})
        next_label += 1
    return labels


def _centered_row(vector: np.ndarray, mean: np.ndarray) -> np.ndarray:
    """Return one vector minus the window mean, L2-normalized."""

    return normalize(vector - mean)


def renumber_by_size(labels: np.ndarray) -> list[int]:
    """Number clusters by descending size, so label 0 is the largest whatever HDBSCAN called it.

    Args:
        labels: Raw labels; negative values mark outliers.

    Returns:
        New label per document; clusters of the same size keep the order of their first document.
    """

    sizes = Counter(int(label) for label in labels if label >= 0)
    first = {}
    for index, label in enumerate(labels):
        first.setdefault(int(label), index)
    order = {label: position for position, label in enumerate(sorted(sizes, key=lambda label: (-sizes[label], first[label])))}
    return [order.get(int(label), -1) for label in labels]


def describe(embeddings: np.ndarray, labels: Sequence[int], seed: int) -> list[Cluster]:
    """Build the record of every cluster from the original vectors.

    Args:
        embeddings: L2-normalized original vectors `(n, d)`.
        labels: Final label per document; -1 marks an outlier.
        seed: Run seed for the member sample.

    Returns:
        Clusters ordered by label.
    """

    members: dict[int, list[int]] = {}
    for index, label in enumerate(labels):
        if label >= 0:
            members.setdefault(label, []).append(index)
    clusters = []
    for label in sorted(members):
        indices = members[label]
        centroid = normalize(embeddings[indices].mean(axis=0))
        similarity = embeddings[indices] @ centroid
        closest = [indices[i] for i in np.argsort(-similarity, kind="stable")[:REPRESENTATIVE_DOCUMENTS]]
        rng = np.random.default_rng(seed + label)
        sample = sorted(int(i) for i in rng.choice(indices, size=min(SAMPLE_DOCUMENTS, len(indices)), replace=False))
        clusters.append(Cluster(label, indices, centroid, closest, sample))
    return clusters


def cluster_documents(embeddings: np.ndarray, params: ProcessingParameters, reducer: Reducer | None = None,
                      on_phase: Callable[[str, float], None] | None = None,
                      ages_hours: Sequence[float] | None = None,
                      restore: Callable[[np.ndarray], None] | None = None) -> ClusteringResult:
    """Cluster one window, then describe and score every cluster.

    Args:
        embeddings: L2-normalized float32 matrix `(n, d)`.
        params: Run parameters.
        reducer: Replaces `reduce`, e.g. with a cached version in experiments; must return the same result.
        on_phase: Called after each phase (`center`, `umap`, `hdbscan`, `merge`, `describe`, `validity`) with its
            duration in seconds, so the caller can log and report progress during a long run.
        ages_hours: Hours from publication to T per document; the burst pass needs them.
        restore: Writes the original vectors back into the matrix it is given. When set, `embeddings` is overwritten
            while UMAP runs, so the largest phase holds one copy of the window instead of two, and restored after it.

    Returns:
        Clusters with centroids, representative and sampled members.
    """

    if too_few_documents(len(embeddings), params):
        return ClusteringResult([], [-1] * len(embeddings), skipped_reason="TOO_FEW_DOCUMENTS")
    report = on_phase or (lambda _phase, _seconds: None)
    started = time.perf_counter()

    def phase_done(name: str) -> None:
        nonlocal started
        report(name, time.perf_counter() - started)
        started = time.perf_counter()

    centered = centered_unit_rows(embeddings, in_place=restore is not None)
    phase_done("center")
    reduced = (reducer or reduce)(centered, params)
    # UMAP is the peak of the step: the unit vectors are built after it, once the centered ones are gone.
    del centered
    if restore is not None:
        if np.shares_memory(reduced, embeddings):
            # Without a reduction HDBSCAN reads the centered vectors themselves, so they must survive the restore.
            reduced = reduced.copy()
        restore(embeddings)
    original = unit_rows(embeddings)
    phase_done("umap")
    raw = cluster(reduced, params)
    phase_done("hdbscan")
    labels = renumber_by_size(merge(raw, original, params, reduced, None if ages_hours is None else np.asarray(ages_hours, dtype=float)))
    phase_done("merge")
    clusters = describe(original, labels, params.seed)
    phase_done("describe")
    validity = cluster_validity(reduced, original, labels, params.seed)
    phase_done("validity")
    return ClusteringResult(clusters, labels, None, validity)


def cluster_validity(reduced: np.ndarray | None, embeddings: np.ndarray, labels: Sequence[int], seed: int,
                     max_points: int = VALIDITY_SAMPLE) -> dict[str, int]:
    """Score the partition without labels: silhouette and DBCV (thesis proposal, plan v0.8 section 3.3).

    - `silhouette_milli`: cosine silhouette of clustered documents in the embedding space. It ignores the UMAP
      setting, so runs that reduce differently stay comparable.
    - `silhouette_reduced_milli`: euclidean silhouette in the reduced space HDBSCAN clustered.
    - `dbcv_milli`: density-based clustering validation (Moulavi et al. 2014) in the reduced space; outliers stay
      in the sample, so many outliers lower the score as DBCV intends.

    Args:
        reduced: UMAP output the clusters were found in.
        embeddings: L2-normalized document vectors, same order.
        labels: Final label per document; -1 marks an outlier.
        seed: Run seed, so the sample and the scores are reproducible.
        max_points: Sample size cap.

    Returns:
        Scores times `VALIDITY_SCALE` as integers plus `validity_points`; empty with fewer than two clusters.
    """

    labels = np.asarray(labels, dtype=int)
    if len(set(labels[labels >= 0].tolist())) < 2:
        return {}
    indices = np.arange(len(labels))
    if len(indices) > max_points:
        indices = np.sort(np.random.default_rng(seed).choice(indices, size=max_points, replace=False))
    sample = labels[indices]
    clustered = indices[sample >= 0]
    counts: dict[str, int] = {"validity_points": int(len(indices))}
    if len(set(labels[clustered].tolist())) < 2:
        return counts
    from hdbscan.validity import validity_index
    from sklearn.metrics import silhouette_score

    scores: dict[str, Callable[[], float]] = {
        "silhouette_milli": lambda: silhouette_score(embeddings[clustered], labels[clustered], metric="cosine"),
    }
    if reduced is not None:
        scores["silhouette_reduced_milli"] = lambda: silhouette_score(reduced[clustered], labels[clustered], metric="euclidean")
        scores["dbcv_milli"] = lambda: validity_index(np.asarray(reduced[indices], dtype=np.float64), sample)
    for name, compute in scores.items():
        try:
            value = float(compute())
        except (ValueError, FloatingPointError, ZeroDivisionError) as error:
            # A degenerate sample (e.g. a cluster of identical points) leaves this score out; clustering stands.
            logger.warning("cluster validity score not computable", extra={"score": name, "error": str(error)})
            continue
        if np.isfinite(value):
            counts[name] = round(value * VALIDITY_SCALE)
    return counts
