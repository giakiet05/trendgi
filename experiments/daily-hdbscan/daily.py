"""Daily clustering experiment: UMAP + HDBSCAN per UTC day, then link the daily clusters across days.

Stage A clusters each publication day on its own with the processor's `reduce` and `cluster` (pipeline UMAP
parameters, a smaller `min_cluster_size`), so a burst that lives on one day is dense against that day's posts only.
Stage B links the daily clusters into window topics from their centroids in the original embedding space:
- `cc<t>`: connected components of the graph whose edges join daily clusters with centroid cosine >= t;
- `hdb`: UMAP + HDBSCAN on the daily-cluster centroids, weighted by post count like the two-stage lab's stage 2.
Daily outliers either stay outliers or join the nearest linked topic when their cosine to its centroid clears a
threshold. Both cosine steps (`cc<t>` and the outlier assignment) use centered vectors (window mean subtracted, then
normalized again, like the processor's query relevance): raw cosines of this encoder sit around 0.95 for unrelated
posts, so any threshold in the brief's 0.85-0.9 range would join every daily cluster into one topic. No final topic is dropped for size: every daily cluster already holds at least the daily
`min_cluster_size` posts, and dropping small topics would remove exactly the one-day bursts under test.
"""

from __future__ import annotations

import time

import numpy as np
from scipy.sparse import csr_matrix
from scipy.sparse.csgraph import connected_components
from twostage import BASE_PARAMS, normalize_rows, params

DAILY_MIN_SAMPLES = 5


def day_groups(days: np.ndarray) -> dict[int, np.ndarray]:
    """Group row indices by UTC day.

    Args:
        days: Day index per row.

    Returns:
        Day -> sorted row indices, days in ascending order.
    """

    days = np.asarray(days)
    return {int(day): np.flatnonzero(days == day) for day in np.unique(days)}


def center(embeddings: np.ndarray) -> np.ndarray:
    """Subtract the mean row and normalize again, so cosine reflects differences between posts, not the encoder's
    shared direction.

    Args:
        embeddings: Matrix `(n, d)`.

    Returns:
        Float32 matrix `(n, d)` of unit (or zero) rows.
    """

    matrix = np.asarray(embeddings, dtype=np.float32)
    return normalize_rows(matrix - matrix.mean(axis=0, dtype=np.float64).astype(np.float32))


def too_small(count: int, min_cluster_size: int) -> bool:
    """Tell whether a day has too few posts to cluster (the processor's skip rule with the daily parameters).

    Args:
        count: Posts of the day.
        min_cluster_size: Daily HDBSCAN minimum cluster size.

    Returns:
        True when the day must be left as outliers.
    """

    return count < max(min_cluster_size, BASE_PARAMS["umap_neighbors"] + 1, BASE_PARAMS["umap_components"] + 2)


def centroids_of(embeddings: np.ndarray, labels: np.ndarray, count: int) -> tuple[np.ndarray, np.ndarray]:
    """Compute the unit-length mean embedding and the size of every label 0..count-1.

    Args:
        embeddings: Matrix `(n, d)`.
        labels: Label per row (-1 rows are ignored).
        count: Number of labels.

    Returns:
        Centroids `(count, d)` (normalized) and sizes `(count,)`.
    """

    labels = np.asarray(labels, dtype=np.int64)
    kept = labels >= 0
    sums = np.zeros((count, embeddings.shape[1]), dtype=np.float64)
    np.add.at(sums, labels[kept], np.asarray(embeddings[kept], dtype=np.float64))
    sizes = np.bincount(labels[kept], minlength=count).astype(np.int64)
    return normalize_rows(sums), sizes


def stage_a(embeddings: np.ndarray, days: np.ndarray, seed: int, min_cluster_size: int,
            min_samples: int = DAILY_MIN_SAMPLES) -> tuple[np.ndarray, np.ndarray, np.ndarray, np.ndarray, list[dict]]:
    """Cluster every UTC day on its own.

    Args:
        embeddings: Normalized matrix `(n, d)`.
        days: Day index per row.
        seed: UMAP seed.
        min_cluster_size: Daily HDBSCAN minimum cluster size.
        min_samples: Daily HDBSCAN minimum samples.

    Returns:
        Daily-cluster ID per row (-1 outlier; IDs are unique across days), centroid `(m, d)`, size and day of each
        daily cluster, and per-day facts (posts, clusters, outliers, seconds).
    """

    from trend_processor.processing.clustering import cluster, reduce

    run = params(seed, min_cluster_size=min_cluster_size, min_samples=min(min_samples, min_cluster_size))
    assignment = np.full(len(embeddings), -1, dtype=np.int64)
    cluster_days: list[int] = []
    facts = []
    for day, rows in day_groups(days).items():
        started = time.perf_counter()
        if too_small(len(rows), min_cluster_size):
            facts.append({"day": day, "posts": int(len(rows)), "clusters": 0, "outliers": int(len(rows)), "seconds": 0.0, "skipped": True})
            continue
        labels = cluster(reduce(np.asarray(embeddings[rows], dtype=np.float32), run), run)
        found = sorted(set(labels.tolist()) - {-1})
        offset = len(cluster_days)
        remap = {label: offset + rank for rank, label in enumerate(found)}
        assignment[rows] = [remap.get(int(label), -1) for label in labels]
        cluster_days.extend([day] * len(found))
        facts.append({"day": day, "posts": int(len(rows)), "clusters": len(found), "outliers": int((labels < 0).sum()),
                      "seconds": round(time.perf_counter() - started, 1), "skipped": False})
    centroids, sizes = centroids_of(embeddings, assignment, len(cluster_days))
    return assignment, centroids, sizes, np.array(cluster_days, dtype=np.int64), facts


def link_components(centroids: np.ndarray, threshold: float) -> np.ndarray:
    """Link daily clusters whose centroid cosine reaches `threshold` (single linkage through connected components).

    Args:
        centroids: Normalized daily-cluster centroids `(m, d)`.
        threshold: Minimum cosine of an edge.

    Returns:
        Topic per daily cluster, numbered 0..t-1 by the order of their first daily cluster.
    """

    if not len(centroids):
        return np.zeros(0, dtype=np.int64)
    similarity = np.asarray(centroids, dtype=np.float32) @ np.asarray(centroids, dtype=np.float32).T
    _, labels = connected_components(csr_matrix(similarity >= threshold), directed=False)
    return renumber(labels)


def link_hdbscan(centroids: np.ndarray, sizes: np.ndarray, seed: int) -> tuple[np.ndarray, dict]:
    """Link daily clusters with UMAP + HDBSCAN on their centroids, weighted by post count like the two-stage `posts`.

    `min_cluster_size` is the pipeline's 100 posts divided by the mean daily-cluster size (at least 2). A daily
    cluster HDBSCAN leaves as noise is not dropped: it becomes a one-cluster topic of its own.

    Args:
        centroids: Normalized daily-cluster centroids `(m, d)`.
        sizes: Posts per daily cluster.
        seed: UMAP seed.

    Returns:
        Topic per daily cluster (0..t-1) and stage facts (points, min_cluster_size, linked clusters).
    """

    from trend_processor.processing.clustering import cluster, reduce

    count = len(centroids)
    min_size = max(2, round(BASE_PARAMS["min_cluster_size"] / float(np.mean(sizes)))) if count else 2
    if count <= max(min_size, BASE_PARAMS["umap_components"] + 2):
        return np.arange(count, dtype=np.int64), {"points": count, "min_cluster_size": min_size, "linked": 0}
    run = params(seed, min_cluster_size=min_size, min_samples=min(BASE_PARAMS["min_samples"], min_size),
                 umap_neighbors=min(BASE_PARAMS["umap_neighbors"], count - 1))
    raw = cluster(reduce(normalize_rows(centroids), run), run)
    linked = int((raw >= 0).sum())
    # Noise centroids get labels after every HDBSCAN cluster, one each.
    top = int(raw.max()) + 1 if linked else 0
    noise = np.flatnonzero(raw < 0)
    raw = raw.copy()
    raw[noise] = top + np.arange(len(noise))
    return renumber(raw), {"points": count, "min_cluster_size": min_size, "linked": linked}


def renumber(labels: np.ndarray) -> np.ndarray:
    """Renumber non-negative labels 0..t-1 in order of first appearance (-1 stays -1)."""

    mapping: dict[int, int] = {}
    out = np.full(len(labels), -1, dtype=np.int64)
    for index, label in enumerate(np.asarray(labels).tolist()):
        if label >= 0:
            out[index] = mapping.setdefault(int(label), len(mapping))
    return out


def assign_noise(embeddings: np.ndarray, labels: np.ndarray, threshold: float) -> tuple[np.ndarray, int]:
    """Give each outlier the nearest topic when its cosine to that topic's centroid reaches `threshold`.

    Args:
        embeddings: Normalized matrix `(n, d)`.
        labels: Topic per row (-1 outlier).
        threshold: Minimum cosine to join a topic.

    Returns:
        New labels and the number of outliers assigned.
    """

    labels = np.asarray(labels, dtype=np.int64).copy()
    count = int(labels.max()) + 1 if (labels >= 0).any() else 0
    outliers = np.flatnonzero(labels < 0)
    if not count or not len(outliers):
        return labels, 0
    centroids, _ = centroids_of(embeddings, labels, count)
    assigned = 0
    # Chunks keep the similarity block small at 66k rows.
    for start in range(0, len(outliers), 4096):
        rows = outliers[start:start + 4096]
        similarity = np.asarray(embeddings[rows], dtype=np.float32) @ centroids.T
        best = similarity.argmax(axis=1)
        hit = similarity[np.arange(len(rows)), best] >= threshold
        labels[rows[hit]] = best[hit]
        assigned += int(hit.sum())
    return labels, assigned


def document_topics(assignment: np.ndarray, topic_of_cluster: np.ndarray) -> np.ndarray:
    """Map each row's daily cluster to its linked topic (-1 stays -1).

    Args:
        assignment: Daily-cluster ID per row.
        topic_of_cluster: Topic per daily cluster.

    Returns:
        Topic per row.
    """

    assignment = np.asarray(assignment, dtype=np.int64)
    out = np.full(len(assignment), -1, dtype=np.int64)
    kept = assignment >= 0
    out[kept] = np.asarray(topic_of_cluster, dtype=np.int64)[assignment[kept]]
    return out
