"""Shared pieces of the two-stage clustering experiment (plan v0.9 section 3.6.4).

Stage 1 (stage1_spark.py) splits documents into partitions and turns each partition into KMeans micro-clusters.
Stage 2 (this module) runs UMAP + HDBSCAN on the micro-cluster centroids and maps the labels back to documents.
The baselines reuse the processor's own `reduce` and `cluster` (CLUSTER_DOCUMENTS with the burst pass off, as in
`bt-66k-v08-episode`), so the full-clustering arm is the pipeline's clustering, not a re-implementation.
"""

from __future__ import annotations

import json
import time
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path
from types import SimpleNamespace

import numpy as np

# Clustering parameters of `bt-66k-v08-episode` (report `parameters.first`); the burst pass is off there.
BASE_PARAMS = {"reduction": "umap", "umap_neighbors": 10, "umap_components": 5, "min_cluster_size": 100, "min_samples": 5,
               "cluster_selection_method": "eom"}
# Per-dimension noise of the synthetic copies used for cost runs: a copy keeps cosine ~0.995 to its original.
COPY_NOISE = 0.1 / np.sqrt(1024)
NOISE_SEED = 20261201


@dataclass(frozen=True)
class Window:
    """Clustering input of one exported run.

    Attributes:
        embeddings: L2-normalized float32 matrix `(n, d)` in CLUSTER_DOCUMENTS order.
        meta: One dict per row (document ID, content item ID, source, published_at, stored label, Learjet flag).
        days: UTC day index (days since the epoch) of each row's publication.
        present: Content item IDs of every selected document of the run, excluded ones included.
        evaluated_at: Evaluation time of the run.
    """

    embeddings: np.ndarray
    meta: list[dict]
    days: np.ndarray
    present: frozenset[str]
    evaluated_at: datetime


def parse_utc(value: str) -> datetime:
    """Parse a `YYYY-MM-DDTHH:MM:SSZ` string as an aware UTC datetime."""

    return datetime.strptime(value, "%Y-%m-%dT%H:%M:%SZ").replace(tzinfo=timezone.utc)


def load_window(directory: Path, mmap: bool = False) -> Window:
    """Load what export_window.py wrote.

    Args:
        directory: Export directory.
        mmap: Memory-map the embeddings instead of reading them (for Spark tasks reading slices).

    Returns:
        The window.
    """

    meta = [json.loads(line) for line in (directory / "meta.jsonl").read_text(encoding="utf-8").splitlines() if line]
    days = np.array([int(parse_utc(row["published_at"]).timestamp() // 86400) for row in meta], dtype=np.int64)
    run = json.loads((directory / "run.json").read_text(encoding="utf-8"))
    present = frozenset(json.loads((directory / "present.json").read_text(encoding="utf-8")))
    embeddings = np.load(directory / "embeddings.npy", mmap_mode="r" if mmap else None)
    return Window(embeddings, meta, days, present, parse_utc(run["evaluated_at"]))


def params(seed: int, **overrides) -> SimpleNamespace:
    """Build the parameter object the processor's `reduce` and `cluster` read.

    Args:
        seed: UMAP random state.
        **overrides: Values replacing `BASE_PARAMS`.

    Returns:
        Namespace with the attributes `reduce` and `cluster` use.
    """

    return SimpleNamespace(**{**BASE_PARAMS, "seed": seed, **overrides})


def copy_rows(base: np.ndarray, global_ids: np.ndarray) -> np.ndarray:
    """Return the synthetic rows `global_ids` of a dataset made of noisy copies of `base`.

    Row `g` is copy `g // n` of base row `g % n`; copy 0 is the base row itself, later copies add Gaussian noise
    seeded by the row ID (so any process rebuilds the same row) and are normalized again. Used only to measure cost.

    Args:
        base: Base matrix `(n, d)` (normalized).
        global_ids: Synthetic row IDs.

    Returns:
        Float32 matrix `(len(global_ids), d)`.
    """

    n, dimension = base.shape
    rows = np.asarray(base[global_ids % n], dtype=np.float32)
    copies = global_ids // n
    for position in np.flatnonzero(copies > 0):
        rng = np.random.default_rng([NOISE_SEED, int(global_ids[position])])
        row = rows[position] + rng.normal(0.0, COPY_NOISE, dimension).astype(np.float32)
        rows[position] = row / np.linalg.norm(row)
    return rows


def full_clustering(embeddings: np.ndarray, seed: int) -> tuple[np.ndarray, dict]:
    """Cluster every document like CLUSTER_DOCUMENTS of the reference series (UMAP + HDBSCAN, burst pass off).

    Args:
        embeddings: Normalized matrix `(n, d)`.
        seed: UMAP seed.

    Returns:
        HDBSCAN label per document (-1 outlier) and phase durations in seconds.
    """

    from trend_processor.processing.clustering import cluster, reduce

    run = params(seed)
    started = time.perf_counter()
    reduced = reduce(np.asarray(embeddings, dtype=np.float32), run)
    umap_seconds = time.perf_counter() - started
    labels = cluster(reduced, run)
    return labels, {"umap": round(umap_seconds, 1), "hdbscan": round(time.perf_counter() - started - umap_seconds, 1)}


def stratified_sample(keys: list[str], fraction: float, seed: int) -> np.ndarray:
    """Draw the same fraction of rows from every stratum.

    Args:
        keys: Stratum key per row (e.g. source and day).
        fraction: Share of each stratum to draw (at least one row per stratum).
        seed: Random seed.

    Returns:
        Sorted row indices of the sample.
    """

    rng = np.random.default_rng(seed)
    groups: dict[str, list[int]] = {}
    for index, key in enumerate(keys):
        groups.setdefault(key, []).append(index)
    chosen = []
    for key in sorted(groups):
        members = np.array(groups[key])
        size = max(1, round(fraction * len(members)))
        chosen.extend(rng.choice(members, size=size, replace=False).tolist())
    return np.array(sorted(chosen), dtype=np.int64)


def sample_fit(embeddings: np.ndarray, keys: list[str], seed: int, fraction: float) -> tuple[np.ndarray, dict]:
    """Plan section 3.6.3 baseline: fit UMAP and HDBSCAN on a stratified sample, predict the rest.

    `min_cluster_size` is scaled by the sample fraction, so a cluster needs the same share of the window as in the
    full fit. The rest is placed with `umap.transform` and `hdbscan.approximate_predict`.

    Args:
        embeddings: Normalized matrix `(n, d)`.
        keys: Stratum key per row.
        seed: Seed of the sample and of UMAP.
        fraction: Sample share.

    Returns:
        Label per document and phase durations in seconds.
    """

    from hdbscan import HDBSCAN, approximate_predict
    from umap import UMAP

    started = time.perf_counter()
    sample = stratified_sample(keys, fraction, seed)
    rest = np.setdiff1d(np.arange(len(embeddings)), sample)
    run = params(seed)
    reducer = UMAP(n_neighbors=run.umap_neighbors, n_components=run.umap_components, min_dist=0.0, metric="cosine",
                   random_state=seed, n_jobs=1)
    reduced_sample = np.nan_to_num(reducer.fit_transform(embeddings[sample]))
    fit_seconds = time.perf_counter() - started
    model = HDBSCAN(min_cluster_size=max(2, round(run.min_cluster_size * fraction)), min_samples=run.min_samples,
                    metric="euclidean", cluster_selection_method="eom", prediction_data=True).fit(reduced_sample)
    labels = np.full(len(embeddings), -1, dtype=int)
    labels[sample] = model.labels_
    predict_started = time.perf_counter()
    if len(rest):
        reduced_rest = np.nan_to_num(reducer.transform(embeddings[rest]))
        labels[rest] = approximate_predict(model, reduced_rest)[0]
    return labels, {"fit": round(fit_seconds, 1), "predict": round(time.perf_counter() - predict_started, 1),
                    "sample": int(len(sample))}


def normalize_rows(matrix: np.ndarray) -> np.ndarray:
    """Return a float32 copy of `matrix` with unit rows (zero rows stay zero)."""

    matrix = np.asarray(matrix, dtype=np.float32)
    norms = np.linalg.norm(matrix, axis=1, keepdims=True)
    return matrix / np.where(norms == 0, 1, norms)


def block_majority(labels: np.ndarray, sizes: np.ndarray) -> np.ndarray:
    """Collapse labels of repeated points back to one label per original point.

    Args:
        labels: Labels of `np.repeat(points, sizes)`, in that order.
        sizes: Repeat count per original point (all > 0).

    Returns:
        Most common label of each block; ties go to the smallest label (-1 first).
    """

    out = np.empty(len(sizes), dtype=int)
    start = 0
    for index, size in enumerate(sizes):
        values, counts = np.unique(labels[start:start + size], return_counts=True)
        out[index] = int(values[np.argmax(counts)])
        start += size
    return out


def drop_small_clusters(labels: np.ndarray, sizes: np.ndarray, min_posts: int) -> np.ndarray:
    """Turn clusters of micro-clusters into noise when they hold fewer than `min_posts` documents.

    Args:
        labels: Label per micro-cluster (-1 noise).
        sizes: Documents per micro-cluster.
        min_posts: Minimum documents of a kept cluster (the pipeline's `min_cluster_size`).

    Returns:
        New labels, renumbered 0..m-1 in order of first appearance; dropped clusters become -1.
    """

    labels = np.asarray(labels, dtype=int)
    posts = {label: int(sizes[labels == label].sum()) for label in set(labels.tolist()) - {-1}}
    kept = {label: rank for rank, label in enumerate(sorted(label for label, total in posts.items() if total >= min_posts))}
    return np.array([kept.get(int(label), -1) for label in labels], dtype=int)


def stage2(centroids: np.ndarray, sizes: np.ndarray, seed: int, weighting: str) -> tuple[np.ndarray, dict]:
    """Cluster micro-cluster centroids with UMAP + HDBSCAN.

    HDBSCAN takes no sample weights, so two ways are tried (plan 3.6.4 known risks):
    - `repeat`: every centroid is repeated once per document, then the pipeline parameters apply unchanged
      (`min_cluster_size` = 100 documents). Stage-2 input grows with n again.
    - `posts`: one point per centroid; `min_cluster_size` becomes 100 / mean micro-cluster size centroids
      (at least 2), and a selected cluster holding fewer than 100 documents becomes noise. An approximation:
      EOM still compares stability in centroid units, only the final size check is in documents.

    Args:
        centroids: Micro-cluster centroids `(k, d)`.
        sizes: Documents per micro-cluster (all > 0).
        seed: UMAP seed.
        weighting: `repeat` or `posts`.

    Returns:
        Label per micro-cluster (-1 noise) and stage-2 facts (points, min_cluster_size, seconds).

    Raises:
        ValueError: Unknown weighting.
    """

    from trend_processor.processing.clustering import cluster, reduce

    points = normalize_rows(centroids)
    sizes = np.asarray(sizes, dtype=np.int64)
    started = time.perf_counter()
    if weighting == "repeat":
        run = params(seed)
        repeated = np.repeat(points, sizes, axis=0)
        labels = block_majority(cluster(reduce(repeated, run), run), sizes)
        facts = {"points": int(len(repeated)), "min_cluster_size": run.min_cluster_size}
    elif weighting == "posts":
        min_size = max(2, round(BASE_PARAMS["min_cluster_size"] / float(sizes.mean())))
        run = params(seed, min_cluster_size=min_size, min_samples=min(BASE_PARAMS["min_samples"], min_size),
                     umap_neighbors=min(BASE_PARAMS["umap_neighbors"], len(points) - 1))
        labels = drop_small_clusters(cluster(reduce(points, run), run), sizes, BASE_PARAMS["min_cluster_size"])
        facts = {"points": int(len(points)), "min_cluster_size": min_size}
    else:
        raise ValueError(f"unknown weighting {weighting}")
    return labels, {**facts, "seconds": round(time.perf_counter() - started, 1)}


def map_back(assignment: np.ndarray, micro_labels: np.ndarray) -> np.ndarray:
    """Give each document the stage-2 label of its micro-cluster.

    Args:
        assignment: Micro-cluster index per document.
        micro_labels: Stage-2 label per micro-cluster (-1 noise, whose documents become outliers).

    Returns:
        Label per document.
    """

    return np.asarray(micro_labels, dtype=int)[np.asarray(assignment, dtype=np.int64)]
