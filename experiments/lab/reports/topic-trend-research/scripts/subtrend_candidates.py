"""Offline same-story consolidation candidates; production defaults remain untouched."""

from __future__ import annotations

from collections.abc import Sequence
import unicodedata

import numpy as np
from scipy import sparse


def _unit(vector: np.ndarray) -> np.ndarray:
    """Normalize a centroid; return a zero vector when its norm is zero.

    Args:
        vector: Dense embedding sum.

    Returns:
        Float64 unit centroid with the same shape.
    """

    norm = float(np.linalg.norm(vector))
    return vector / norm if norm > 0.0 else np.zeros_like(vector)


def _sparse_unit(vector: sparse.csr_matrix) -> sparse.csr_matrix:
    """Normalize a sparse lexical sum while preserving an empty vocabulary.

    Args:
        vector: One-row sparse TF-IDF sum.

    Returns:
        Sparse unit row, or the original zero row.
    """

    norm = float(np.sqrt(vector.multiply(vector).sum()))
    return (vector / norm).tocsr() if norm > 0.0 else vector


def merge_same_story(
    labels: Sequence[int] | np.ndarray,
    features: object,
    *,
    min_emb: float,
    min_lex: float,
    mode: str = "anchor",
    texts: Sequence[str] | None = None,
    min_duplicate_share: float | None = None,
    anchor_priority: str = "largest",
) -> np.ndarray:
    """Merge fragments into larger same-story anchors without requiring graph edges.

    Args:
        labels: One cluster label per input document; negative labels remain outliers.
        features: RunFeatures-compatible centered embeddings and sparse TF-IDF rows.
        min_emb: Required centered centroid cosine.
        min_lex: Required lexical centroid cosine.
        mode: ``anchor`` freezes each original largest cluster's centroid to avoid
            transitive bridging; ``dynamic`` recomputes centroids after each merge.
        texts: Original analysis text per document, required by the duplicate gate.
        min_duplicate_share: Minimum share of repeated normalized nonempty texts
            in a satellite; None disables this experimental gate.
        anchor_priority: ``largest`` prefers the main eligible story; ``closest``
            reproduces the rejected similarity-first ablation.

    Returns:
        Document labels with fragments mapped to the largest eligible original
        anchor, using similarity and then label order only to break size ties.

    Raises:
        ValueError: If the mode is unsupported or a cosine threshold is invalid.
    """

    if mode not in {"anchor", "dynamic"}:
        raise ValueError(f"unsupported same-story consolidation mode: {mode}")
    if anchor_priority not in {"largest", "closest"}:
        raise ValueError(f"unsupported anchor priority: {anchor_priority}")
    if not 0.0 <= min_emb <= 1.0 or not 0.0 <= min_lex <= 1.0:
        raise ValueError("same-story cosine thresholds must be between zero and one")
    result = np.asarray(labels, dtype=int).copy()
    if min_duplicate_share is not None:
        if not 0.0 <= min_duplicate_share <= 1.0:
            raise ValueError("duplicate share must be between zero and one")
        if texts is None or len(texts) != len(result):
            raise ValueError("duplicate gating requires one analysis text per document")
    cluster_ids = sorted(int(label) for label in np.unique(result) if label >= 0)
    if len(cluster_ids) < 2:
        return result
    groups = [np.flatnonzero(result == label) for label in cluster_ids]
    order = sorted(range(len(groups)), key=lambda index: (-len(groups[index]), cluster_ids[index]))
    emb = features.emb_centered
    tfidf = features.tfidf
    emb_sums = np.stack([emb[group].sum(axis=0, dtype=np.float64) for group in groups])
    centers = np.stack([_unit(vector) for vector in emb_sums])
    lexical_sums = [sparse.csr_matrix(tfidf[group].sum(axis=0)) for group in groups]
    lexical_centers = [_sparse_unit(vector) for vector in lexical_sums]
    anchors: list[int] = []
    parents = np.arange(len(groups))

    for index in order:
        if min_duplicate_share is not None:
            normalized = [" ".join(unicodedata.normalize("NFC", texts[int(pos)]).casefold().split())
                          for pos in groups[index]]
            nonempty = [text for text in normalized if text]
            duplicate_share = (len(nonempty) - len(set(nonempty))) / len(groups[index])
            if duplicate_share < min_duplicate_share:
                anchors.append(index)
                continue
        if not anchors:
            anchors.append(index)
            continue
        semantic = centers[anchors] @ centers[index]
        lexical = (sparse.vstack([lexical_centers[anchor] for anchor in anchors], format="csr")
                   @ lexical_centers[index].T).toarray().ravel()
        eligible = np.flatnonzero((semantic >= min_emb) & (lexical >= min_lex))
        if not len(eligible):
            anchors.append(index)
            continue
        if anchor_priority == "largest":
            best = max(eligible, key=lambda pos: (len(groups[anchors[pos]]),
                                                float(semantic[pos] + lexical[pos]), -cluster_ids[anchors[pos]]))
        else:
            best = max(eligible, key=lambda pos: (float(semantic[pos] + lexical[pos]),
                                                len(groups[anchors[pos]]), -cluster_ids[anchors[pos]]))
        target = anchors[int(best)]
        parents[index] = target
        if mode == "dynamic":
            emb_sums[target] += emb_sums[index]
            centers[target] = _unit(emb_sums[target])
            lexical_sums[target] = (lexical_sums[target] + lexical_sums[index]).tocsr()
            lexical_centers[target] = _sparse_unit(lexical_sums[target])

    for index, group in enumerate(groups):
        result[group] = cluster_ids[int(parents[index])]
    return result
