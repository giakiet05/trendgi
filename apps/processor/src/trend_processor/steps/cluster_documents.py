"""CLUSTER_DOCUMENTS: cluster the kept documents of a run and describe every cluster."""

from __future__ import annotations

import logging
import time
from datetime import timezone
from functools import partial

from bson.binary import Binary

from trend_processor.config import Settings
from trend_processor.processing.cluster_map import persist_cluster_map
from trend_processor.processing.clustering import Cluster, Reducer, cluster_documents
from trend_processor.processing.embedding import identity_of, to_binary
from trend_processor.steps.base import StepContext, StepResult
from trend_processor.steps.embed_documents import (
    load_matrix,
    reload_matrix,
    require_embedding,
)
from trend_processor.storage.cluster_cache import (
    copy_clusters,
    fingerprint,
    remember,
)
from trend_processor.storage.mongo import connect
from trend_processor.storage.processing import (
    EligibleDocument,
    selected_documents,
    vector_key,
    write_run_clusters,
)
from trend_processor.worker.schemas import JobInput

logger = logging.getLogger("trend_processor.steps.cluster_documents")


# Display names of the clustering phases reported by `cluster_documents`.
PHASE_NAMES = {"center": "mean centering", "umap": "UMAP reduction", "hdbscan": "HDBSCAN clustering", "merge": "cluster merge",
               "describe": "cluster description", "validity": "cluster validity scores"}
# Warning thresholds: share of documents left as outliers, and share held by the largest cluster.
OUTLIER_WARN_SHARE = 0.3
LARGEST_WARN_SHARE = 0.25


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
        "representative_document_ids": [documents[i].id for i in cluster.representative],
        "sample_document_ids": [documents[i].id for i in cluster.sample],
        "sources": dict(sorted(sources.items())),
    }


class ClusterDocumentsStep:
    """Run center, reduce, cluster and describe on stored vectors and persist the clusters of this run.

    Clusters are run-scoped; MATCH_TOPICS turns them into long-lived topics.
    """

    def __init__(
        self,
        settings: Settings,
        reducer: Reducer | None = None,
    ) -> None:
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
            Counters `documents_clustered`, `clusters`, `outliers` and validity scores; output `skipped_reason` when the
            window is too small to cluster.

        Raises:
            StepError: `EMBEDDINGS_MISSING` when a kept document has no vector.
        """

        identity = identity_of(require_embedding(self._settings, job_input.parameters))
        params, run_id = job_input.parameters, context.run_id
        target = self._settings.mongo
        with connect(target) as client:
            db = client[target.database]
            documents = selected_documents(db, run_id, kept_only=True, with_text=False)
            slot = vector_key(identity.key, params.compose_recipe)
            key = fingerprint([document.id for document in documents], slot, params, job_input.evaluated_at.isoformat())
            if self._settings.cluster_cache and (reused := copy_clusters(db, key, run_id)) is not None:
                logger.info("clusters reused", extra={"run_id": run_id, "step": "CLUSTER_DOCUMENTS", "counts": reused})
                return StepResult(reused, {"clusters_reused": True})
            embeddings = load_matrix(db, documents, slot)
            context.checkpoint()
            started = time.perf_counter()
            log = {"run_id": run_id, "step": "CLUSTER_DOCUMENTS"}
            logger.info("clustering started", extra={**log, "documents": len(documents),
                                                     "umap_neighbors": params.umap_neighbors,
                                                     "umap_components": params.umap_components, "min_cluster_size": params.min_cluster_size,
                                                     "min_samples": params.min_samples, "seed": params.seed})
            done: list[str] = []

            def on_phase(phase: str, seconds: float) -> None:
                done.append(phase)
                logger.info(f"{PHASE_NAMES[phase]} done", extra={**log, "phase": phase, "seconds": round(seconds, 1)})
                context.report_progress({"documents_clustered": len(documents), "phases_done": len(done)})

            evaluated_at = job_input.evaluated_at
            # MongoDB returns naive UTC datetimes.
            ages = [(evaluated_at - (document.published_at if document.published_at.tzinfo else
                                     document.published_at.replace(tzinfo=timezone.utc))).total_seconds() / 3600
                    for document in documents]
            result = cluster_documents(embeddings, params, self._reducer, on_phase, ages_hours=ages,
                                       restore=partial(reload_matrix, db, documents, slot))
            context.checkpoint()
            labels = {document.id: label for document, label in zip(documents, result.labels, strict=True)}
            # The encoder travels with each centroid, so lab replays never compare centroids of different models.
            encoder = {"identity_key": identity.key, "embedding_model": identity.label}
            write_run_clusters(db, run_id, [{**cluster_row(cluster, documents), **encoder} for cluster in result.clusters], labels)
            persist_cluster_map(db, run_id, documents, embeddings, result.labels,
                                [cluster_row(cluster, documents) for cluster in result.clusters],
                                seed=params.seed)
            counts = {"documents_clustered": len(documents), "clusters": len(result.clusters),
                      "outliers": sum(1 for label in result.labels if label < 0), **result.validity}
            if self._settings.cluster_cache and result.clusters:
                remember(db, key, run_id, counts)
        sizes = sorted((len(cluster.members) for cluster in result.clusters), reverse=True)
        outlier_share = counts["outliers"] / len(documents) if documents else 0.0
        largest_share = sizes[0] / len(documents) if sizes and documents else 0.0
        logger.info("documents clustered", extra={"run_id": run_id, "step": "CLUSTER_DOCUMENTS", "counts": counts,
                                                  "largest_cluster": sizes[0] if sizes else 0, "smallest_cluster": sizes[-1] if sizes else 0,
                                                  "outlier_share": round(outlier_share, 3), "seconds": round(time.perf_counter() - started, 1)})
        if outlier_share > OUTLIER_WARN_SHARE:
            logger.warning("many outliers", extra={"run_id": run_id, "step": "CLUSTER_DOCUMENTS", "outlier_share": round(outlier_share, 3),
                                                   "hint": "lower min_cluster_size or min_samples to keep more documents in clusters"})
        if largest_share > LARGEST_WARN_SHARE:
            logger.warning("one cluster holds a large share of the documents", extra={"run_id": run_id, "step": "CLUSTER_DOCUMENTS",
                                                                                      "largest_share": round(largest_share, 3)})
        return StepResult(counts, {"skipped_reason": result.skipped_reason} if result.skipped_reason else {})
