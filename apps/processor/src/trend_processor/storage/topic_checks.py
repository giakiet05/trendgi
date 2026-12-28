"""Keep the outcome of every check REVIEW_TOPICS made (`topic_checks`) and carry out take-downs and merges.

Nothing is deleted. A row says what was asked, what the model answered and what was done, and everything a merge moved
carries the ID of its row, so the step can be repeated and an admin can undo it.
"""

from __future__ import annotations

from collections import Counter
from collections.abc import Mapping, Sequence
from datetime import datetime

import numpy as np
from bson.binary import Binary
from pymongo.database import Database

from trend_processor.processing.embedding import from_binary, to_binary
from trend_processor.processing.review_rules import (
    DIFFERENT,
    MERGED,
    PAIR,
    REMOVED,
    merge_events,
)
from trend_processor.processing.topic_status import ACTIVE, ARCHIVED
from trend_processor.processing.trend_rules import ENDED, OPEN_STATUSES, TOPIC_MERGED
from trend_processor.storage.assignments import RUN_FIELDS
from trend_processor.storage.processing import (
    ASSIGNMENTS,
    RUN_DOCUMENTS,
    TOPIC_CHECKS,
    TOPIC_OBSERVATIONS,
    TOPICS,
    TRENDS,
)


def check_id(run_id: str, kind: str, topic_id: str, other_id: str | None = None) -> str:
    """Return the ID of a check; repeating the run overwrites its own row."""

    return ":".join(part for part in (run_id, kind, topic_id, other_id) if part)


def restore_checks(db: Database, run_id: str, topic_ids: Sequence[str] | None = None, *, kind: str | None = None) -> int:
    """Undo what an earlier attempt of a run did after matching, so the retry sees the state before it.

    A row an admin already undid is left alone: its effects are gone and the admin's decision must stay.

    Args:
        db: Processor database.
        run_id: Run being repeated.
        topic_ids: Only take back checks of these topics; None for every check of the run.
        kind: Only take back checks of this kind; None for every kind.

    Returns:
        Number of checks taken back.
    """

    scope = {**({} if topic_ids is None else {"topic_id": {"$in": list(topic_ids)}}), **({} if kind is None else {"kind": kind})}
    rows = list(db[TOPIC_CHECKS].find({"run_id": run_id, "undone_at": None, **scope}).sort("order", -1))
    for row in rows:
        before = row.get("before") or {}
        if row["outcome"] == MERGED:
            move_back(db, row)
            for trend in before["trends"]:
                db[TRENDS].replace_one({"_id": trend["_id"]}, trend, upsert=True)
            db[TOPICS].update_one({"_id": row["topic_id"]}, {"$set": {
                **before["keep"], **({"matter": row["matter_before"]} if row.get("matter_before") else {})}})
            db[TOPICS].update_one({"_id": row["other_topic_id"]}, {
                "$set": {"lifecycle_status": before["lifecycle_status"]}, "$unset": {"removed": ""}})
        elif "check" in before:
            fields = {"lifecycle_status": before["lifecycle_status"], **({"check": before["check"]} if before["check"] else {})}
            db[TOPICS].update_one({"_id": row["topic_id"]}, {
                "$set": fields, "$unset": {"removed": "", **({} if before["check"] else {"check": ""})}})
        db[TOPIC_CHECKS].delete_one({"_id": row["_id"]})
    return len(rows)


def move_back(db: Database, row: Mapping) -> None:
    """Return the posts and developments a merge moved to the topic they came from.

    Args:
        db: Processor database.
        row: Merge row of `topic_checks`.
    """

    keep, drop, moved_by = row["topic_id"], row["other_topic_id"], row["_id"]
    for name, scope in ((ASSIGNMENTS, {}), (RUN_DOCUMENTS, {"run_id": row["run_id"]})):
        db[name].update_many({**scope, "topic_id": keep, "moved_by": moved_by},
                             {"$set": {"topic_id": drop}, "$unset": {"moved_from": "", "moved_by": ""}})
    db[ASSIGNMENTS].update_many({"cluster_topic_id": keep, "cluster_moved_by": moved_by},
                                {"$set": {"cluster_topic_id": drop}, "$unset": {"cluster_moved_by": ""}})
    db[TOPICS].update_one({"_id": keep}, {"$pull": {"events": {"moved_by": moved_by}}})


def record_matter(db: Database, topic: Mapping, row: dict, *, passed: bool, low_runs: int) -> None:
    """Store a matter check and its effect on the topic.

    Args:
        db: Processor database.
        topic: Topic as read before the check.
        row: Row of `topic_checks`, without `before`.
        passed: Whether the topic has passed a check, kept for the next one.
        low_runs: Checks in a row that found it off its matter, kept for the next one.
    """

    db[TOPIC_CHECKS].replace_one({"_id": row["_id"]}, {
        **row, "before": {"check": topic.get("check"), "lifecycle_status": topic.get("lifecycle_status")}}, upsert=True)
    change: dict = {"check": {"check_id": row["_id"], "outcome": row["outcome"], "run_id": row["run_id"], "at": row["evaluated_at"],
                              "passed": passed, "low_runs": low_runs}}
    if row["outcome"] == REMOVED:
        change |= {"removed": {"reason": row["reason"], "into": None, "check_id": row["_id"], "run_id": row["run_id"], "at": row["evaluated_at"]},
                   "lifecycle_status": ARCHIVED}
    db[TOPICS].update_one({"_id": topic["_id"]}, {"$set": change})


def record_pair(db: Database, row: dict) -> None:
    """Store the answer about a pair that stays apart; a pair judged different is not asked again."""

    db[TOPIC_CHECKS].replace_one({"_id": row["_id"]}, {**row, "before": None}, upsert=True)


def joined_fields(keep: Mapping, drop: Mapping) -> dict:
    """Describe the surviving topic by the latest clusters of both.

    When only one of them got a cluster in the latest run, that one is the current state of the story.
    """

    if keep.get("last_run_id") != drop.get("last_run_id"):
        latest = max(keep, drop, key=lambda topic: topic["last_seen_at"])
        return {key: latest.get(key) for key in RUN_FIELDS} | {"confirmed": True}
    ordered = sorted((keep, drop), key=lambda topic: -topic["size"])
    mean = np.average(np.stack([from_binary(bytes(topic["centroid"])) for topic in ordered]), axis=0,
                      weights=[max(topic["size"], 1) for topic in ordered])
    sources = Counter(keep["sources"]) + Counter(drop["sources"])
    return {key: keep.get(key) for key in RUN_FIELDS} | {
        "size": keep["size"] + drop["size"], "sources": dict(sorted(sources.items())), "clusters": keep["clusters"] + drop["clusters"],
        "representative_document_ids": [doc for topic in ordered for doc in topic["representative_document_ids"]],
        "sample_document_ids": [doc for topic in ordered for doc in topic["sample_document_ids"]],
        "centroid": Binary(to_binary(mean / np.linalg.norm(mean))), "confirmed": True, "dropped_cluster": None}


def merge_topics(db: Database, keep: Mapping, drop: Mapping, row: dict) -> None:
    """Merge one topic into another.

    The row is written first with everything needed to take the merge back, so an attempt that stops halfway is
    repaired by the next one.

    Args:
        db: Processor database.
        keep: Surviving topic.
        drop: Topic that disappears into it.
        row: Row of `topic_checks`, without `before`.
    """

    now, run_id, moved_by = row["evaluated_at"], row["run_id"], row["_id"]
    trends = list(db[TRENDS].find({"topic_id": {"$in": [keep["_id"], drop["_id"]]}, "namespace": row["namespace"],
                                   "status": {"$in": sorted(OPEN_STATUSES)}, "merged_into": None}).sort([("started_at", 1), ("_id", 1)]))
    db[TOPIC_CHECKS].replace_one({"_id": moved_by}, {**row, "before": {
        "keep": {key: keep.get(key) for key in (*RUN_FIELDS, "lifecycle_status")}, "lifecycle_status": drop.get("lifecycle_status"), "trends": trends}}, upsert=True)
    for name, scope in ((ASSIGNMENTS, {}), (RUN_DOCUMENTS, {"run_id": run_id})):
        db[name].update_many({**scope, "topic_id": drop["_id"]},
                             {"$set": {"topic_id": keep["_id"], "moved_from": drop["_id"], "moved_by": moved_by}})
    db[ASSIGNMENTS].update_many({"cluster_topic_id": drop["_id"]}, {"$set": {"cluster_topic_id": keep["_id"], "cluster_moved_by": moved_by}})
    db[TOPICS].update_one({"_id": keep["_id"]}, {"$set": {
        **joined_fields(keep, drop),
        # A quiet topic that takes in a current one is current from now on.
        "lifecycle_status": ACTIVE if ACTIVE in (keep.get("lifecycle_status"), drop.get("lifecycle_status")) else keep.get("lifecycle_status"),
        "events": merge_events(keep.get("events") or [], drop.get("events") or [], from_topic=drop["_id"], check_id=moved_by)}})
    db[TOPICS].update_one({"_id": drop["_id"]}, {"$set": {
        "removed": {"reason": row["reason"], "into": keep["_id"], "check_id": moved_by, "run_id": run_id, "at": now}, "lifecycle_status": ARCHIVED}})
    if not trends:
        return
    survivor, *others = trends
    if survivor["topic_id"] != keep["_id"]:
        db[TRENDS].update_one({"_id": survivor["_id"]}, {"$set": {"topic_id": keep["_id"], "moved_from": drop["_id"], "moved_by": moved_by}})
    for trend in others:
        db[TRENDS].update_one({"_id": trend["_id"]}, {"$set": {
            "status": ENDED, "end_reason": TOPIC_MERGED, "ended_at": now, "ended_run_id": run_id, "merged_into": survivor["_id"]}})


def record_widening(db: Database, topic_id: str, check_ids: Sequence[str], *, before: str, after: str) -> None:
    """Give a topic that took others in a wider matter, and remember the old one with every merge that led to it.

    The rows are written first, so an attempt that stops in between is taken back completely.

    Args:
        db: Processor database.
        topic_id: Surviving topic.
        check_ids: Rows of its merges in this run.
        before: Matter until now.
        after: Wider matter.
    """

    db[TOPIC_CHECKS].update_many({"_id": {"$in": list(check_ids)}}, {"$set": {"matter_before": before, "matter_after": after}})
    db[TOPICS].update_one({"_id": topic_id}, {"$set": {"matter": after}})


def different_pairs(db: Database, namespace: str | None, evaluated_at: datetime, prompt_version: str, *, kind: str = PAIR) -> set[frozenset[str]]:
    """Return the pairs the current question already judged different before T; they are never asked again.

    An answer to an earlier wording does not count, so those pairs are asked once more.
    """

    rows = db[TOPIC_CHECKS].find({"namespace": namespace, "kind": kind, "outcome": DIFFERENT, "prompt_version": prompt_version,
                                  "evaluated_at": {"$lt": evaluated_at}},
                                 projection={"topic_id": 1, "other_topic_id": 1})
    return {frozenset((row["topic_id"], row["other_topic_id"])) for row in rows}


def merged_names(db: Database, topic_ids: Sequence[str], evaluated_at: datetime, limit: int) -> dict[str, list[str]]:
    """Return the names of the topics merged into each topic, directly or through another one.

    Read from the merges themselves, so undoing one makes the topic forget the name as well.

    Args:
        db: Processor database.
        topic_ids: Surviving topics.
        evaluated_at: Evaluation time T; replaying a past T must not see later merges.
        limit: Most names per topic; the topics with most posts come first.

    Returns:
        Names per topic ID; topics nothing was merged into are absent.
    """

    owner = {topic_id: topic_id for topic_id in topic_ids}
    found: dict[str, list[Mapping]] = {}
    frontier = list(owner)
    while frontier:
        rows = [row for row in db[TOPICS].find({"removed.into": {"$in": frontier}, "removed.at": {"$lte": evaluated_at}},
                                               projection={"name": 1, "name_override": 1, "size": 1, "removed.into": 1}) if row["_id"] not in owner]
        for row in rows:
            owner[row["_id"]] = owner[row["removed"]["into"]]
            found.setdefault(owner[row["_id"]], []).append(row)
        frontier = [row["_id"] for row in rows]
    names = {}
    for topic_id, rows in found.items():
        ordered = sorted(rows, key=lambda row: (-(row.get("size") or 0), row["_id"]))
        distinct = {name.casefold(): name for name in reversed([row.get("name_override") or row.get("name") or "" for row in ordered]) if name}
        names[topic_id] = list(reversed(distinct.values()))[:limit]
    return names


def runs_seen(db: Database, topic_ids: Sequence[str], evaluated_at: datetime) -> dict[str, int]:
    """Count the runs before T each topic had posts in."""

    rows = db[TOPIC_OBSERVATIONS].aggregate([{"$match": {"topic_id": {"$in": list(topic_ids)}, "observed_at": {"$lt": evaluated_at}}},
                                             {"$group": {"_id": "$topic_id", "runs": {"$sum": 1}}}])
    return {row["_id"]: row["runs"] for row in rows}


def documents_held(db: Database, topic_ids: Sequence[str], run_id: str, since: datetime, evaluated_at: datetime) -> dict[str, set[str]]:
    """Return every document each topic held in this run or in any run since a moment.

    Args:
        db: Processor database.
        topic_ids: Topics.
        run_id: Current run, which has no observations yet.
        since: Earliest evaluation time looked at.
        evaluated_at: Evaluation time T.

    Returns:
        Document IDs per topic ID.
    """

    ids = list(topic_ids)
    runs = db[TOPIC_OBSERVATIONS].distinct("run_id", {"topic_id": {"$in": ids}, "observed_at": {"$gte": since, "$lt": evaluated_at}})
    held: dict[str, set[str]] = {}
    for row in db[RUN_DOCUMENTS].find({"run_id": {"$in": [*runs, run_id]}, "topic_id": {"$in": ids}},
                                      projection={"_id": 0, "topic_id": 1, "document_id": 1}):
        held.setdefault(row["topic_id"], set()).add(row["document_id"])
    return held
