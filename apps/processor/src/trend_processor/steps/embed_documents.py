"""EMBED_DOCUMENTS: encode eligible documents that have no vector of the configured encoder yet."""

from __future__ import annotations

import logging
import time
from collections.abc import Callable
from dataclasses import asdict
from datetime import datetime, timedelta, timezone

from trend_processor.config import EmbeddingSettings, Settings
from trend_processor.preprocessing.compose import PREPROCESSING_VERSION
from trend_processor.processing.embedding import Embedder, build_embedder, identity_of
from trend_processor.steps.base import StepContext, StepError, StepResult
from trend_processor.steps.batching import chunked
from trend_processor.storage.mongo import connect
from trend_processor.storage.processing import EMBEDDINGS, embedded_document_ids, eligible_documents, write_embeddings
from trend_processor.worker.schemas import JobInput

logger = logging.getLogger("trend_processor.steps.embed_documents")


def require_embedding(settings: Settings) -> EmbeddingSettings:
    """Return the embedding settings or fail the job with a stable code.

    Args:
        settings: Processor settings.

    Returns:
        Embedding settings.

    Raises:
        StepError: `EMBEDDING_NOT_CONFIGURED` when `EMBEDDING_PROVIDER` is unset.
    """

    if settings.embedding is None:
        raise StepError("EMBEDDING_NOT_CONFIGURED", "Set EMBEDDING_PROVIDER and related EMBEDDING_* variables on the worker.")
    return settings.embedding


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
        self._embedder: Embedder | None = None

    def __call__(self, job_input: JobInput, context: StepContext) -> StepResult:
        """Encode eligible documents of the cluster window ending at T.

        Args:
            job_input: Evaluation time and parameters.
            context: Job context.

        Returns:
            Counters `documents_eligible`, `embeddings_reused`, `embeddings_created` and the encoder identity.

        Raises:
            StepError: The encoder is not configured.
        """

        embedding = require_embedding(self._settings)
        identity = identity_of(embedding)
        params, evaluated_at = job_input.parameters, job_input.evaluated_at
        target = self._settings.mongo
        with connect(target) as client:
            db = client[target.database]
            documents = eligible_documents(db, version=PREPROCESSING_VERSION, end=evaluated_at,
                                           start=evaluated_at - timedelta(hours=params.cluster_window_hours))
            done = embedded_document_ids(db[EMBEDDINGS], {document.id: document.text for document in documents}, identity.key)
            missing = [document for document in documents if document.id not in done]
            counts = {"documents_eligible": len(documents), "embeddings_reused": len(done), "embeddings_created": 0}
            context.report_progress(counts)
            started = time.perf_counter()
            for chunk in chunked(missing, embedding.chunk_size):
                context.checkpoint()
                if self._embedder is None:
                    self._embedder = self._factory(embedding)
                vectors = self._embedder.encode([document.text for document in chunk])
                counts["embeddings_created"] += write_embeddings(
                    db[EMBEDDINGS], zip([document.id for document in chunk], [document.text for document in chunk], vectors),
                    identity=asdict(identity),
                    identity_key=identity.key, run_id=context.run_id, created_at=datetime.now(timezone.utc))
                context.report_progress(counts)
        if missing:
            logger.info("documents embedded", extra={"run_id": context.run_id, "step": "EMBED_DOCUMENTS",
                                                     "counts": counts, "seconds": round(time.perf_counter() - started, 1)})
        return StepResult(counts, {"identity_key": identity.key, "identity": asdict(identity), "provider": embedding.provider})
