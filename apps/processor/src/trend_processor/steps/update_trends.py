"""UPDATE_TRENDS: move every trend that was open before the run: rising, falling or ended."""

from __future__ import annotations

import logging
from collections import Counter
from datetime import datetime, timezone

from pymongo import UpdateOne
from pymongo.database import Database

from trend_processor.config import Settings
from trend_processor.processing.trend_rules import (
    EMERGING,
    ENDED,
    RISING,
    TOPIC_HIDDEN,
    TOPIC_REMOVED,
    TrendState,
    count_window,
    follow_trend,
)
from trend_processor.steps.base import StepContext, StepResult
from trend_processor.steps.batching import chunked
from trend_processor.steps.trend_inputs import load_posts, outages, trends_open_before
from trend_processor.storage.mongo import connect
from trend_processor.storage.processing import (
    LOOKUP_BATCH,
    TOPIC_OBSERVATIONS,
    TOPICS,
    TRENDS,
)
from trend_processor.worker.schemas import JobInput

logger = logging.getLogger("trend_processor.steps.update_trends")


def state_before(db: Database, trend: dict, evaluated_at: datetime) -> TrendState:
    """Return the state of a trend after the last run before T.

    The state comes from the trend's observations rather than from the trend itself, because an earlier attempt of the
    current run may already have moved the trend.

    Args:
        db: Processor database.
        trend: Trend document.
        evaluated_at: Evaluation time T.

    Returns:
        The state; a fresh one for a trend without any earlier observation.
    """

    # By trend, not by topic: a merge moves an open trend to another topic, and its history stays under the old one.
    query = {"trend_id": trend["_id"], "observed_at": {"$lt": evaluated_at}, "trend_status": {"$ne": None}}
    row = db[TOPIC_OBSERVATIONS].find_one(query, sort=[("observed_at", -1)])
    if row is None:
        return TrendState(EMERGING, 0, 0, trend["started_at"])
    runs = db[TOPIC_OBSERVATIONS].count_documents(query)
    # An ended row here means a user reopened the trend later: it continues as a quiet one, not as a dead one.
    return TrendState(RISING if row["trend_status"] == ENDED else row["trend_status"], 0 if row["trend_status"] == ENDED else row["low_streak"],
                      row["peak_posts"], row["peak_at"], runs=runs)


class UpdateTrendsStep:
    """Advance open trends and complete this run's observations with their state."""

    def __init__(self, settings: Settings) -> None:
        """Wire the processor settings."""

        self._settings = settings

    def __call__(self, job_input: JobInput, context: StepContext) -> StepResult:
        """Update every trend that was open before this run; trends opened by DETECT_TRENDS stay as they are.

        Args:
            job_input: Evaluation time, parameters and the last successful crawl per source.
            context: Job context.

        Returns:
            Counters of trends followed, emerging, rising, falling and ended by reason.
        """

        params, evaluated_at, run_id = job_input.parameters, job_input.evaluated_at, context.run_id
        now = datetime.now(timezone.utc)
        counts: Counter[str] = Counter(dict.fromkeys((
            "trends_updated", "trends_emerging", "trends_rising", "trends_falling", "trends_ended", "trends_ended_cooled_down", "trends_ended_topic_hidden",
            "trends_ended_topic_removed"), 0))
        target = self._settings.mongo
        with connect(target) as client:
            db = client[target.database]
            posts = load_posts(db, run_id)
            down = outages(posts, job_input)
            open_trends = trends_open_before(db, run_id, params.topic_namespace, evaluated_at)
            closed = {row["_id"]: TOPIC_HIDDEN if row.get("hidden") else TOPIC_REMOVED for row in db[TOPICS].find(
                {"_id": {"$in": sorted(open_trends)}, "$or": [{"hidden": {"$nin": [None, False]}}, {"removed": {"$ne": None}}]},
                projection={"hidden": 1})}
            context.checkpoint()
            observations, trends = [], []
            for topic_id, trend in sorted(open_trends.items()):
                own = posts.topics.get(topic_id, [])
                state = follow_trend(state_before(db, trend, evaluated_at), own, evaluated_at, closed_by=closed.get(topic_id), down=down,
                                     params=params.trend)
                today, before = count_window(own, evaluated_at), count_window(own, evaluated_at, 1)
                observations.append(UpdateOne({"_id": f"{run_id}:{topic_id}"}, {"$set": {
                    "trend_id": trend["_id"], "trend_status": state.status, "low_streak": state.low_streak, "peak_posts": state.peak_posts,
                    "peak_at": state.peak_at, "end_reason": state.end_reason}}))
                ended = state.status == ENDED
                trends.append(UpdateOne({"_id": trend["_id"]}, {"$set": {
                    "status": state.status, "low_streak": state.low_streak, "peak_posts": state.peak_posts, "peak_at": state.peak_at,
                    "posts_24h": today.posts, "previous_posts_24h": before.posts, "channels_24h": today.channels,
                    "sources_24h": dict(today.sources), "ended_at": evaluated_at if ended else None, "end_reason": state.end_reason,
                    "ended_run_id": run_id if ended else None, "last_run_id": run_id, "observed_at": evaluated_at, "updated_at": now}}))
                counts["trends_updated"] += 1
                counts[f"trends_{state.status.lower()}"] += 1
                if ended:
                    counts[f"trends_ended_{state.end_reason.lower()}"] += 1
                    logger.info("trend ended", extra={"run_id": run_id, "step": "UPDATE_TRENDS", "topic_id": topic_id, "trend_id": trend["_id"],
                                                      "reason": state.end_reason, "posts_24h": today.posts})
            for collection, operations in ((TOPIC_OBSERVATIONS, observations), (TRENDS, trends)):
                for chunk in chunked(operations, LOOKUP_BATCH):
                    db[collection].bulk_write(chunk, ordered=False)
        logger.info("trends updated", extra={"run_id": run_id, "step": "UPDATE_TRENDS", "counts": dict(counts)})
        return StepResult(dict(counts), {"down_sources": down})
