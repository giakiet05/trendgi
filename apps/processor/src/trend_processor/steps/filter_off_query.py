"""FILTER_OFF_QUERY: drop keyword-search documents that are semantically far from their query."""

from __future__ import annotations

import logging
from collections.abc import Iterable, Iterator, Mapping
from functools import partial

import numpy as np
from pymongo.database import Database

from trend_processor.config import MongoTarget, Settings
from trend_processor.processing.centering import CHUNK_ROWS, center
from trend_processor.processing.embedding import identity_of
from trend_processor.processing.relevance import (
    gated_queries,
    off_query,
    query_relevance,
)
from trend_processor.spark import SparkProvider
from trend_processor.steps.base import StepContext, StepError, StepResult
from trend_processor.steps.batching import chunked, slice_count
from trend_processor.steps.embed_documents import load_matrix, require_embedding
from trend_processor.storage.mongo import connect
from trend_processor.storage.processing import (
    EMBEDDINGS,
    QUERY_EMBEDDINGS,
    RUN_DOCUMENTS,
    EligibleDocument,
    item_discovery,
    load_embedding_matrix,
    load_query_embeddings,
    mark_query_relevance,
    selected_documents,
    vector_key,
)
from trend_processor.worker.schemas import JobInput

logger = logging.getLogger("trend_processor.steps.filter_off_query")


def sum_embeddings_partition(
    document_ids: Iterable[str],
    *,
    target: MongoTarget,
    embedding_key: str,
) -> Iterator[tuple[int, int, np.ndarray | None]]:
    """Sum float64 document embeddings for one Spark partition without retaining the full matrix.

    Args:
        document_ids: Selected document IDs assigned to this partition.
        target: MongoDB connection target opened inside the worker.
        embedding_key: Versioned embedding key stored in `document_embeddings`.

    Returns:
        Single-element iterator yielding `(loaded_count, missing_count, float64_sum_or_none)`.
    """

    ids = list(document_ids)
    if not ids:
        yield (0, 0, None)
        return
    loaded = 0
    missing = 0
    total: np.ndarray | None = None
    with connect(target) as client:
        collection = client[target.database][EMBEDDINGS]
        for batch in chunked(ids, CHUNK_ROWS):
            matrix, batch_missing = load_embedding_matrix(collection, batch, embedding_key)
            if batch_missing:
                missing += batch_missing
                continue
            chunk_sum = matrix.astype(np.float64).sum(axis=0)
            total = chunk_sum if total is None else total + chunk_sum
            loaded += len(matrix)
    yield (loaded, missing, total)


def score_gated_partition(
    items: Iterable[tuple[str, tuple[str, ...]]],
    *,
    target: MongoTarget,
    embedding_key: str,
    mean: np.ndarray,
    queries_centered: np.ndarray,
    column: Mapping[str, int],
) -> Iterator[tuple[str, float]]:
    """Score gated keyword documents in one Spark partition using the window centering mean.

    Args:
        items: Pairs of `(document_id, gated_query_tuple)` assigned to this partition.
        target: MongoDB connection target opened inside the worker.
        embedding_key: Versioned embedding key stored in `document_embeddings`.
        mean: Global float64 mean vector across all selected documents of the window.
        queries_centered: Centered unit query vectors `(q, d)` in float64.
        column: Map from query string to row index in `queries_centered`.

    Returns:
        Iterator of `(document_id, best_centered_cosine)` pairs.
    """

    rows = list(items)
    if not rows:
        return
    with connect(target) as client:
        collection = client[target.database][EMBEDDINGS]
        for batch in chunked(rows, CHUNK_ROWS):
            batch_ids = [doc_id for doc_id, _ in batch]
            matrix, _ = load_embedding_matrix(collection, batch_ids, embedding_key)
            centered_docs, _ = center(matrix.astype(np.float64), mean)
            similarity = centered_docs @ queries_centered.T
            for position, (doc_id, own_queries) in enumerate(batch):
                yield (doc_id, float(max(similarity[position, column[query]] for query in own_queries)))


class FilterOffQueryStep:
    """Apply the query relevance gate on stored vectors.

    The gate needs document and query vectors, so it runs after EMBED_DOCUMENTS; rule filters
    (junk flags, window) already ran in SELECT_DOCUMENTS. Excluded documents stay stored with
    `excluded_reason: off_query`, and their vectors stay cached, so changing the threshold never
    re-encodes anything.
    """

    def __init__(self, settings: Settings, spark: SparkProvider | None = None) -> None:
        """Wire dependencies.

        Args:
            settings: Processor settings.
            spark: Optional shared Spark session provider; when set, centering and scoring run on Spark
                and the session is stopped afterward to free JVM memory before CLUSTER_DOCUMENTS.
        """

        self._settings = settings
        self._spark = spark

    def __call__(self, job_input: JobInput, context: StepContext) -> StepResult:
        """Score selected documents against their keyword queries and exclude the off-query ones.

        Args:
            job_input: Evaluation time and parameters (`query_relevance_min`; None disables the gate).
            context: Job context.

        Returns:
            Counters `documents_scored`, `documents_off_query`, `documents_kept`; output
            `skipped_reason: GATE_DISABLED` when the threshold is unset.

        Raises:
            StepError: `EMBEDDINGS_MISSING` when a selected document or a needed query has no vector.
        """

        threshold, run_id = job_input.parameters.query_relevance_min, context.run_id
        target = self._settings.mongo
        try:
            with connect(target) as client:
                db = client[target.database]
                documents = selected_documents(db, run_id, with_text=False)
                if threshold is None:
                    mark_query_relevance(db[RUN_DOCUMENTS], run_id, {}, [])
                    counts = {"documents_scored": 0, "documents_off_query": 0, "documents_kept": len(documents)}
                    return StepResult(counts, {"skipped_reason": "GATE_DISABLED"})
                identity = identity_of(require_embedding(self._settings, job_input.parameters))
                emb_key = vector_key(identity.key, job_input.parameters.compose_recipe)
                if self._spark is not None:
                    scored = self._scores_spark(db, documents, emb_key, identity.key, context)
                    off_ids = [doc_id for doc_id, score in scored.items() if score < threshold]
                    mark_query_relevance(db[RUN_DOCUMENTS], run_id, scored, off_ids)
                else:
                    embeddings = load_matrix(db, documents, emb_key)
                    context.checkpoint()
                    scores = self._scores(db, documents, embeddings, identity.key)
                    mask = off_query(scores, threshold)
                    off_ids = [document.id for document, excluded in zip(documents, mask, strict=True) if excluded]
                    scored = {document.id: float(score) for document, score in zip(documents, scores, strict=True) if not np.isnan(score)}
                    mark_query_relevance(db[RUN_DOCUMENTS], run_id, scored, off_ids)
            counts = {"documents_scored": len(scored), "documents_off_query": len(off_ids), "documents_kept": len(documents) - len(off_ids)}
            logger.info("off-query documents filtered", extra={"run_id": run_id, "step": "FILTER_OFF_QUERY", "counts": counts})
            return StepResult(counts, {})
        finally:
            if self._spark is not None:
                # No later step uses Spark; stopping here frees ~0.6 GB JVM memory before CLUSTER_DOCUMENTS.
                try:
                    self._spark.stop()
                except Exception:
                    logger.warning("spark session did not stop cleanly", extra={"run_id": run_id, "step": "FILTER_OFF_QUERY"}, exc_info=True)

    def _scores_spark(
        self,
        db: Database,
        documents: list[EligibleDocument],
        embedding_key: str,
        identity_key: str,
        context: StepContext,
    ) -> dict[str, float]:
        """Compute centered query cosines on Spark without loading the full 1024-D matrix on the Driver.

        Raises:
            StepError: `EMBEDDINGS_MISSING` when a selected document or a needed query has no vector.
        """

        if not documents:
            return {}
        discovery = item_discovery(db, [document.content_item_id for document in documents])
        gated_items = [
            (document.id, own)
            for document in documents
            if (found := discovery.get(document.content_item_id)) and (own := gated_queries(found.seed, found.queries))
        ]
        needed = sorted({query for _, own in gated_items for query in own})
        query_vectors = load_query_embeddings(db[QUERY_EMBEDDINGS], needed, identity_key) if needed else {}
        if len(query_vectors) != len(needed):
            raise StepError("EMBEDDINGS_MISSING", f"{len(needed) - len(query_vectors)} search queries have no vector; retry EMBED_DOCUMENTS.")
        context.checkpoint()
        target = self._settings.mongo
        doc_ids = [document.id for document in documents]
        with self._spark.job(context.job_id) as spark:
            slices = slice_count(len(doc_ids), spark.sparkContext.defaultParallelism)
            partials = spark.sparkContext.parallelize(doc_ids, slices).mapPartitions(
                partial(sum_embeddings_partition, target=target, embedding_key=embedding_key)
            ).collect()
            total_missing = sum(missing for _, missing, _ in partials)
            if total_missing:
                raise StepError("EMBEDDINGS_MISSING", f"{total_missing} selected documents have no vector; retry EMBED_DOCUMENTS.")
            if not gated_items:
                return {}
            total_loaded = sum(loaded for loaded, _, _ in partials)
            grand_sum = sum((part_sum for _, _, part_sum in partials if part_sum is not None))
            mean = grand_sum / total_loaded
            queries_centered, _ = center(np.stack([query_vectors[query] for query in needed]).astype(np.float64), mean)
            column = {query: index for index, query in enumerate(needed)}
            gated_slices = slice_count(len(gated_items), spark.sparkContext.defaultParallelism)
            scored_pairs = spark.sparkContext.parallelize(gated_items, gated_slices).mapPartitions(
                partial(
                    score_gated_partition,
                    target=target,
                    embedding_key=embedding_key,
                    mean=mean,
                    queries_centered=queries_centered,
                    column=column,
                )
            ).collect()
        return dict(scored_pairs)

    @staticmethod
    def _scores(db: Database, documents: list[EligibleDocument], embeddings: np.ndarray, identity_key: str) -> np.ndarray:
        """Return the centered query cosine of every selected document (NaN without a gated query).

        The centering mean is taken over all selected documents, exactly as before the step split.

        Raises:
            StepError: `EMBEDDINGS_MISSING` when a query of a gated document has no vector.
        """

        if not documents:
            return np.zeros(0, dtype=np.float32)
        discovery = item_discovery(db, [document.content_item_id for document in documents])
        queries = [gated_queries(found.seed, found.queries) if (found := discovery.get(document.content_item_id)) else ()
                   for document in documents]
        needed = sorted({query for own in queries for query in own})
        vectors = load_query_embeddings(db[QUERY_EMBEDDINGS], needed, identity_key)
        if len(vectors) != len(needed):
            raise StepError("EMBEDDINGS_MISSING", f"{len(needed) - len(vectors)} search queries have no vector; retry EMBED_DOCUMENTS.")
        return query_relevance(embeddings, queries, vectors)
