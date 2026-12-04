"""Backfill stored run maps without LLM calls or changes to analytics collections."""

from pymongo.database import Database

from trend_processor.config import Settings
from trend_processor.processing.cluster_map import build_cluster_map
from trend_processor.processing.embedding import identity_of
from trend_processor.steps.embed_documents import load_matrix, require_embedding
from trend_processor.storage.processing import (
    selected_documents,
    vector_key,
    write_run_cluster_map,
)
from trend_processor.worker.schemas import ProcessingParameters


def backfill_cluster_map(db: Database, settings: Settings, run_id: str, *, replay_stages: bool = False, projection: str = "pca_2d") -> dict:
    """Build and upsert a stored run's map; replay lineage only when final partitions agree.

    Args:
        db: Database holding the run, documents, clusters and embeddings.
        settings: Processor configuration; no encoder or LLM is called.
        run_id: Existing processing run ID.
        replay_stages: Recompute clustering and refuse lineage if stored membership differs.
        projection: Display projection name.

    Returns:
        Persisted map document.

    Raises:
        ValueError: Run is missing, incomplete, or replay does not match stored final membership.
        Exception: Storage, parameter validation or vector loading fails.
    """
    run = db["pipeline_runs"].find_one({"_id": run_id})
    if run is None:
        raise ValueError("run not found")
    if not any(step.get("name") == "CLUSTER_DOCUMENTS" and step.get("status") == "COMPLETED" for step in run.get("steps", [])):
        raise ValueError("CLUSTER_DOCUMENTS has not completed for this run")
    params = ProcessingParameters.model_validate(run["parameters"])
    documents = selected_documents(db, run_id, kept_only=True)
    assignments = {r["document_id"]: r.get("cluster_label") for r in db["run_documents"].find({"run_id": run_id})}
    labels = [assignments.get(d.id) for d in documents]
    if any(label is None for label in labels):
        raise ValueError("run does not have complete stored cluster labels")
    clusters = list(db["run_clusters"].find({"run_id": run_id}).sort("label", 1))
    identities = {cluster["identity_key"] for cluster in clusters if cluster.get("identity_key")}
    if len(identities) > 1:
        raise ValueError("stored run clusters have inconsistent embedding identities")
    # Historical runs may predate embedding_profile snapshots; prefer the encoder recorded on their centroids.
    identity_key = next(iter(identities)) if identities else identity_of(require_embedding(settings, params)).key
    embeddings = load_matrix(db, documents, vector_key(identity_key, params.compose_recipe))
    stages = {}
    if replay_stages and params.clustering_method == "valley_carve":
        from trend_processor.processing.clustering import cluster_documents
        result = cluster_documents([d.text for d in documents], embeddings, params,
                                   tokens=[d.keyword_tokens for d in documents])
        # Labels can be renumbered; require an exact bijection of memberships and identical outliers.
        forward, reverse = {}, {}
        for stored, replay in zip(labels, result.labels, strict=True):
            if (stored < 0) != (replay < 0):
                raise ValueError("replayed outliers differ from stored run; lineage refused")
            if forward.setdefault(stored, replay) != replay or reverse.setdefault(replay, stored) != stored:
                raise ValueError("replayed partition differs from stored run; lineage refused")
        stages = result.stages
    result = build_cluster_map(run_id, documents, embeddings, labels, clusters, method=params.clustering_method,
                               seed=params.seed, stages=stages, projection=projection)
    write_run_cluster_map(db, result)
    return result
