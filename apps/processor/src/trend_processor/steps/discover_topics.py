"""DISCOVER_TOPICS: cluster the window ending at T and match clusters to existing topics."""

from __future__ import annotations

import logging
import time
from datetime import datetime, timedelta, timezone

import numpy as np
from bson.binary import Binary
from pymongo import InsertOne, UpdateOne
from pymongo.database import Database

from trend_processor.config import Settings
from trend_processor.preprocessing.compose import PREPROCESSING_VERSION
from trend_processor.processing.clustering import Cluster, cluster_documents
from trend_processor.processing.embedding import from_binary, identity_of, to_binary
from trend_processor.processing.matching import CandidateTopic, Match, match_clusters
from trend_processor.processing.relevance import gated_queries, off_query, query_relevance
from trend_processor.steps.base import StepContext, StepError, StepResult
from trend_processor.steps.batching import chunked
from trend_processor.steps.embed_documents import require_embedding
from trend_processor.storage.mongo import ITEMS, connect
from trend_processor.storage.processing import (
    ASSIGNMENTS, EMBEDDINGS, QUERY_EMBEDDINGS, TOPICS, EligibleDocument, eligible_documents, item_discovery, load_embeddings,
    load_query_embeddings,
)
from trend_processor.worker.schemas import JobInput, ProcessingParameters

logger = logging.getLogger("trend_processor.steps.discover_topics")
TOPIC_NAME_KEYWORDS = 3


def candidate_topics(db: Database, *, identity_key: str, evaluated_at: datetime, run_id: str,
                     params: ProcessingParameters) -> list[CandidateTopic]:
    """Return topics of the same embedding space seen within the item-age limit, as they were before this run.

    Topics created by this run are excluded and topics already updated by it expose their previous
    centroid, so a retried step reproduces the same matching.

    Args:
        db: Processor database.
        identity_key: Encoder identity key; vectors of other encoders are not comparable.
        evaluated_at: Evaluation time T.
        run_id: Current run.
        params: Run parameters.

    Returns:
        Candidate topics ordered by ID.
    """

    since = evaluated_at - timedelta(hours=params.max_item_age_hours)
    cursor = db[TOPICS].find({"identity_key": identity_key, "last_seen_at": {"$gte": since}, "created_by_run_id": {"$ne": run_id}},
                             projection={"centroid": 1, "centroid_before": 1, "last_run_id": 1}).sort("_id", 1)
    candidates = []
    for row in cursor:
        stored = row["centroid_before"] if row.get("last_run_id") == run_id else row["centroid"]
        candidates.append(CandidateTopic(row["_id"], from_binary(bytes(stored))))
    return candidates


def _topic_fields(cluster: Cluster, documents: list[EligibleDocument], match: Match) -> dict:
    """Describe a cluster for its topic record."""

    keywords = [{"term": term, "weight": round(weight, 6)} for term, weight in cluster.keywords]
    return {
        "name": ", ".join(entry["term"] for entry in keywords[:TOPIC_NAME_KEYWORDS]) or f"topic {cluster.label}",
        "keywords": keywords,
        "size": len(cluster.members),
        "sources": _sources(cluster, documents),
        "representative_document_ids": [documents[i].id for i in cluster.representative],
        "sample_document_ids": [documents[i].id for i in cluster.sample],
        "last_similarity": None if match.similarity is None else round(match.similarity, 6),
    }


def _sources(cluster: Cluster, documents: list[EligibleDocument]) -> dict[str, int]:
    """Count cluster members per platform."""

    counts: dict[str, int] = {}
    for index in cluster.members:
        counts[documents[index].source] = counts.get(documents[index].source, 0) + 1
    return dict(sorted(counts.items()))


class DiscoverTopicsStep:
    """Cluster with BERTopic on stored vectors and keep topic IDs stable across runs."""

    def __init__(self, settings: Settings) -> None:
        """Wire dependencies.

        Args:
            settings: Processor settings.
        """

        self._settings = settings

    def __call__(self, job_input: JobInput, context: StepContext) -> StepResult:
        """Cluster eligible documents, match topics and record assignments of this run.

        Args:
            job_input: Evaluation time and parameters.
            context: Job context.

        Returns:
            Counters of clustered and off-query documents, clusters, outliers and new or matched topics.

        Raises:
            StepError: `EMBEDDINGS_MISSING` when EMBED_DOCUMENTS did not cover every eligible document
                or every keyword query of the gated documents.
        """

        identity = identity_of(require_embedding(self._settings))
        params, evaluated_at, run_id = job_input.parameters, job_input.evaluated_at, context.run_id
        target = self._settings.mongo
        with connect(target) as client:
            db = client[target.database]
            documents = eligible_documents(db, version=PREPROCESSING_VERSION, end=evaluated_at,
                                           start=evaluated_at - timedelta(hours=params.cluster_window_hours))
            vectors = load_embeddings(db[EMBEDDINGS], [document.id for document in documents], identity.key)
            if len(vectors) != len(documents):
                raise StepError("EMBEDDINGS_MISSING", f"{len(documents) - len(vectors)} eligible documents have no vector; retry EMBED_DOCUMENTS.")
            context.checkpoint()
            started = time.perf_counter()
            embeddings = np.stack([vectors[document.id] for document in documents]) if documents else np.zeros((0, 1), np.float32)
            off = self._off_query(db, documents, embeddings, params.query_relevance_min, identity.key)
            kept = [index for index in range(len(documents)) if not off[index]]
            clustered = [documents[index] for index in kept]
            result = cluster_documents([document.text for document in clustered], embeddings[kept], params)
            context.checkpoint()
            candidates = candidate_topics(db, identity_key=identity.key, evaluated_at=evaluated_at, run_id=run_id, params=params)
            matches = match_clusters({cluster.label: cluster.centroid for cluster in result.clusters}, candidates,
                                     threshold=params.topic_match_threshold, run_id=run_id)
            self._write(db, clustered, result.clusters, matches, candidates, identity.key, evaluated_at, run_id,
                        off_query_documents=[documents[index] for index in range(len(documents)) if off[index]])
        outliers = sum(1 for label in result.labels if label < 0)
        counts = {"documents_clustered": len(clustered), "documents_off_query": int(off.sum()), "clusters": len(result.clusters),
                  "outliers": outliers, "topics_created": sum(match.is_new for match in matches),
                  "topics_matched": sum(not match.is_new for match in matches), "candidate_topics": len(candidates)}
        logger.info("topics discovered", extra={"run_id": run_id, "step": "DISCOVER_TOPICS", "counts": counts,
                                                "seconds": round(time.perf_counter() - started, 1)})
        return StepResult(counts, {"skipped_reason": result.skipped_reason} if result.skipped_reason else {})

    @staticmethod
    def _off_query(db: Database, documents: list[EligibleDocument], embeddings: np.ndarray, threshold: float | None,
                   identity_key: str) -> np.ndarray:
        """Return which eligible documents the query relevance gate removes before clustering.

        Args:
            db: Processor database.
            documents: Eligible documents of the window.
            embeddings: Their vectors in the same order.
            threshold: Minimum centered cosine to the query; None disables the gate.
            identity_key: Encoder identity key.

        Returns:
            Boolean mask over `documents`.

        Raises:
            StepError: `EMBEDDINGS_MISSING` when a query of a gated document has no vector.
        """

        if threshold is None or not documents:
            return np.zeros(len(documents), dtype=bool)
        discovery = item_discovery(db, [document.content_item_id for document in documents])
        queries = [gated_queries(found.seed, found.queries) if (found := discovery.get(document.content_item_id)) else ()
                   for document in documents]
        needed = sorted({query for own in queries for query in own})
        vectors = load_query_embeddings(db[QUERY_EMBEDDINGS], needed, identity_key)
        if len(vectors) != len(needed):
            raise StepError("EMBEDDINGS_MISSING", f"{len(needed) - len(vectors)} search queries have no vector; retry EMBED_DOCUMENTS.")
        return off_query(query_relevance(embeddings, queries, vectors), threshold)

    def _write(self, db: Database, documents: list[EligibleDocument], clusters: list[Cluster], matches: list[Match],
               candidates: list[CandidateTopic], identity_key: str, evaluated_at: datetime, run_id: str, *,
               off_query_documents: list[EligibleDocument]) -> None:
        """Upsert topics, replace this run's assignments and point items at their topic.

        Documents removed by the query relevance gate get no assignment; their item membership is
        cleared and marked `excluded_reason: off_query` so an earlier run's topic does not linger.
        """

        now = datetime.now(timezone.utc)
        before = {candidate.id: candidate.centroid for candidate in candidates}
        topic_ops = []
        for cluster, match in zip(clusters, matches, strict=True):
            fields = {**_topic_fields(cluster, documents, match), "centroid": Binary(to_binary(cluster.centroid)),
                      "last_run_id": run_id, "last_seen_at": evaluated_at, "updated_at": now}
            if match.is_new:
                topic_ops.append(UpdateOne({"_id": match.topic_id}, {
                    "$set": {**fields, "centroid_before": None},
                    "$setOnInsert": {"identity_key": identity_key, "created_at": evaluated_at, "created_by_run_id": run_id, "quality": None},
                }, upsert=True))
            else:
                topic_ops.append(UpdateOne({"_id": match.topic_id}, {
                    "$set": {**fields, "centroid_before": Binary(to_binary(before[match.topic_id]))}}))
        if topic_ops:
            db[TOPICS].bulk_write(topic_ops, ordered=False)
        topic_of = {cluster.label: match.topic_id for cluster, match in zip(clusters, matches, strict=True)}
        assigned: dict[int, str] = {index: topic_of[cluster.label] for cluster in clusters for index in cluster.members}
        db[ASSIGNMENTS].delete_many({"run_id": run_id})
        rows = [InsertOne({"_id": f"{run_id}:{documents[index].id}", "run_id": run_id, "topic_id": topic_id,
                           "document_id": documents[index].id, "content_item_id": documents[index].content_item_id,
                           "source": documents[index].source, "published_at": documents[index].published_at,
                           "evaluated_at": evaluated_at}) for index, topic_id in sorted(assigned.items())]
        for chunk in chunked(rows, 1000):
            db[ASSIGNMENTS].bulk_write(chunk, ordered=False)
        membership = [UpdateOne({"_id": document.content_item_id}, {"$set": {"topic_membership": {
            "topic_id": assigned.get(index), "run_id": run_id, "evaluated_at": evaluated_at}}})
            for index, document in enumerate(documents)]
        membership += [UpdateOne({"_id": document.content_item_id}, {"$set": {"topic_membership": {
            "topic_id": None, "run_id": run_id, "evaluated_at": evaluated_at, "excluded_reason": "off_query"}}})
            for document in off_query_documents]
        for chunk in chunked(membership, 1000):
            db[ITEMS].bulk_write(chunk, ordered=False)
