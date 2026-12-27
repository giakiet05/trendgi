"""Maintenance for embedding profiles (plan v0.8 section 3.18).

- `backfill_embedding_model`: give topics and run clusters written before v0.8 a readable `embedding_model`.
- `embed_corpus`: encode every eligible document of a window with one profile ahead of a backtest series, so the
  series runs never call the encoder and their timings stay comparable across models.
- `rekey_topics`: move ACTIVE/DORMANT topics to another profile. MATCH only considers topics whose `identity_key`
  equals the run's encoder, so without this a profile change starts a fresh topic set.

All functions write to the processor database given to them; callers pass the pipeline database only after
an explicit confirmation flag.
"""

from __future__ import annotations

import logging
from collections.abc import Callable
from dataclasses import asdict, dataclass
from datetime import datetime, timezone

import numpy as np
from bson import Binary
from pymongo import UpdateMany, UpdateOne
from pymongo.database import Database

from trend_processor.config import EmbeddingSettings
from trend_processor.preprocessing.compose import PREPROCESSING_VERSION
from trend_processor.processing.embedding import (
    Embedder,
    EmbedderIdentity,
    build_embedder,
    identity_of,
    to_binary,
)
from trend_processor.processing.topic_status import ACTIVE, DORMANT
from trend_processor.steps.batching import chunked
from trend_processor.storage.processing import (
    ASSIGNMENTS,
    EMBEDDINGS,
    RUN_CLUSTERS,
    TOPICS,
    eligible_documents,
    embedded_document_ids,
    load_embeddings,
    write_embeddings,
)

logger = logging.getLogger("trend_processor.embedding_admin")

# Run ID recorded on vectors written outside a pipeline run.
PRE_EMBED_RUN_ID = "embed-corpus"


def model_label(identity: dict) -> str:
    """Return the readable `model@revision` of a stored identity, as `EmbedderIdentity.label` does.

    Args:
        identity: `document_embeddings.identity`.

    Returns:
        Readable model name.
    """

    return EmbedderIdentity(**identity).label


def backfill_embedding_model(db: Database, *, dry_run: bool = False) -> dict[str, int]:
    """Fill `embedding_model` on topics and `identity_key` + `embedding_model` on run clusters that lack them.

    Topics already carry `identity_key`; a run cluster takes the key of a topic its run assigned documents to,
    since step outputs are not stored on pipeline runs.

    Args:
        db: Processor database.
        dry_run: Count without writing.

    Returns:
        Counters `topics_updated`, `clusters_updated`, `clusters_unresolved` (runs without any topic assignment)
        and `identities_unknown` (keys with no stored vector to read the model from).
    """

    labels: dict[str, str | None] = {}

    def label_of(key: str) -> str | None:
        if key not in labels:
            row = db[EMBEDDINGS].find_one({"identity_key": key}, projection={"identity": 1})
            labels[key] = model_label(row["identity"]) if row and row.get("identity") else None
        return labels[key]

    counts = {"topics_updated": 0, "clusters_updated": 0, "clusters_unresolved": 0, "identities_unknown": 0}
    missing = {"$in": [None, ""]}
    for key in db[TOPICS].distinct("identity_key", {"embedding_model": missing}):
        label = label_of(key)
        if label is None:
            counts["identities_unknown"] += 1
            logger.warning("no stored vector for identity", extra={"identity_key": key})
            continue
        query = {"identity_key": key, "embedding_model": missing}
        counts["topics_updated"] += db[TOPICS].count_documents(query)
        if not dry_run:
            db[TOPICS].update_many(query, {"$set": {"embedding_model": label}})
    operations = []
    for run_id in db[RUN_CLUSTERS].distinct("run_id", {"identity_key": {"$exists": False}}):
        assignment = db[ASSIGNMENTS].find_one({"run_id": run_id}, projection={"topic_id": 1})
        topic = db[TOPICS].find_one({"_id": assignment["topic_id"]}, projection={"identity_key": 1}) if assignment else None
        key = topic.get("identity_key") if topic else None
        query = {"run_id": run_id, "identity_key": {"$exists": False}}
        if key is None or label_of(key) is None:
            counts["clusters_unresolved"] += db[RUN_CLUSTERS].count_documents(query)
            continue
        counts["clusters_updated"] += db[RUN_CLUSTERS].count_documents(query)
        operations.append(UpdateMany(query, {"$set": {"identity_key": key, "embedding_model": label_of(key)}}))
    if operations and not dry_run:
        for chunk in chunked(operations, 500):
            db[RUN_CLUSTERS].bulk_write(chunk, ordered=False)
    return counts


def embed_corpus(db: Database, embedding: EmbeddingSettings, *, start: datetime, end: datetime, dry_run: bool = False,
                 embedder_factory: Callable[[EmbeddingSettings], Embedder] = build_embedder,
                 version: str = PREPROCESSING_VERSION) -> dict[str, int]:
    """Encode every eligible document published in a window that has no up-to-date vector of this profile.

    Args:
        db: Processor database.
        embedding: Settings of the profile to encode with.
        start: Earliest publication time.
        end: Latest publication time.
        dry_run: Count missing vectors without calling the encoder.
        embedder_factory: Builds the encoder; tests inject a fake.
        version: Document version to encode.

    Returns:
        Counters `documents`, `embeddings_reused`, `embeddings_created`.
    """

    identity = identity_of(embedding)
    documents = eligible_documents(db, version=version, start=start, end=end)
    done = embedded_document_ids(db[EMBEDDINGS], {document.id: document.text for document in documents}, identity.key)
    missing = [document for document in documents if document.id not in done]
    counts = {"documents": len(documents), "embeddings_reused": len(done), "embeddings_created": 0}
    if dry_run or not missing:
        return counts
    embedder = embedder_factory(embedding)
    for chunk in chunked(missing, embedding.chunk_size):
        vectors = embedder.encode([document.text for document in chunk])
        counts["embeddings_created"] += write_embeddings(
            db[EMBEDDINGS], zip([document.id for document in chunk], [document.text for document in chunk], vectors, strict=True),
            identity=asdict(identity), identity_key=identity.key, run_id=PRE_EMBED_RUN_ID, created_at=datetime.now(timezone.utc))
        logger.info("corpus chunk embedded", extra={"profile": embedding.profile, "counts": counts})
    return counts


@dataclass(frozen=True)
class RekeyResult:
    """Outcome of moving topics to another encoder.

    Attributes:
        rekeyed: Topics whose centroid was recomputed with the new encoder.
        without_vectors: Topics none of whose last members has a vector of the new encoder; left unchanged.
        already: Topics already on the new encoder.
    """

    rekeyed: int
    without_vectors: int
    already: int


def rekey_topics(db: Database, embedding: EmbeddingSettings, *, namespace: str | None, dry_run: bool = False) -> RekeyResult:
    """Move ACTIVE and DORMANT topics of one namespace to another embedding profile.

    The new centroid is the L2-normalized mean of the new vectors of the topic's last members (the posts of
    its clusters in `last_run_id`), as CLUSTER_DOCUMENTS computes cluster centroids. The previous key, model and centroid
    are pushed onto `identity_history`. Run `embed-corpus` for the window first so members have vectors.

    Args:
        db: Processor database.
        embedding: Settings of the target profile.
        namespace: Topic namespace; None for production topics.
        dry_run: Count without writing.

    Returns:
        Counts of rekeyed, skipped and already moved topics.
    """

    identity = identity_of(embedding)
    rekeyed = without_vectors = already = 0
    operations = []
    now = datetime.now(timezone.utc)
    topics = db[TOPICS].find({"namespace": namespace, "lifecycle_status": {"$in": [ACTIVE, DORMANT]}},
                             projection={"identity_key": 1, "embedding_model": 1, "centroid": 1, "last_run_id": 1})
    for topic in topics:
        if topic.get("identity_key") == identity.key:
            already += 1
            continue
        members = [row["document_id"] for row in db[ASSIGNMENTS].find(
            {"cluster_run_id": topic.get("last_run_id"), "cluster_topic_id": topic["_id"]}, projection={"document_id": 1})]
        vectors = load_embeddings(db[EMBEDDINGS], members, identity.key)
        if not vectors:
            without_vectors += 1
            logger.warning("topic has no vectors of the new profile", extra={"topic_id": topic["_id"], "members": len(members)})
            continue
        mean = np.stack(list(vectors.values())).mean(axis=0)
        norm = float(np.linalg.norm(mean))
        centroid = mean / norm if norm else mean
        rekeyed += 1
        operations.append(UpdateOne({"_id": topic["_id"]}, {
            "$set": {"identity_key": identity.key, "embedding_model": identity.label, "centroid": Binary(to_binary(centroid)),
                     "updated_at": now},
            "$push": {"identity_history": {"identity_key": topic.get("identity_key"), "embedding_model": topic.get("embedding_model"),
                                           "centroid": topic.get("centroid"), "replaced_at": now}},
        }))
    if operations and not dry_run:
        for chunk in chunked(operations, 500):
            db[TOPICS].bulk_write(chunk, ordered=False)
    return RekeyResult(rekeyed=rekeyed, without_vectors=without_vectors, already=already)
