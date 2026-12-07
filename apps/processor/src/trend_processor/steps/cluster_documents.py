"""CLUSTER_DOCUMENTS: cluster the kept documents of a run and describe every cluster."""

from __future__ import annotations

import logging
import time
from datetime import timezone

from bson.binary import Binary

from trend_processor.config import Settings
from trend_processor.processing.cluster_map import persist_cluster_map
from trend_processor.processing.clustering import Cluster, Reducer, cluster_documents
from trend_processor.processing.embedding import identity_of, to_binary
from trend_processor.processing.spark_clustering.features import (
    load_raw_blocks_from_mongo,
)
from trend_processor.processing.spark_clustering.pipeline import (
    should_use_spark_clustering,
    spark_cluster_documents,
)
from trend_processor.spark import SparkProvider
from trend_processor.steps.base import StepContext, StepResult
from trend_processor.steps.embed_documents import load_matrix, require_embedding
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
PHASE_NAMES = {"umap": "UMAP reduction", "hdbscan": "HDBSCAN clustering", "merge": "cluster merge",
               "graph": "hybrid SNN graph", "valley_carve": "density-valley clustering",
               "keywords": "c-TF-IDF keywords", "validity": "cluster validity scores"}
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
        "keywords": [{"term": term, "weight": weight} for term, weight in cluster.keywords],
        "representative_document_ids": [documents[i].id for i in cluster.representative],
        "sample_document_ids": [documents[i].id for i in cluster.sample],
        "sources": dict(sorted(sources.items())),
    }


class ClusterDocumentsStep:
    """Run reduce → cluster → merge → describe on stored vectors and persist the clusters of this run.

    Clusters are run-scoped; MATCH_TOPICS turns them into long-lived topics.
    """

    def __init__(
        self,
        settings: Settings,
        reducer: Reducer | None = None,
        spark: SparkProvider | None = None,
    ) -> None:
        """Wire dependencies.

        Args:
            settings: Processor settings.
            reducer: Replaces the UMAP reduction; experiments inject a cached one.
            spark: Shared Spark provider used when distributed `valley_carve` clustering is active.
        """

        self._settings = settings
        self._reducer = reducer
        self._spark = spark

    def __call__(self, job_input: JobInput, context: StepContext) -> StepResult:
        """Cluster documents that no filter excluded.

        Args:
            job_input: Evaluation time and parameters (UMAP, HDBSCAN, seed).
            context: Job context.

        Returns:
            Counters `documents_clustered`, `clusters`, `outliers`, `keyword_tokens_segmented` (documents
            without stored tokens, segmented in this step); output `skipped_reason` when the
            window is too small to cluster.

        Raises:
            StepError: `EMBEDDINGS_MISSING` when a kept document has no vector.
        """

        identity = identity_of(require_embedding(self._settings, job_input.parameters))
        params, run_id = job_input.parameters, context.run_id
        target = self._settings.mongo
        with connect(target) as client:
            db = client[target.database]
            documents = selected_documents(db, run_id, kept_only=True)
            stored_tokens = sum(document.keyword_tokens is not None for document in documents)
            embeddings = load_matrix(db, documents, vector_key(identity.key, job_input.parameters.compose_recipe))
            context.checkpoint()
            started = time.perf_counter()
            log = {"run_id": run_id, "step": "CLUSTER_DOCUMENTS"}
            logger.info("clustering started", extra={**log, "documents": len(documents), "clustering_method": params.clustering_method,
                                                     "umap_neighbors": params.umap_neighbors,
                                                     "umap_components": params.umap_components, "min_cluster_size": params.min_cluster_size,
                                                     "min_samples": params.min_samples, "seed": params.seed,
                                                     "keyword_tokens_stored": stored_tokens})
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
            use_spark = self._spark is not None and should_use_spark_clustering(
                engine=self._settings.clustering_engine,
                spark_master=self._settings.spark_master,
                n_docs=len(documents),
                min_docs=self._settings.spark_clustering_min_docs,
                clustering_method=params.clustering_method,
            )
            if use_spark and self._spark is not None:
                logger.info(
                    "dispatching clustering to spark",
                    extra={**log, "documents": len(documents), "engine": self._settings.clustering_engine,
                           "spark_master": self._settings.spark_master},
                )
                with self._spark.job(context.job_id) as session:
                    doc_texts = [document.text for document in documents]
                    doc_tokens = [document.keyword_tokens for document in documents]
                    raw_rdd, _n_docs, n_blocks = load_raw_blocks_from_mongo(
                        session,
                        target,
                        [document.id for document in documents],
                        doc_texts,
                        doc_tokens,
                        vector_key(identity.key, job_input.parameters.compose_recipe),
                    )
                    result = spark_cluster_documents(
                        session,
                        doc_texts,
                        embeddings,
                        params,
                        tokens=doc_tokens,
                        on_phase=on_phase,
                        raw_rdd=raw_rdd,
                        n_blocks=n_blocks,
                    )
            else:
                result = cluster_documents([document.text for document in documents], embeddings, params, self._reducer, on_phase,
                                           tokens=[document.keyword_tokens for document in documents], ages_hours=ages)
            context.checkpoint()
            labels = {document.id: label for document, label in zip(documents, result.labels, strict=True)}
            # The encoder travels with each centroid, so lab replays never compare centroids of different models.
            encoder = {"identity_key": identity.key, "embedding_model": identity.label}
            write_run_clusters(db, run_id, [{**cluster_row(cluster, documents), **encoder} for cluster in result.clusters], labels)
            persist_cluster_map(db, run_id, documents, embeddings, result.labels,
                                [cluster_row(cluster, documents) for cluster in result.clusters],
                                method=params.clustering_method, seed=params.seed, stages=result.stages)
        counts = {"documents_clustered": len(documents), "clusters": len(result.clusters),
                  "outliers": sum(1 for label in result.labels if label < 0),
                  "keyword_tokens_segmented": len(documents) - stored_tokens, **result.validity}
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
