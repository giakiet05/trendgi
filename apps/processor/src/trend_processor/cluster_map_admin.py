"""Backfill stored run maps without LLM calls or changes to analytics collections."""

import copy
import hashlib
from collections.abc import MutableMapping
from types import SimpleNamespace

import numpy as np
from pymongo.database import Database

from trend_processor.config import Settings
from trend_processor.processing.cluster_map import (
    build_cluster_map,
    project_coordinates,
)
from trend_processor.processing.clustering_strategies import strategy_for
from trend_processor.processing.embedding import identity_of
from trend_processor.steps.embed_documents import load_matrix, require_embedding
from trend_processor.storage.processing import (
    selected_documents,
    vector_key,
    write_run_cluster_map,
)
from trend_processor.worker.schemas import ProcessingParameters


def backfill_cluster_map(db: Database, settings: Settings, run_id: str, *, replay_stages: bool = False, projection: str = "umap_2d") -> dict:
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
    replay = strategy_for(params).replay_stages([d.text for d in documents], embeddings, params,
                                                tokens=[d.keyword_tokens for d in documents]) if replay_stages else None
    if replay is not None:
        # Labels can be renumbered; require an exact bijection of memberships and identical outliers.
        forward, reverse = {}, {}
        for stored, replayed in zip(labels, replay.labels.tolist(), strict=True):
            if (stored < 0) != (replayed < 0):
                raise ValueError("replayed outliers differ from stored run; lineage refused")
            if forward.setdefault(stored, replayed) != replayed or reverse.setdefault(replayed, stored) != stored:
                raise ValueError("replayed partition differs from stored run; lineage refused")
        stages = replay.stages
    result = build_cluster_map(run_id, documents, embeddings, labels, clusters, method=params.clustering_method,
                               seed=params.seed, stages=stages, projection=projection)
    write_run_cluster_map(db, result)
    return result


def upgrade_cluster_map_projections(db: Database, settings: Settings, run_id: str, *,
                                    cache: MutableMapping[str, dict[str, np.ndarray]] | None = None) -> dict:
    """Add display layouts to an existing map, preserving every document and all metadata.

    Args:
        db: Database with the original map and its stored embeddings.
        settings: Encoder identity configuration only; no encoder or LLM is invoked.
        run_id: Run whose frozen map is upgraded without replaying clustering.
        cache: Optional batch cache keyed by exact ordered vectors and projection seed.

    Returns:
        Updated map with UMAP preferred and the original layout retained exactly.

    Raises:
        ValueError: The original map/run or required embedding identity is missing or inconsistent.
        RuntimeError: Another writer changed the original map before the atomic update.
        Exception: Stored vectors are unavailable or MongoDB cannot read/write the artifact.
    """
    original = db["run_cluster_maps"].find_one({"_id": run_id})
    if original is None:
        raise ValueError("cluster map not found")
    names = {"pca_2d", "umap_2d"}
    if names.issubset(original.get("projections", [])) and all(
        names.issubset(point.get("positions", {})) for point in original["points"]
    ):
        return original
    run = db["pipeline_runs"].find_one({"_id": run_id})
    if run is None:
        raise ValueError("run not found")
    params = ProcessingParameters.model_validate(run["parameters"])
    identities = {cluster["identity_key"] for cluster in db["run_clusters"].find({"run_id": run_id}, {"identity_key": 1})
                  if cluster.get("identity_key")}
    if len(identities) > 1:
        raise ValueError("stored run clusters have inconsistent embedding identities")
    identity = next(iter(identities)) if identities else identity_of(require_embedding(settings, params)).key
    documents = [SimpleNamespace(id=point["document_id"]) for point in original["points"]]
    vectors = load_matrix(db, documents, vector_key(identity, params.compose_recipe))
    digest = hashlib.sha256(str((params.seed, vectors.shape, vectors.dtype.str)).encode())
    digest.update(vectors.tobytes())
    key = digest.hexdigest()
    layouts = cache.get(key) if cache is not None else None
    if layouts is None:
        layouts = project_coordinates(vectors, params.seed, run_id=run_id)
        if cache is not None and "umap_2d" in layouts:
            cache[key] = layouts
    layouts = dict(layouts)
    # Preserve a previously displayed layout exactly, including its rounding and orientation.
    layouts[original["projection"]] = np.asarray([[point["x"], point["y"]] for point in original["points"]]).reshape(-1, 2)
    updated = copy.deepcopy(original)
    updated["projection"] = "umap_2d" if "umap_2d" in layouts else "pca_2d"
    updated["projections"] = list(layouts)
    for index, point in enumerate(updated["points"]):
        point["positions"] = {name: {"x": round(float(xy[index, 0]), 4), "y": round(float(xy[index, 1]), 4)}
                              for name, xy in layouts.items()}
        point.update(point["positions"][updated["projection"]])
    result = db["run_cluster_maps"].update_one(
        {"_id": run_id, "projection": original["projection"], "points": original["points"]},
        {"$set": {name: updated[name] for name in ("projection", "projections", "points")}},
    )
    if result.matched_count != 1:
        raise RuntimeError("cluster map changed during projection upgrade")
    return updated
