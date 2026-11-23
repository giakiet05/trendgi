"""EVALUATE_TRENDS: observe every topic at T, detect unusual attention, then create or advance its trend episode.

Trend detection (seasonal baseline + Poisson z-score, `processing/detection.py`) alone decides whether
a new episode opens; the v0.2 topic status and lifecycle signals are still computed and stored, and
drive the transitions of episodes that are already open.
"""

from __future__ import annotations

import logging
import uuid
from collections import Counter, defaultdict
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone

from pymongo import ReplaceOne, UpdateOne
from pymongo.database import Database

from trend_processor.config import Settings
from trend_processor.processing.baseline_bertrend import classify_signals
from trend_processor.processing.detection import TRUE, detect_windows, window_totals
from trend_processor.processing.lifecycle import (
    CLOSED_TREND_STATUSES,
    OPEN_TREND_STATUSES,
    evaluate_topic,
    inactive_streak_after,
    next_trend_status,
)
from trend_processor.processing.signals import (
    Member,
    TopicSignals,
    compute_signals,
    window_index,
)
from trend_processor.steps.base import StepContext, StepResult
from trend_processor.storage.mongo import connect
from trend_processor.storage.processing import (
    ASSIGNMENTS,
    RUN_DOCUMENTS,
    TOPIC_OBSERVATIONS,
    TOPICS,
    TREND_OBSERVATIONS,
    TRENDS,
    collection_start,
    item_channels,
)
from trend_processor.worker.schemas import JobInput, ProcessingParameters

logger = logging.getLogger("trend_processor.steps.evaluate_trends")
OBSERVATION_NAMESPACE = uuid.UUID("0f9a7d42-6c1b-4f3e-8a55-3d2c1b0e9f74")
EVIDENCE_DOCUMENTS = 10


def observation_id(run_id: str, subject_id: str) -> str:
    """Return the deterministic ID of an observation or trend created by a run."""

    return str(uuid.uuid5(OBSERVATION_NAMESPACE, f"{run_id}:{subject_id}"))


@dataclass(frozen=True)
class TrendState:
    """A trend as it was before this run.

    Attributes:
        id: Trend ID.
        topic_id: Topic ID.
        status: Status before this run.
        inactive_streak: Inactive streak before this run.
    """

    id: str
    topic_id: str
    status: str
    inactive_streak: int


def trends_before_run(db: Database, run_id: str) -> tuple[dict[str, TrendState], set[str]]:
    """Return open trends per topic and topics with closed trends, as they were before this run.

    A retried step sees the same state: trends created by this run are ignored and trends it
    already advanced expose their `*_before` fields.

    Args:
        db: Processor database.
        run_id: Current run.

    Returns:
        Open trend per topic ID, and topic IDs that had an ended or dismissed trend.
    """

    open_by_topic: dict[str, TrendState] = {}
    closed_topics: set[str] = set()
    query = {"$or": [{"status": {"$in": sorted(OPEN_TREND_STATUSES | CLOSED_TREND_STATUSES)}}, {"last_run_id": run_id}]}
    for row in db[TRENDS].find(query, projection={"topic_id": 1, "status": 1, "status_before": 1, "inactive_streak": 1,
                                                  "inactive_streak_before": 1, "last_run_id": 1, "created_by_run_id": 1}):
        if row.get("created_by_run_id") == run_id:
            continue
        mine = row.get("last_run_id") == run_id
        status = row["status_before"] if mine else row["status"]
        streak = row["inactive_streak_before"] if mine else row.get("inactive_streak", 0)
        if status in OPEN_TREND_STATUSES:
            open_by_topic[row["topic_id"]] = TrendState(row["_id"], row["topic_id"], status, streak)
        elif status in CLOSED_TREND_STATUSES:
            closed_topics.add(row["topic_id"])
    return open_by_topic, closed_topics


def previous_directions(db: Database, topic_ids: list[str], evaluated_at: datetime, limit: int) -> dict[str, list[str]]:
    """Return directions of the latest earlier observations per topic, newest first.

    Args:
        db: Processor database.
        topic_ids: Topics.
        evaluated_at: Evaluation time T; only earlier observations count.
        limit: Maximum directions per topic.

    Returns:
        Directions per topic ID.
    """

    pipeline = [
        {"$match": {"topic_id": {"$in": topic_ids}, "observed_at": {"$lt": evaluated_at}}},
        {"$sort": {"observed_at": -1}},
        {"$group": {"_id": "$topic_id", "directions": {"$push": "$direction"}}},
        {"$project": {"directions": {"$slice": ["$directions", limit]}}},
    ]
    return {row["_id"]: row["directions"] for row in db[TOPIC_OBSERVATIONS].aggregate(pipeline)} if topic_ids else {}


def window_series(members: list[Member], evaluated_at: datetime, params: ProcessingParameters) -> list[int]:
    """Count members per window over the whole cluster window, oldest first (BERTrend baseline input)."""

    window = timedelta(hours=params.trend_window_hours)
    total = max(1, params.cluster_window_hours // params.trend_window_hours)
    counts = [0] * total
    for member in members:
        index = window_index(member.published_at, evaluated_at, window)
        if index is not None and index < total:
            counts[index] += 1
    return counts[::-1]


def _signals_fields(signals: TopicSignals) -> dict:
    """Map signals onto stored observation fields."""

    return {
        "direction": signals.direction, "items": signals.items, "previous_items": signals.previous_items,
        "baseline": signals.baseline, "channels": signals.channels, "outside_channels": signals.outside_channels,
        "unknown_channel_items": signals.unknown_channel_items,
        "outside_seed_ratio": signals.outside_channels / signals.channels if signals.channels else None,
        "sources": signals.sources, "platforms": len(signals.sources), "window_counts": signals.window_counts,
    }


class EvaluateTrendsStep:
    """Write TopicObservation and TrendObservation records and advance trend lifecycles."""

    def __init__(self, settings: Settings) -> None:
        """Wire dependencies.

        Args:
            settings: Processor settings.
        """

        self._settings = settings

    def __call__(self, job_input: JobInput, context: StepContext) -> StepResult:
        """Evaluate topics clustered in this run plus topics with an open trend.

        Args:
            job_input: Evaluation time and parameters.
            context: Job context.

        Returns:
            Counters per topic status and trend status, plus created trends.
        """

        params, evaluated_at, run_id = job_input.parameters, job_input.evaluated_at, context.run_id
        target = self._settings.mongo
        with connect(target) as client:
            db = client[target.database]
            members, channels = self._members(db, run_id)
            seed_channels = {channel.channel for channel in channels.values() if channel.seed and channel.channel}
            coverage_start = params.coverage_start or collection_start(db) or evaluated_at
            open_trends, closed_topics = trends_before_run(db, run_id)
            topic_ids = sorted(set(members) | set(open_trends))
            names = {row["_id"]: row for row in db[TOPICS].find({"_id": {"$in": topic_ids}},
                                                                projection={"name": 1, "representative_document_ids": 1,
                                                                            "sample_document_ids": 1, "analysis.flagged": 1, "analysis.scope": 1})}
            totals = self._totals(db, run_id, evaluated_at, params)
            history = previous_directions(db, topic_ids, evaluated_at, params.lifecycle.stable_observations - 1)
            context.checkpoint()
            baseline = classify_signals({topic_id: window_series(members.get(topic_id, []), evaluated_at, params)
                                         for topic_id in topic_ids})
            now = datetime.now(timezone.utc)
            topic_ops, trend_ops, trend_observation_ops, topic_updates = [], [], [], []
            counts: Counter[str] = Counter()
            for topic_id in topic_ids:
                signals = compute_signals(members.get(topic_id, []), evaluated_at=evaluated_at, params=params,
                                          coverage_start=coverage_start, seed_channels=seed_channels)
                evaluation = evaluate_topic(signals, params.lifecycle, history.get(topic_id, []))
                counts[f"topics_{evaluation.status.lower()}"] += 1
                analysis = names.get(topic_id, {}).get("analysis") or {}
                detection = detect_windows(members.get(topic_id, []), evaluated_at=evaluated_at,
                                           trend_window_hours=params.trend_window_hours, params=params.detection,
                                           totals=totals, flagged=analysis.get("flagged"), scope=analysis.get("scope"))
                counts[f"detections_{detection.decision.lower()}"] += 1
                state = open_trends.get(topic_id)
                streak = inactive_streak_after(state.inactive_streak if state else 0, signals)
                status, reasons = next_trend_status(state.status if state else None, evaluation, inactive_streak=streak,
                                                    params=params.lifecycle, opens=detection.decision == TRUE)
                trend_id = None
                if status is not None:
                    created = state is None
                    trend_id = observation_id(run_id, f"trend:{topic_id}") if created else state.id
                    if created and topic_id in closed_topics:
                        reasons = [*reasons, "REVIVED"]
                    counts["trends_created"] += created
                    counts[f"trends_{status.lower()}"] += 1
                    topic = names.get(topic_id, {})
                    evidence = list(dict.fromkeys(topic.get("representative_document_ids", []) + topic.get("sample_document_ids", [])))
                    trend_set = {"title": topic.get("name", topic_id), "status": status, "inactive_streak": streak,
                                 "updated_at": evaluated_at, "last_run_id": run_id, "last_observed_at": evaluated_at,
                                 "z": detection.z, "evidence_document_ids": evidence[:EVIDENCE_DOCUMENTS], "written_at": now}
                    if created:
                        trend_ops.append(UpdateOne({"_id": trend_id}, {"$set": {**trend_set, "status_before": None, "inactive_streak_before": 0},
                                                                        "$setOnInsert": {"topic_id": topic_id, "created_at": evaluated_at,
                                                                                         "created_by_run_id": run_id, "analysis": None}}, upsert=True))
                    else:
                        trend_ops.append(UpdateOne({"_id": trend_id}, {"$set": {**trend_set, "status_before": state.status,
                                                                                 "inactive_streak_before": state.inactive_streak}}))
                    trend_observation_ops.append(ReplaceOne({"_id": observation_id(run_id, trend_id)}, {
                        "trend_id": trend_id, "topic_id": topic_id, "run_id": run_id, "observed_at": evaluated_at, "status": status,
                        "detection": detection.to_document(), "items": signals.items, "sources": signals.sources,
                        "reasons": reasons + signals.reasons, "written_at": now}, upsert=True))
                topic_ops.append(ReplaceOne({"_id": observation_id(run_id, topic_id)}, {
                    "topic_id": topic_id, "run_id": run_id, "observed_at": evaluated_at, "status": evaluation.status,
                    "conditions": evaluation.conditions, "reasons": evaluation.reasons, **_signals_fields(signals),
                    "coverage_start": coverage_start, "trend_id": trend_id, "detection": detection.to_document(),
                    "evaluation": {"bertrend": baseline.get(topic_id)}, "written_at": now}, upsert=True))
                topic_updates.append(UpdateOne({"_id": topic_id}, {"$set": {"last_evaluated_at": evaluated_at, "last_status": evaluation.status}}))
            context.checkpoint()
            for collection, operations in ((TOPIC_OBSERVATIONS, topic_ops), (TRENDS, trend_ops),
                                           (TREND_OBSERVATIONS, trend_observation_ops), (TOPICS, topic_updates)):
                if operations:
                    db[collection].bulk_write(operations, ordered=False)
            archived = db[TRENDS].update_many(
                {"status": {"$in": sorted(CLOSED_TREND_STATUSES)},
                 "updated_at": {"$lt": evaluated_at - timedelta(hours=params.max_item_age_hours)}},
                {"$set": {"status": "ARCHIVED", "archived_at": evaluated_at}}).modified_count
        result = {"topics_evaluated": len(topic_ids), "trends_archived": archived, **dict(sorted(counts.items()))}
        logger.info("trends evaluated", extra={"run_id": run_id, "step": "EVALUATE_TRENDS", "counts": result})
        return StepResult(result, {"coverage_start": coverage_start.isoformat()})

    @staticmethod
    def _totals(db: Database, run_id: str, evaluated_at: datetime, params: ProcessingParameters) -> dict[int, list[int]]:
        """Documents selected at T per detection window and seasonal baseline window (collection volume for "share" mode)."""

        published = [row["published_at"] for row in db[RUN_DOCUMENTS].find({"run_id": run_id}, projection={"published_at": 1})]
        published = [moment if moment.tzinfo else moment.replace(tzinfo=timezone.utc) for moment in published]
        return {hours: window_totals(published, evaluated_at, hours, params.detection.baseline_days)
                for hours in params.detection.windows_hours or (params.trend_window_hours,)}

    @staticmethod
    def _members(db: Database, run_id: str) -> tuple[dict[str, list[Member]], dict]:
        """Load this run's assignments as members per topic with their channels."""

        rows = list(db[ASSIGNMENTS].find({"run_id": run_id}, projection={"topic_id": 1, "content_item_id": 1, "source": 1, "published_at": 1}))
        channels = item_channels(db, sorted({row["content_item_id"] for row in rows}))
        members: dict[str, list[Member]] = defaultdict(list)
        for row in rows:
            channel = channels.get(row["content_item_id"])
            members[row["topic_id"]].append(Member(row["published_at"], row["source"], channel.channel if channel else None))
        return dict(members), channels
