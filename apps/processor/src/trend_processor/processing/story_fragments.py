"""Consolidate duplicate-heavy same-story fragments without changing the neighbor graph."""

from __future__ import annotations

import unicodedata
from collections.abc import Sequence

import numpy as np
from scipy import sparse

from trend_processor.processing.graph_clustering import RunFeatures


def _unit(vector: np.ndarray) -> np.ndarray:
    """Normalize an embedding sum, preserving a zero vector.

    Args:
        vector: Dense embedding sum.

    Returns:
        Unit centroid, or a zero vector when there is no semantic evidence.
    """

    norm = float(np.linalg.norm(vector))
    return vector / norm if norm > 0.0 else np.zeros_like(vector)


def _sparse_unit(vector: sparse.csr_matrix) -> sparse.csr_matrix:
    """Normalize a lexical sum without dividing an empty vocabulary by zero.

    Args:
        vector: One-row sparse TF-IDF sum.

    Returns:
        Sparse unit centroid, or the original zero row.
    """

    norm = float(np.sqrt(vector.multiply(vector).sum()))
    return (vector / norm).tocsr() if norm > 0.0 else vector


def merge_repeated_story_fragments(
    labels: Sequence[int] | np.ndarray,
    features: RunFeatures | None,
    texts: Sequence[str],
    *,
    min_emb: float = 0.79,
    min_lex: float = 0.25,
    min_duplicate_share: float = 0.50,
    precomputed_cluster_sums: tuple[np.ndarray, sparse.csr_matrix] | None = None,
) -> np.ndarray:
    """Join copied fragments to larger related clusters using frozen original anchors.

    Args:
        labels: Cluster label per input document; negative labels remain outliers.
        features: Centered embeddings and sparse TF-IDF in the same document order; may be None
            when `precomputed_cluster_sums` is provided.
        texts: Original analysis text per document.
        min_emb: Minimum centered embedding centroid cosine against an anchor.
        min_lex: Minimum lexical centroid cosine against that same anchor.
        min_duplicate_share: Required excess-copy count divided by the original
            fragment size. Only nonempty NFC/casefold/whitespace-normalized texts
            supply duplicate evidence; missing text still counts in the denominator.
        precomputed_cluster_sums: Optional `(emb_sums, lexical_sums_csr)` aligned with sorted
            non-negative unique `cluster_ids` (used by Spark path to avoid collecting full matrices).

    Returns:
        A new label array preserving every document and mapping qualifying copied
        satellites to their largest eligible original anchor. Anchors never drift after
        a merge, so a satellite cannot bridge two otherwise distinct stories.

    Raises:
        ValueError: If thresholds are invalid or document counts do not agree.
    """

    if not 0.0 <= min_emb <= 1.0 or not 0.0 <= min_lex <= 1.0:
        raise ValueError("same-story cosine thresholds must be between zero and one")
    if not 0.0 < min_duplicate_share <= 1.0:
        raise ValueError("duplicate share must be greater than zero and at most one")
    result = np.asarray(labels, dtype=int).copy()
    if result.ndim != 1 or len(texts) != len(result):
        raise ValueError("labels, features and texts must contain the same documents")
    if precomputed_cluster_sums is None:
        if features is None:
            raise ValueError("either features or precomputed_cluster_sums must be provided")
        if features.emb_centered.shape[0] != len(result) or features.tfidf.shape[0] != len(result):
            raise ValueError("labels, features and texts must contain the same documents")
    cluster_ids = sorted(int(label) for label in np.unique(result) if label >= 0)
    if len(cluster_ids) < 2:
        return result

    groups = [np.flatnonzero(result == label) for label in cluster_ids]
    order = sorted(range(len(groups)), key=lambda index: (-len(groups[index]), cluster_ids[index]))
    if precomputed_cluster_sums is not None:
        emb_sums = np.asarray(precomputed_cluster_sums[0], dtype=np.float64)
        lex_mat = precomputed_cluster_sums[1].tocsr()
        lexical_sums = [lex_mat.getrow(i) for i in range(len(groups))]
    elif features is not None:
        emb_sums = np.stack([features.emb_centered[group].sum(axis=0, dtype=np.float64) for group in groups])
        lexical_sums = [sparse.csr_matrix(features.tfidf[group].sum(axis=0)) for group in groups]
    else:
        raise ValueError("either features or precomputed_cluster_sums must be provided")
    centers = np.stack([_unit(vector) for vector in emb_sums])
    lexical_centers = [_sparse_unit(vector) for vector in lexical_sums]
    anchors: list[int] = []
    parents = np.arange(len(groups))

    for index in order:
        if not anchors:
            anchors.append(index)
            continue
        normalized = [" ".join(unicodedata.normalize("NFC", texts[int(pos)]).casefold().split())
                      for pos in groups[index]]
        nonempty = [text for text in normalized if text]
        duplicate_share = (len(nonempty) - len(set(nonempty))) / len(groups[index])
        if duplicate_share < min_duplicate_share:
            anchors.append(index)
            continue

        semantic = centers[anchors] @ centers[index]
        lexical = (sparse.vstack([lexical_centers[anchor] for anchor in anchors], format="csr")
                   @ lexical_centers[index].T).toarray().ravel()
        eligible = np.flatnonzero((semantic >= min_emb) & (lexical >= min_lex))
        if not len(eligible):
            anchors.append(index)
            continue
        best = max(eligible, key=lambda pos: (len(groups[anchors[pos]]),
                                              float(semantic[pos] + lexical[pos]), -cluster_ids[anchors[pos]]))
        parents[index] = anchors[int(best)]

    for index, group in enumerate(groups):
        result[group] = cluster_ids[int(parents[index])]
    return result
