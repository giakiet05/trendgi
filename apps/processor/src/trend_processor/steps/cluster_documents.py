"""CLUSTER_DOCUMENTS: cluster the kept documents of a run and describe every cluster."""

from __future__ import annotations

import logging
import time

from bson.binary import Binary

from trend_processor.config import Settings
from trend_processor.processing.clustering import Cluster, Reducer, cluster_documents
from trend_processor.processing.embedding import identity_of, to_binary
from trend_processor.steps.base import StepContext, StepResult
from trend_processor.steps.embed_documents import load_matrix, require_embedding
from trend_processor.storage.mongo import connect
from trend_processor.storage.processing import (
    EligibleDocument,
    selected_documents,
    write_run_clusters,
)
from trend_processor.worker.schemas import JobInput

logger = logging.getLogger("trend_processor.steps.cluster_documents")


def cluster_row(cluster: Cluster, documents: list[EligibleDocument]) -> dict:
    """Describe one cluster for `run_clusters`.

    Args:
        cluster: Cluster with member indices into `documents`.
        documents: Clustered documents in clustering order.

    Returns:
        Cluster document without `_id`/`run_id`.
    """

    sources: dict[str, int] = {}
    for index in cluster.members:
        sources[documents[index].source] = sources.get(documents[index].source, 0) + 1
    return {
        "label": cluster.label,
        "size": len(cluster.members),
        "centroid": Binary(to_binary(cluster.centroid)),
        "keywords": [{"term": term, "weight": weight} for term, weight in cluster.keywords],
        "representative_document_ids": [documents[i].id for i in cluster.representative],
        "sample_document_ids": [documents[i].id for i in cluster.sample],
        "sources": dict(sorted(sources.items())),
    }


class ClusterDocumentsStep:
    """Run reduce → cluster → merge → describe on stored vectors and persist the clusters of this run.

    Clusters are run-scoped; MATCH_TOPICS turns them into long-lived topics.
    """

    def __init__(self, settings: Settings, reducer: Reducer | None = None) -> None:
        """Wire dependencies.

        Args:
            settings: Processor settings.
            reducer: Replaces the UMAP reduction; experiments inject a cached one.
        """

        self._settings = settings
        self._reducer = reducer

    def __call__(self, job_input: JobInput, context: StepContext) -> StepResult:
        """Cluster documents that no filter excluded.

        Args:
            job_input: Evaluation time and parameters (UMAP, HDBSCAN, seed).
            context: Job context.

        Returns:
            Counters `documents_clustered`, `clusters`, `outliers`; output `skipped_reason` when the
            window is too small to cluster.

        Raises:
            StepError: `EMBEDDINGS_MISSING` when a kept document has no vector.
        """

        identity = identity_of(require_embedding(self._settings))
        params, run_id = job_input.parameters, context.run_id
        target = self._settings.mongo
        with connect(target) as client:
            db = client[target.database]
            documents = selected_documents(db, run_id, kept_only=True)
            embeddings = load_matrix(db, documents, identity.key)
            context.checkpoint()
            started = time.perf_counter()
            result = cluster_documents([document.text for document in documents], embeddings, params, self._reducer)
            context.checkpoint()
            labels = {document.id: label for document, label in zip(documents, result.labels, strict=True)}
            write_run_clusters(db, run_id, [cluster_row(cluster, documents) for cluster in result.clusters], labels)
        counts = {"documents_clustered": len(documents), "clusters": len(result.clusters),
                  "outliers": sum(1 for label in result.labels if label < 0)}
        logger.info("documents clustered", extra={"run_id": run_id, "step": "CLUSTER_DOCUMENTS", "counts": counts,
                                                  "seconds": round(time.perf_counter() - started, 1)})
        return StepResult(counts, {"skipped_reason": result.skipped_reason} if result.skipped_reason else {})
