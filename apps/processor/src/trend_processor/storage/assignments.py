"""Keep the topic every document belongs to (`topic_assignments`), one row per namespace and document.

A row is overwritten by the next run that places the document. It carries the state before that run, so repeating the
run starts from the same assignments and gives the same result.
"""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from datetime import datetime

from pymongo import DeleteOne, ReplaceOne, UpdateOne
from pymongo.database import Database

from trend_processor.processing.matching import BY_CLUSTER
from trend_processor.steps.batching import chunked
from trend_processor.storage.processing import (
    ASSIGNMENTS,
    LOOKUP_BATCH,
    RUN_DOCUMENTS,
    TOPICS,
    EligibleDocument,
)


@dataclass(frozen=True)
class Placement:
    """Topic of one document in one run.

    Attributes:
        topic_id: Topic.
        assigned_by: `CLUSTER` for a member of the topic's cluster, `LOOSE` for a post attached for counting only.
    """

    topic_id: str
    assigned_by: str


def assignment_id(namespace: str | None, document_id: str) -> str:
    """Return the row ID of a document; live rows and every backtest series stay apart."""

    return f"{namespace or 'live'}:{document_id}"


def restore_assignments(db: Database, run_id: str) -> int:
    """Undo what an earlier attempt of a run wrote, so the retry sees the state before it.

    Args:
        db: Processor database.
        run_id: Run being repeated.

    Returns:
        Number of rows restored or removed.
    """

    operations = [ReplaceOne({"_id": row["_id"]}, {"_id": row["_id"], **row["before"], "before": None}) if row.get("before")
                  else DeleteOne({"_id": row["_id"]}) for row in db[ASSIGNMENTS].find({"run_id": run_id})]
    for chunk in chunked(operations, LOOKUP_BATCH):
        db[ASSIGNMENTS].bulk_write(chunk, ordered=False)
    return len(operations)


def topic_members(db: Database, last_run: Mapping[str, str], since: datetime) -> dict[str, set[str]]:
    """Return the documents the last clusters of each topic held and that are still in the analysis window.

    Older documents can no longer be in any cluster; counting them would make an old topic ever harder to continue.

    Args:
        db: Processor database.
        last_run: Run that last gave each topic a cluster, per topic ID.
        since: Start of the analysis window.

    Returns:
        Document IDs per topic ID; topics without any are absent.
    """

    members: dict[str, set[str]] = {}
    for chunk in chunked(sorted(last_run), LOOKUP_BATCH):
        for row in db[ASSIGNMENTS].find({"cluster_topic_id": {"$in": chunk}, "published_at": {"$gte": since}},
                                        projection={"document_id": 1, "cluster_topic_id": 1, "cluster_run_id": 1}):
            if row["cluster_run_id"] == last_run[row["cluster_topic_id"]]:
                members.setdefault(row["cluster_topic_id"], set()).add(row["document_id"])
    return members


def write_assignments(db: Database, documents: Sequence[EligibleDocument], placed: Mapping[str, Placement], *, run_id: str,
                      evaluated_at: datetime, namespace: str | None) -> None:
    """Record the topic of every placed document, on the run's own rows and on the current assignments.

    Documents the run did not place keep their earlier row. A loose post keeps the cluster membership it had, because
    only cluster members take part in matching the next run.

    Args:
        db: Processor database, already restored with `restore_assignments`.
        documents: Kept documents of the run.
        placed: Placement per document ID.
        run_id: Run.
        evaluated_at: Evaluation time T.
        namespace: Topic namespace; None for live data.
    """

    db[RUN_DOCUMENTS].update_many({"run_id": run_id}, {"$set": {"topic_id": None, "assigned_by": None}})
    chosen = [document for document in documents if document.id in placed]
    for chunk in chunked(chosen, LOOKUP_BATCH):
        ids = [assignment_id(namespace, document.id) for document in chunk]
        stored = {row["_id"]: row for row in db[ASSIGNMENTS].find({"_id": {"$in": ids}})}
        current, per_run = [], []
        for document, row_id in zip(chunk, ids, strict=True):
            placement = placed[document.id]
            previous = {key: value for key, value in stored.get(row_id, {}).items() if key not in ("_id", "before")} or None
            in_cluster = placement.assigned_by == BY_CLUSTER
            current.append(ReplaceOne({"_id": row_id}, {
                "namespace": namespace, "document_id": document.id, "content_item_id": document.content_item_id,
                "source": document.source, "published_at": document.published_at, "topic_id": placement.topic_id,
                "assigned_by": placement.assigned_by, "run_id": run_id, "evaluated_at": evaluated_at,
                "cluster_topic_id": placement.topic_id if in_cluster else (previous or {}).get("cluster_topic_id"),
                "cluster_run_id": run_id if in_cluster else (previous or {}).get("cluster_run_id"),
                "before": previous}, upsert=True))
            per_run.append(UpdateOne({"_id": f"{run_id}:{document.id}"}, {"$set": {
                "topic_id": placement.topic_id, "assigned_by": placement.assigned_by}}))
        db[ASSIGNMENTS].bulk_write(current, ordered=False)
        db[RUN_DOCUMENTS].bulk_write(per_run, ordered=False)


# Topic fields a run overwrites; the copy in `before` lets a retry start from the state before the run.
RUN_FIELDS = ("size", "sources", "representative_document_ids", "sample_document_ids", "centroid", "clusters", "confirmed",
              "last_run_id", "last_seen_at", "dropped_cluster")


def restore_topics(db: Database, run_id: str) -> int:
    """Undo what an earlier attempt of a run wrote on topics that existed before it.

    Topics the attempt created stay until the retry has written its own: their IDs repeat, and deleting them first
    would lose what a user already edited.

    Args:
        db: Processor database.
        run_id: Run being repeated.

    Returns:
        Number of topics restored.
    """

    rows = list(db[TOPICS].find({"changed_by_run_id": run_id, "created_by_run_id": {"$ne": run_id}}, projection={"before": 1}))
    operations = [UpdateOne({"_id": row["_id"]}, {"$set": {**(row.get("before") or {}), "before": None, "changed_by_run_id": None}})
                  for row in rows]
    if operations:
        db[TOPICS].bulk_write(operations, ordered=False)
    return len(operations)
