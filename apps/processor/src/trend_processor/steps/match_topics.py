"""MATCH_TOPICS: turn the clusters of a run into long-lived topics with stable IDs."""

from __future__ import annotations

import logging
from collections import defaultdict
from datetime import datetime, timedelta, timezone

import numpy as np
from bson.binary import Binary
from pymongo import InsertOne, UpdateOne
from pymongo.database import Database

from trend_processor.config import Settings
from trend_processor.processing.embedding import from_binary, identity_of, to_binary
from trend_processor.processing.matching import (
    CandidateTopic,
    Match,
    match_by_shared_items,
    match_clusters,
)
from trend_processor.processing.topic_status import status_filters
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
    centroid and member run, so a retried step reproduces the same matching. Topics created after T
    are excluded so a replay of a past T (lab series, backfill) cannot match topics from its future,
    and only topics of the run's `topic_namespace` take part (None: topics without a namespace).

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
    query = {"identity_key": identity_key, "last_seen_at": {"$gte": since}, "created_at": {"$lte": evaluated_at},
             "created_by_run_id": {"$ne": run_id}, "namespace": params.topic_namespace}
    cursor = db[TOPICS].find(query, projection={"centroid": 1, "centroid_before": 1, "last_run_id": 1,
                                                "previous_run_id": 1}).sort("_id", 1)
    candidates = []
    for row in cursor:
        updated_by_this_run = row.get("last_run_id") == run_id
        stored = row["centroid_before"] if updated_by_this_run else row["centroid"]
        member_run_id = row.get("previous_run_id") if updated_by_this_run else row.get("last_run_id")
        candidates.append(CandidateTopic(row["_id"], from_binary(bytes(stored)), member_run_id))
    return candidates


def topic_members(db: Database, candidates: list[CandidateTopic]) -> dict[str, set[str]]:
    """Return the content item IDs of each candidate topic at its latest appearance before this run.

    Args:
        db: Processor database.
        candidates: Candidate topics with their member runs.

    Returns:
        Content item IDs per topic ID; topics without a member run are absent.
    """

    run_of = {candidate.id: candidate.member_run_id for candidate in candidates if candidate.member_run_id}
    members: dict[str, set[str]] = {}
    if not run_of:
        return members
    cursor = db[ASSIGNMENTS].find({"run_id": {"$in": sorted(set(run_of.values()))}, "topic_id": {"$in": sorted(run_of)}},
                                  projection={"_id": 0, "run_id": 1, "topic_id": 1, "content_item_id": 1})
    for row in cursor:
        if run_of.get(row["topic_id"]) == row["run_id"]:
            members.setdefault(row["topic_id"], set()).add(row["content_item_id"])
    return members


def match_run(db: Database, clusters: list[dict], documents: list[EligibleDocument], candidates: list[CandidateTopic],
              params: ProcessingParameters, run_id: str) -> list[Match]:
    """Match this run's clusters to candidate topics with the run's `topic_match_mode`.

    Args:
        db: Processor database (read for previous members in shared_items mode).
        clusters: Run clusters with `centroid` and `members` (document IDs).
        documents: Kept documents of the run, to map documents to content items.
        candidates: Candidate topics.
        params: Run parameters.
        run_id: Current run.

    Returns:
        One match per cluster, ordered by label.
    """

    if params.topic_match_mode == "shared_items":
        item_of = {document.id: document.content_item_id for document in documents}
        cluster_items = {cluster["label"]: {item_of[document_id] for document_id in cluster["members"] if document_id in item_of}
                         for cluster in clusters}
        return match_by_shared_items(cluster_items, topic_members(db, candidates),
                                     min_overlap=params.topic_match_min_overlap, run_id=run_id,
                                     join_min_overlap=params.topic_join_min_overlap or None,
                                     join_min_cos=params.topic_join_min_cos,
                                     centroids={cluster["label"]: from_binary(bytes(cluster["centroid"])) for cluster in clusters})
    return match_clusters({cluster["label"]: from_binary(bytes(cluster["centroid"])) for cluster in clusters}, candidates,
                          threshold=params.topic_match_threshold, run_id=run_id)


def topic_fields(cluster: dict, match: Match, joined: list[dict] | None = None) -> dict:
    """Describe the run clusters of one topic for its topic record.

    The cluster that kept the topic gives the name, keywords and evidence; clusters that joined it
    (v0.7 round 3) add their size, sources and evidence after the kept cluster's.

    Args:
        cluster: `run_clusters` document of the cluster that kept or created the topic.
        match: Matching decision of that cluster.
        joined: Other clusters of the run that joined the topic.

    Returns:
        Topic fields shared by new and matched topics, with `joined_clusters` (0 without joins).
    """

    joined = joined or []
    keywords = [{"term": entry["term"], "weight": round(entry["weight"], 6)} for entry in cluster["keywords"]]
    sources: dict[str, int] = defaultdict(int)
    for part in (cluster, *joined):
        for source, count in part["sources"].items():
            sources[source] += count
    return {
        "name": ", ".join(entry["term"] for entry in keywords[:TOPIC_NAME_KEYWORDS]) or f"topic {cluster['label']}",
        "keywords": keywords,
        "size": sum(part["size"] for part in (cluster, *joined)),
        "sources": dict(sorted(sources.items())),
        "representative_document_ids": [doc for part in (cluster, *joined) for doc in part["representative_document_ids"]],
        "sample_document_ids": [doc for part in (cluster, *joined) for doc in part["sample_document_ids"]],
        "last_similarity": None if match.similarity is None else round(match.similarity, 6),
        "joined_clusters": len(joined),
    }


def topic_centroid(clusters: list[dict]) -> bytes:
    """Return the stored centroid of a topic made of one or several clusters of a run.

    One cluster keeps its centroid bytes unchanged; several give their size-weighted mean, L2-normalized.

    Args:
        clusters: `run_clusters` documents of the topic.

    Returns:
        Centroid as float32 bytes.
    """

    if len(clusters) == 1:
        return bytes(clusters[0]["centroid"])
    vectors = np.stack([from_binary(bytes(cluster["centroid"])) for cluster in clusters])
    mean = np.average(vectors, axis=0, weights=[max(cluster["size"], 1) for cluster in clusters])
    norm = float(np.linalg.norm(mean))
    return to_binary(mean / norm if norm else mean)


class MatchTopicsStep:
    """Match run clusters to existing topics and record which topic every document joined.

    Matching is one-to-one unless `topic_join_min_overlap` lets split parts join their topic.
    """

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
            Counters `topics_created`, `topics_matched`, `topics_joined` (clusters that joined a topic
            another cluster continued), `candidate_topics`.
        """

        identity = identity_of(require_embedding(self._settings))
        params, evaluated_at, run_id = job_input.parameters, job_input.evaluated_at, context.run_id
        target = self._settings.mongo
        with connect(target) as client:
            db = client[target.database]
            clusters = run_clusters(db, run_id)
            documents = selected_documents(db, run_id, kept_only=True, with_text=False)
            candidates = candidate_topics(db, identity_key=identity.key, evaluated_at=evaluated_at, run_id=run_id, params=params)
            matches = match_run(db, clusters, documents, candidates, params, run_id)
            context.checkpoint()
            self._write(db, documents, clusters, matches, candidates, identity.key, evaluated_at, run_id, params.topic_namespace)
        for cluster, match in zip(clusters, matches, strict=True):
            name = ", ".join(entry["term"] for entry in cluster["keywords"][:TOPIC_NAME_KEYWORDS]) or f"cluster {cluster['label']}"
            message = "cluster became a new topic" if match.is_new else (
                "split cluster joined a continued topic" if match.joined else "cluster joined a topic")
            logger.info(message,
                        extra={"run_id": run_id, "step": "MATCH_TOPICS", "cluster": cluster["label"], "size": len(cluster["members"]),
                               "topic_id": match.topic_id, "score": None if match.similarity is None else round(match.similarity, 3), "keywords": name})
        scores = sorted(match.similarity for match in matches if match.similarity is not None)
        counts = {"topics_created": sum(match.is_new for match in matches),
                  "topics_matched": sum(not match.is_new and not match.joined for match in matches),
                  "topics_joined": sum(match.joined for match in matches), "candidate_topics": len(candidates)}
        logger.info("topics matched", extra={"run_id": run_id, "step": "MATCH_TOPICS", "counts": counts,
                                             "match_mode": params.topic_match_mode,
                                             "median_match_score": round(scores[len(scores) // 2], 4) if scores else None})
        return StepResult(counts, {})

    @staticmethod
    def _write(db: Database, documents: list[EligibleDocument], clusters: list[dict], matches: list[Match],
               candidates: list[CandidateTopic], identity_key: str, evaluated_at: datetime, run_id: str,
               namespace: str | None) -> None:
        """Upsert topics, replace this run's assignments and point kept items at their topic (None for outliers).

        A matched topic keeps its previous centroid and member run (`centroid_before`, `previous_run_id`)
        so a retry of this run sees the topic as it was before. A topic several clusters joined is written
        once, from all of them.
        """

        now = datetime.now(timezone.utc)
        before = {candidate.id: candidate for candidate in candidates}
        joined: dict[str, list[dict]] = defaultdict(list)
        for cluster, match in zip(clusters, matches, strict=True):
            if match.joined:
                joined[match.topic_id].append(cluster)
        topic_ops = []
        for cluster, match in zip(clusters, matches, strict=True):
            if match.joined:
                continue
            parts = joined.get(match.topic_id, [])
            fields = {**topic_fields(cluster, match, parts), "centroid": Binary(topic_centroid([cluster, *parts])),
                      "last_run_id": run_id, "last_seen_at": evaluated_at, "updated_at": now}
            if match.is_new:
                topic_ops.append(UpdateOne({"_id": match.topic_id}, {
                    "$set": {**fields, "centroid_before": None, "previous_run_id": None},
                    "$setOnInsert": {"identity_key": identity_key, "created_at": evaluated_at, "created_by_run_id": run_id,
                                     "namespace": namespace, "analysis": None},
                }, upsert=True))
            else:
                topic_ops.append(UpdateOne({"_id": match.topic_id}, {
                    "$set": {**fields, "centroid_before": Binary(to_binary(before[match.topic_id].centroid)),
                             "previous_run_id": before[match.topic_id].member_run_id}}))
        if topic_ops:
            db[TOPICS].bulk_write(topic_ops, ordered=False)
        for status, seen in status_filters(evaluated_at).items():
            db[TOPICS].update_many({"namespace": namespace, "last_seen_at": seen, "lifecycle_status": {"$ne": status}},
                                   {"$set": {"lifecycle_status": status}})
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
