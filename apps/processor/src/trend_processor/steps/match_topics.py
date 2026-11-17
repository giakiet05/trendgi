"""MATCH_TOPICS: turn the clusters of a run into long-lived topics with stable IDs."""

from __future__ import annotations

import logging
from datetime import datetime, timedelta, timezone

from bson.binary import Binary
from pymongo import InsertOne, UpdateOne
from pymongo.database import Database

from trend_processor.config import Settings
from trend_processor.processing.embedding import from_binary, identity_of, to_binary
from trend_processor.processing.matching import CandidateTopic, Match, match_clusters
from trend_processor.steps.base import StepContext, StepResult
from trend_processor.steps.batching import chunked
from trend_processor.steps.embed_documents import require_embedding
from trend_processor.storage.mongo import ITEMS, connect
from trend_processor.storage.processing import (
    ASSIGNMENTS,
    TOPICS,
    EligibleDocument,
    run_clusters,
    selected_documents,
)
from trend_processor.worker.schemas import JobInput, ProcessingParameters

logger = logging.getLogger("trend_processor.steps.match_topics")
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


def topic_fields(cluster: dict, match: Match) -> dict:
    """Describe a stored run cluster for its topic record.

    Args:
        cluster: `run_clusters` document with `members`.
        match: Matching decision of the cluster.

    Returns:
        Topic fields shared by new and matched topics.
    """

    keywords = [{"term": entry["term"], "weight": round(entry["weight"], 6)} for entry in cluster["keywords"]]
    return {
        "name": ", ".join(entry["term"] for entry in keywords[:TOPIC_NAME_KEYWORDS]) or f"topic {cluster['label']}",
        "keywords": keywords,
        "size": cluster["size"],
        "sources": cluster["sources"],
        "representative_document_ids": cluster["representative_document_ids"],
        "sample_document_ids": cluster["sample_document_ids"],
        "last_similarity": None if match.similarity is None else round(match.similarity, 6),
    }


class MatchTopicsStep:
    """Match run clusters to existing topics one-to-one and record which topic every document joined."""

    def __init__(self, settings: Settings) -> None:
        """Wire dependencies.

        Args:
            settings: Processor settings.
        """

        self._settings = settings

    def __call__(self, job_input: JobInput, context: StepContext) -> StepResult:
        """Match the clusters of this run and write topics, assignments and item membership.

        Args:
            job_input: Evaluation time and parameters (match threshold, item age).
            context: Job context.

        Returns:
            Counters `topics_created`, `topics_matched`, `candidate_topics`.
        """

        identity = identity_of(require_embedding(self._settings))
        params, evaluated_at, run_id = job_input.parameters, job_input.evaluated_at, context.run_id
        target = self._settings.mongo
        with connect(target) as client:
            db = client[target.database]
            clusters = run_clusters(db, run_id)
            documents = selected_documents(db, run_id, kept_only=True, with_text=False)
            candidates = candidate_topics(db, identity_key=identity.key, evaluated_at=evaluated_at, run_id=run_id, params=params)
            matches = match_clusters({cluster["label"]: from_binary(bytes(cluster["centroid"])) for cluster in clusters}, candidates,
                                     threshold=params.topic_match_threshold, run_id=run_id)
            context.checkpoint()
            self._write(db, documents, clusters, matches, candidates, identity.key, evaluated_at, run_id)
        counts = {"topics_created": sum(match.is_new for match in matches), "topics_matched": sum(not match.is_new for match in matches),
                  "candidate_topics": len(candidates)}
        logger.info("topics matched", extra={"run_id": run_id, "step": "MATCH_TOPICS", "counts": counts})
        return StepResult(counts, {})

    @staticmethod
    def _write(db: Database, documents: list[EligibleDocument], clusters: list[dict], matches: list[Match],
               candidates: list[CandidateTopic], identity_key: str, evaluated_at: datetime, run_id: str) -> None:
        """Upsert topics, replace this run's assignments and point kept items at their topic (None for outliers)."""

        now = datetime.now(timezone.utc)
        before = {candidate.id: candidate.centroid for candidate in candidates}
        topic_ops = []
        for cluster, match in zip(clusters, matches, strict=True):
            fields = {**topic_fields(cluster, match), "centroid": Binary(bytes(cluster["centroid"])), "last_run_id": run_id,
                      "last_seen_at": evaluated_at, "updated_at": now}
            if match.is_new:
                topic_ops.append(UpdateOne({"_id": match.topic_id}, {
                    "$set": {**fields, "centroid_before": None},
                    "$setOnInsert": {"identity_key": identity_key, "created_at": evaluated_at, "created_by_run_id": run_id,
                                     "analysis": None},
                }, upsert=True))
            else:
                topic_ops.append(UpdateOne({"_id": match.topic_id}, {
                    "$set": {**fields, "centroid_before": Binary(to_binary(before[match.topic_id]))}}))
        if topic_ops:
            db[TOPICS].bulk_write(topic_ops, ordered=False)
        topic_of = {cluster["label"]: match.topic_id for cluster, match in zip(clusters, matches, strict=True)}
        assigned = {document_id: topic_of[cluster["label"]] for cluster in clusters for document_id in cluster["members"]}
        db[ASSIGNMENTS].delete_many({"run_id": run_id})
        rows = [InsertOne({"_id": f"{run_id}:{document.id}", "run_id": run_id, "topic_id": assigned[document.id],
                           "document_id": document.id, "content_item_id": document.content_item_id,
                           "source": document.source, "published_at": document.published_at, "evaluated_at": evaluated_at})
                for document in documents if document.id in assigned]
        for chunk in chunked(rows, 1000):
            db[ASSIGNMENTS].bulk_write(chunk, ordered=False)
        membership = [UpdateOne({"_id": document.content_item_id}, {"$set": {"topic_membership": {
            "topic_id": assigned.get(document.id), "run_id": run_id, "evaluated_at": evaluated_at}}}) for document in documents]
        for chunk in chunked(membership, 1000):
            db[ITEMS].bulk_write(chunk, ordered=False)
