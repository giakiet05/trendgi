"""Distributed exact nearest neighbours by block pairs."""

from __future__ import annotations

from collections.abc import Iterable

import numpy as np
from pyspark import RDD

from trend_processor.processing.spark_clustering.features import (
    CenteredVectors,
    VectorBlock,
)

Neighbors = list[tuple[int, float]]


def _row_top_k(similarity: np.ndarray, indices: np.ndarray, k: int, minimum: float) -> Neighbors:
    """Return up to `k` neighbours at or above `minimum`, by `(-similarity, index)`."""

    eligible = np.flatnonzero(similarity >= minimum)
    values, columns = similarity[eligible], indices[eligible]
    order = np.lexsort((columns, -values))[:k]
    return [(int(columns[position]), float(values[position])) for position in order]


def _score_pair(left: VectorBlock, right: VectorBlock, k: int, minimum: float) -> Iterable[tuple[int, Neighbors]]:
    """Score two blocks once and emit the local neighbours of both sides."""

    similarity = left.vectors @ right.vectors.T
    same = left.block_id == right.block_id
    if same:
        np.fill_diagonal(similarity, -np.inf)
    sides = [(similarity, left, right)] if same else [(similarity, left, right), (similarity.T, right, left)]
    for matrix, rows, columns in sides:
        for position, index in enumerate(rows.indices):
            found = _row_top_k(matrix[position], columns.indices, k, minimum)
            if found:
                yield int(index), found


def _merge(left: Neighbors, right: Neighbors, k: int) -> Neighbors:
    """Merge two neighbour lists, keeping the best `k`."""

    return sorted(left + right, key=lambda entry: (-entry[1], entry[0]))[:k]


def nearest_neighbors(vectors: CenteredVectors, *, k: int, min_similarity: float = -1.0) -> RDD:
    """Return the exact nearest neighbours of every document by cosine similarity.

    Each pair of blocks is scored once on some executor, so no machine ever holds the full matrix.

    Args:
        vectors: Centered vectors from `center_blocks`.
        k: Neighbours per document.
        min_similarity: Smallest similarity kept.

    Returns:
        RDD of `(document index, [(neighbour index, similarity), ...])`; documents without any neighbour are absent.

    Raises:
        ValueError: `k` is not positive.
    """

    if k < 1:
        raise ValueError("k must be at least 1")
    pairs = vectors.blocks.cartesian(vectors.blocks).filter(lambda pair: pair[0].block_id <= pair[1].block_id)
    return pairs.flatMap(lambda pair: _score_pair(pair[0], pair[1], k, min_similarity)).reduceByKey(
        lambda left, right: _merge(left, right, k), numPartitions=max(2, vectors.blocks.context.defaultParallelism * 2))
