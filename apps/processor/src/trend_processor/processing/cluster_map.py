"""Build bounded display-only maps without changing clustering or calling an encoder."""

from __future__ import annotations

import logging
from dataclasses import replace
from datetime import datetime, timezone

import numpy as np
from pymongo.database import Database

from trend_processor.storage.processing import (
    EligibleDocument,
    selected_documents,
    write_run_cluster_map,
)

logger = logging.getLogger(__name__)


def project_coordinates(vectors: np.ndarray, seed: int, *, run_id: str = "") -> dict[str, np.ndarray]:
    """Compute display-only PCA/UMAP layouts without labels or external model calls.

    Args:
        vectors: Finite sampled embedding matrix, in frozen document order.
        seed: Reproducible UMAP seed.
        run_id: Logging context for a failed UMAP projection.

    Returns:
        Normalized coordinate matrices. PCA remains available if UMAP fails.

    Raises:
        ValueError: The matrix is not two-dimensional or contains nonfinite values.
    """
    if vectors.ndim != 2 or not np.isfinite(vectors).all():
        raise ValueError("projection requires finite two-dimensional embeddings")
    count = len(vectors)
    zero = np.zeros((count, 2), dtype=float)
    if count < 2 or np.all(vectors == vectors[0]):
        return {"pca_2d": zero.copy(), "umap_2d": zero.copy()}
    from sklearn.decomposition import PCA
    dimensions = min(2, vectors.shape[1], count)
    pca = zero.copy()
    pca[:, :dimensions] = PCA(n_components=dimensions, svd_solver="full").fit_transform(vectors)
    layouts = {"pca_2d": pca}
    if count >= 4:
        try:
            from umap import UMAP
            xy = UMAP(n_components=2, n_neighbors=min(15, count - 1), init="random",
                      random_state=seed, n_jobs=1, metric="cosine").fit_transform(vectors)
            if not np.isfinite(xy).all():
                raise ValueError("nonfinite UMAP coordinates")
            layouts["umap_2d"] = xy
        except Exception:
            logger.warning("cluster map UMAP failed; falling back to PCA", extra={"run_id": run_id}, exc_info=True)
    for xy in layouts.values():
        xy -= (xy.max(axis=0) + xy.min(axis=0)) / 2
        extent = float(np.abs(xy).max())
        if extent:
            xy /= extent
    return layouts


def sample_indices(labels: list[int], seed: int, max_points: int = 2500) -> np.ndarray:
    """Return deterministic stratified indices, prioritizing clusters of at most 80 members.

    Args:
        labels: Final label per document, including -1 for outliers.
        seed: Sampling seed.
        max_points: Hard point budget; must be nonnegative.

    Returns:
        Sorted unique input indices. Small clusters are complete when their total fits.

    Raises:
        ValueError: The budget is negative.
    """
    if max_points < 0:
        raise ValueError("max_points must be nonnegative")
    values = np.asarray(labels)
    groups = {int(label): np.flatnonzero(values == label) for label in np.unique(values)}
    small = [g for label, g in groups.items() if label >= 0 and len(g) <= 80]
    large = [g for label, g in groups.items() if label < 0 or len(g) > 80]
    rng = np.random.default_rng(seed)
    selected: list[int] = []
    for tier in (small, large):
        budget = min(max_points - len(selected), sum(map(len, tier)))
        if not budget:
            continue
        sizes = np.asarray([len(g) for g in tier])
        exact = budget * sizes / sizes.sum()
        quotas = np.floor(exact).astype(int)
        # Largest remainders conserve the exact budget, with stable ties by label.
        for i in np.argsort(-(exact - quotas), kind="stable")[:budget - int(quotas.sum())]:
            quotas[i] += 1
        for group, count in zip(tier, quotas, strict=True):
            selected.extend(int(i) for i in rng.choice(group, size=int(count), replace=False))
    return np.asarray(sorted(selected), dtype=int)


def build_cluster_map(run_id: str, documents: list[EligibleDocument], embeddings: np.ndarray, labels: list[int],
                      clusters: list[dict], *, seed: int,
                      max_points: int = 2500, projection: str = "umap_2d") -> dict:
    """Project a run sample to two dimensions with the final cluster of every point.

    Args:
        run_id: Owning run identifier.
        documents: Documents with id, source and text in embedding order.
        embeddings: Finite matrix in document order.
        labels: Final stored labels.
        clusters: Stored cluster metadata, without binary centroids in the output.
        seed: Reproducible sampling and projection seed.
        max_points: Hard sample cap.
        projection: Preferred default layout; both layouts are saved when possible. UMAP failures use PCA.

    Returns:
        BSON-compatible run_cluster_maps document with full-population cluster counts.

    Raises:
        ValueError: Input dimensions, projection or vectors are invalid.
    """
    if embeddings.ndim != 2:
        raise ValueError("embeddings must be a two-dimensional matrix")
    if len(documents) != len(labels) or len(documents) != len(embeddings):
        raise ValueError("documents, labels and embeddings must align")
    if projection not in {"pca_2d", "umap_2d"} or not np.isfinite(embeddings).all():
        raise ValueError("invalid projection or nonfinite embeddings")
    indices = sample_indices(labels, seed, max_points)
    vectors = embeddings[indices]
    layouts = project_coordinates(vectors, seed, run_id=run_id)
    actual_projection = projection if projection in layouts else "pca_2d"
    xy = layouts[actual_projection]
    points = []
    for position, index in enumerate(indices):
        document = documents[index]
        point = {"document_id": document.id, "x": round(float(xy[position, 0]), 4),
                 "y": round(float(xy[position, 1]), 4), "label": int(labels[index]),
                 "source": document.source, "preview": document.text[:120],
                 "positions": {name: {"x": round(float(coords[position, 0]), 4),
                                      "y": round(float(coords[position, 1]), 4)} for name, coords in layouts.items()}}
        points.append(point)
    summaries = []
    cluster_rows = list(clusters)
    outlier_indices = np.flatnonzero(np.asarray(labels) == -1)
    if len(outlier_indices):
        sources: dict[str, int] = {}
        for index in outlier_indices:
            source = documents[index].source
            sources[source] = sources.get(source, 0) + 1
        cluster_rows.append({"label": -1, "size": len(outlier_indices), "sources": sources})
    for cluster in cluster_rows:
        label = int(cluster["label"])
        summary = {key: cluster[key] for key in ("label", "size", "sources", "representative_document_ids") if key in cluster}
        summary["sampled_size"] = sum(p["label"] == label for p in points)
        summaries.append(summary)
    return {"_id": run_id, "run_id": run_id, "projection": actual_projection,
            "projections": list(layouts),
            "total_documents": len(documents), "sampled_documents": len(points), "max_points": max_points,
            "created_at": datetime.now(timezone.utc), "clusters": summaries, "points": points}


def persist_cluster_map(db: Database, run_id: str, documents: list[EligibleDocument], embeddings: np.ndarray, labels: list[int],
                        clusters: list[dict], *, seed: int, max_points: int = 2500, **options) -> bool:
    """Best-effort map write; return False and log context on failure without failing clustering.

    Only the sampled documents show a text preview, so only their texts are loaded.

    Args:
        db: Mongo database.
        run_id: Owning run.
        documents: Ordered documents; their texts may be empty.
        embeddings: Ordered vectors.
        labels: Final labels.
        clusters: Cluster metadata.
        seed: Reproducible sampling and projection seed.
        max_points: Hard sample cap.
        options: Other keyword arguments for build_cluster_map.

    Returns:
        Whether the map was persisted successfully.
    """
    try:
        shown = [documents[index].id for index in sample_indices(labels, seed, max_points)]
        texts = {document.id: document.text for document in selected_documents(db, run_id, document_ids=shown)}
        documents = [replace(document, text=texts[document.id]) if document.id in texts else document for document in documents]
        result = build_cluster_map(run_id, documents, embeddings, labels, clusters, seed=seed, max_points=max_points, **options)
        write_run_cluster_map(db, result)
        return True
    except Exception:
        logger.warning("cluster map generation failed", extra={"run_id": run_id, "step": "CLUSTER_DOCUMENTS"}, exc_info=True)
        return False
