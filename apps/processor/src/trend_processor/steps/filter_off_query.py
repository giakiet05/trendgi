"""FILTER_OFF_QUERY: drop keyword-search documents that are semantically far from their query."""

from __future__ import annotations

import logging

import numpy as np
from pymongo import UpdateOne
from pymongo.database import Database

from trend_processor.config import Settings
from trend_processor.processing.embedding import identity_of
from trend_processor.processing.relevance import (
    gated_queries,
    off_query,
    query_relevance,
)
from trend_processor.steps.base import StepContext, StepError, StepResult
from trend_processor.steps.batching import chunked
from trend_processor.steps.embed_documents import load_matrix, require_embedding
from trend_processor.storage.mongo import ITEMS, connect
from trend_processor.storage.processing import (
    OFF_QUERY,
    QUERY_EMBEDDINGS,
    RUN_DOCUMENTS,
    EligibleDocument,
    item_discovery,
    load_query_embeddings,
    mark_query_relevance,
    selected_documents,
    vector_key,
)
from trend_processor.worker.schemas import JobInput

logger = logging.getLogger("trend_processor.steps.filter_off_query")


class FilterOffQueryStep:
    """Apply the query relevance gate on stored vectors.

    The gate needs document and query vectors, so it runs after EMBED_DOCUMENTS; rule filters
    (junk flags, window) already ran in SELECT_DOCUMENTS. Excluded documents stay stored with
    `excluded_reason: off_query`, and their vectors stay cached, so changing the threshold never
    re-encodes anything.
    """

    def __init__(self, settings: Settings) -> None:
        """Wire dependencies.

        Args:
            settings: Processor settings.
        """

        self._settings = settings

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
        with connect(target) as client:
            db = client[target.database]
            documents = selected_documents(db, run_id, with_text=False)
            if threshold is None:
                mark_query_relevance(db[RUN_DOCUMENTS], run_id, {}, [])
                counts = {"documents_scored": 0, "documents_off_query": 0, "documents_kept": len(documents)}
                return StepResult(counts, {"skipped_reason": "GATE_DISABLED"})
            identity = identity_of(require_embedding(self._settings, job_input.parameters))
            embeddings = load_matrix(db, documents, vector_key(identity.key, job_input.parameters.compose_recipe))
            context.checkpoint()
            scores = self._scores(db, documents, embeddings, identity.key)
            mask = off_query(scores, threshold)
            off = [document for document, excluded in zip(documents, mask, strict=True) if excluded]
            scored = {document.id: float(score) for document, score in zip(documents, scores, strict=True) if not np.isnan(score)}
            mark_query_relevance(db[RUN_DOCUMENTS], run_id, scored, [document.id for document in off])
            self._mark_items(db, off, run_id, job_input)
        counts = {"documents_scored": len(scored), "documents_off_query": len(off), "documents_kept": len(documents) - len(off)}
        logger.info("off-query documents filtered", extra={"run_id": run_id, "step": "FILTER_OFF_QUERY", "counts": counts})
        return StepResult(counts, {})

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

    @staticmethod
    def _mark_items(db: Database, off: list[EligibleDocument], run_id: str, job_input: JobInput) -> None:
        """Clear the topic membership of excluded items so an earlier run's topic does not linger."""

        operations = [UpdateOne({"_id": document.content_item_id}, {"$set": {"topic_membership": {
            "topic_id": None, "run_id": run_id, "evaluated_at": job_input.evaluated_at, "excluded_reason": OFF_QUERY}}})
            for document in off]
        for chunk in chunked(operations, 1000):
            db[ITEMS].bulk_write(chunk, ordered=False)
