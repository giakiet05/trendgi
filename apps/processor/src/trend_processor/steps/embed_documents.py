"""EMBED_DOCUMENTS: encode selected documents that have no vector of the configured encoder yet."""

from __future__ import annotations

import logging
import time
from collections.abc import Callable
from dataclasses import asdict
from datetime import datetime, timezone

import numpy as np
from pymongo.database import Database

from trend_processor.config import EmbeddingSettings, Settings, embedding_for
from trend_processor.processing.embedding import Embedder, build_embedder, identity_of
from trend_processor.processing.relevance import gated_queries
from trend_processor.steps.base import StepContext, StepError, StepResult
from trend_processor.steps.batching import chunked
from trend_processor.storage.mongo import connect
from trend_processor.storage.processing import (
    EMBEDDINGS,
    QUERY_EMBEDDINGS,
    EligibleDocument,
    embedded_document_ids,
    item_discovery,
    load_embeddings,
    selected_documents,
    stored_queries,
    vector_key,
    write_embeddings,
    write_query_embeddings,
)
from trend_processor.worker.schemas import JobInput, ProcessingParameters

logger = logging.getLogger("trend_processor.steps.embed_documents")


def require_embedding(settings: Settings, parameters: ProcessingParameters | None = None) -> EmbeddingSettings:
    """Return the encoder of a run or fail the job with a stable code.

    Args:
        settings: Processor settings.
        parameters: Run parameters; their `embedding_profile` selects the encoder, None keeps the worker default.

    Returns:
        Embedding settings of the run's profile.

    Raises:
        StepError: `EMBEDDING_NOT_CONFIGURED` when `EMBEDDING_PROVIDER` is unset, `EMBEDDING_PROFILE_UNKNOWN`
            when the selected profile is not in the shipped catalogue.
    """

    if settings.embedding is None:
        raise StepError("EMBEDDING_NOT_CONFIGURED", "Set EMBEDDING_PROVIDER and related EMBEDDING_* variables on the worker.")
    profile = parameters.embedding_profile if parameters is not None else None
    try:
        return embedding_for(settings.embedding, profile)
    except KeyError as exc:
        raise StepError("EMBEDDING_PROFILE_UNKNOWN", str(exc)) from exc


def load_matrix(db: Database, documents: list[EligibleDocument], identity_key: str) -> np.ndarray:
    """Stack the stored vectors of documents in their given order.

    Args:
        db: Processor database.
        documents: Documents whose vectors are needed.
        identity_key: Encoder identity key.

    Returns:
        Float32 matrix `(n, d)`; `(0, 1)` without documents.

    Raises:
        StepError: `EMBEDDINGS_MISSING` when EMBED_DOCUMENTS did not cover every document.
    """

    vectors = load_embeddings(db[EMBEDDINGS], [document.id for document in documents], identity_key)
    if len(vectors) != len(documents):
        raise StepError("EMBEDDINGS_MISSING", f"{len(documents) - len(vectors)} selected documents have no vector; retry EMBED_DOCUMENTS.")
    return np.stack([vectors[document.id] for document in documents]) if documents else np.zeros((0, 1), np.float32)


class EmbedDocumentsStep:
    """Encode missing vectors chunk by chunk, so a retry only encodes what is still missing."""

    def __init__(self, settings: Settings, embedder_factory: Callable[[EmbeddingSettings], Embedder] = build_embedder) -> None:
        """Wire dependencies.

        Args:
            settings: Processor settings.
            embedder_factory: Builds the encoder; tests inject a fake.
        """

        self._settings = settings
        self._factory = embedder_factory
        # One encoder per profile: the worker serves runs of different profiles for its whole lifetime.
        self._embedders: dict[EmbeddingSettings, Embedder] = {}

    def __call__(self, job_input: JobInput, context: StepContext) -> StepResult:
        """Encode the documents SELECT_DOCUMENTS froze for this run.

        Args:
            job_input: Evaluation time and parameters.
            context: Job context.

        Returns:
            Counters `documents_eligible`, `embeddings_reused`, `embeddings_created` (plus `queries` and
            `query_embeddings_created` when the query relevance gate is on) and the encoder identity.

        Raises:
            StepError: The encoder is not configured.
        """

        params = job_input.parameters
        embedding = require_embedding(self._settings, params)
        identity = identity_of(embedding)
        target = self._settings.mongo
        with connect(target) as client:
            db = client[target.database]
            documents = selected_documents(db, context.run_id)
            # Vectors of a non-default compose recipe live in their own slot (ADR-0035).
            slot = vector_key(identity.key, params.compose_recipe)
            done = embedded_document_ids(db[EMBEDDINGS], {document.id: document.text for document in documents}, slot)
            missing = [document for document in documents if document.id not in done]
            counts = {"documents_eligible": len(documents), "embeddings_reused": len(done), "embeddings_created": 0}
            context.report_progress(counts)
            started = time.perf_counter()
            for chunk in chunked(missing, embedding.chunk_size):
                context.checkpoint()
                vectors = self._embedder_for(embedding).encode([document.text for document in chunk])
                counts["embeddings_created"] += write_embeddings(
                    # strict: an encoder returning fewer vectors than texts must fail, not drop documents.
                    db[EMBEDDINGS],
                    zip([document.id for document in chunk], [document.text for document in chunk], vectors, strict=True),
                    identity=asdict(identity),
                    identity_key=slot, run_id=context.run_id, created_at=datetime.now(timezone.utc))
                context.report_progress(counts)
            if params.query_relevance_min is not None:
                counts.update(self._embed_queries(db, documents, embedding, context))
        if missing:
            logger.info("documents embedded", extra={"run_id": context.run_id, "step": "EMBED_DOCUMENTS",
                                                     "counts": counts, "seconds": round(time.perf_counter() - started, 1)})
        return StepResult(counts, {"identity_key": identity.key, "identity": asdict(identity), "provider": embedding.provider,
                                   "profile": embedding.profile})

    def _embedder_for(self, embedding: EmbeddingSettings) -> Embedder:
        """Return the cached encoder of these settings, building it on first use.

        Args:
            embedding: Settings of the run's profile.

        Returns:
            The encoder.
        """

        if embedding not in self._embedders:
            self._embedders[embedding] = self._factory(embedding)
        return self._embedders[embedding]

    def _embed_queries(self, db: Database, documents: list[EligibleDocument], embedding: EmbeddingSettings,
                       context: StepContext) -> dict[str, int]:
        """Encode the keyword queries of gated documents that have no vector yet.

        Queries go through the same encoder and prompt as documents, so FILTER_OFF_QUERY can compare
        both without contacting the encoder.

        Args:
            db: Processor database.
            documents: Selected documents of the run.
            embedding: Embedding settings.
            context: Job context.

        Returns:
            Counters `queries` and `query_embeddings_created`.
        """

        identity = identity_of(embedding)
        discovery = item_discovery(db, [document.content_item_id for document in documents])
        queries = sorted({query for found in discovery.values() for query in gated_queries(found.seed, found.queries)})
        stored = stored_queries(db[QUERY_EMBEDDINGS], queries, identity.key)
        missing = [query for query in queries if query not in stored]
        created = 0
        for chunk in chunked(missing, embedding.chunk_size):
            context.checkpoint()
            created += write_query_embeddings(db[QUERY_EMBEDDINGS], zip(chunk, self._embedder_for(embedding).encode(chunk), strict=True),
                                              identity=asdict(identity), identity_key=identity.key,
                                              run_id=context.run_id, created_at=datetime.now(timezone.utc))
        if created:
            # `created` is a LogRecord attribute, so the counters travel under `counts` like the other step logs.
            logger.info("queries embedded", extra={"run_id": context.run_id, "step": "EMBED_DOCUMENTS",
                                                   "counts": {"queries": len(queries), "query_embeddings_created": created}})
        return {"queries": len(queries), "query_embeddings_created": created}
