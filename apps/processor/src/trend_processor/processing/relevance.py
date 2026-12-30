"""Query relevance gate: keep a keyword-search result only when it is about the query that found it.

Keyword search on Threads and TikTok returns many posts that merely contain the words (shop ads,
small talk, unrelated news). Raw cosine between e5 vectors sits in a narrow band (0.87 to 0.98 on
the 2026-11-05 window), so both sides are centered on the mean document vector of the window
first; the centered cosine separates on-query from off-query documents much better
(experiments/ground-truth: AUC 0.85 against 0.845 raw, and far more off-query documents caught at
the same loss of on-query ones).

Only documents found by keyword search alone are gated. A document that a seed channel also
published is kept whatever its score, because seed channels are trusted sources.
"""

from __future__ import annotations

from collections.abc import Mapping, Sequence

import numpy as np

from trend_processor.processing.centering import CHUNK_ROWS, center, mean_of_chunks


def gated_queries(seed: bool, queries: Sequence[str]) -> tuple[str, ...]:
    """Return the queries a document is judged against.

    Args:
        seed: Whether any observation of the item came from a seed channel.
        queries: Keyword queries that found the item.

    Returns:
        Sorted distinct queries, or an empty tuple when the document is not gated.
    """

    return () if seed else tuple(sorted(set(queries)))


def query_relevance(document_vectors: np.ndarray, document_queries: Sequence[Sequence[str]],
                    query_vectors: Mapping[str, np.ndarray]) -> np.ndarray:
    """Score every document against the queries that found it.

    Args:
        document_vectors: Float32 matrix `(n, d)` of every eligible document of the window; its
            mean is the centering point.
        document_queries: Queries per document in the same order; empty for documents that are not gated.
        query_vectors: Vector per query, encoded like documents.

    Returns:
        Float array of length n: the best centered cosine over the document's queries, NaN when
        the document has no query.

    Raises:
        ValueError: The inputs differ in length or a query has no vector.
    """

    if len(document_vectors) != len(document_queries):
        raise ValueError("document_vectors and document_queries must have the same length")
    scores = np.full(len(document_queries), np.nan)
    needed = sorted({query for queries in document_queries for query in queries})
    if not needed:
        return scores
    missing = [query for query in needed if query not in query_vectors]
    if missing:
        raise ValueError(f"{len(missing)} queries have no vector")
    # Only gated documents are scored; the others count towards the mean alone, so they are never held as float64.
    mean = mean_of_chunks(document_vectors[start:start + CHUNK_ROWS].astype(np.float64)
                          for start in range(0, len(document_vectors), CHUNK_ROWS))
    queries, _ = center(np.stack([query_vectors[query] for query in needed]).astype(np.float64), mean)
    column = {query: index for index, query in enumerate(needed)}
    gated = [row for row, own in enumerate(document_queries) if own]
    for start in range(0, len(gated), CHUNK_ROWS):
        rows = gated[start:start + CHUNK_ROWS]
        documents, _ = center(document_vectors[rows].astype(np.float64), mean)
        similarity = documents @ queries.T
        for position, row in enumerate(rows):
            scores[row] = max(similarity[position, column[query]] for query in document_queries[row])
    return scores


def off_query(scores: np.ndarray, threshold: float | None) -> np.ndarray:
    """Return which documents fail the gate.

    Args:
        scores: Output of `query_relevance`.
        threshold: Minimum score to keep a gated document; None disables the gate.

    Returns:
        Boolean array; documents without a score (NaN) always pass.
    """

    if threshold is None:
        return np.zeros(len(scores), dtype=bool)
    return np.nan_to_num(scores, nan=np.inf) < threshold
