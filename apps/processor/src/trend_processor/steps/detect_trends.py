"""DETECT_TRENDS: record the 24-hour numbers of every topic and open a trend on the hot ones."""

from __future__ import annotations

import logging
import uuid
from collections import Counter
from collections.abc import Mapping
from datetime import datetime, timezone

from pymongo import ReplaceOne, UpdateOne
from pymongo.database import Database

from trend_processor.config import Settings
from trend_processor.processing.dynamics import (
    DYNAMICS_WINDOW_HOURS,
    Member,
    engagement_summary,
    topic_dynamics,
)
from trend_processor.processing.embedding import identity_of
from trend_processor.processing.engagement import (
    EngagedPost,
    post_scores,
    topic_engagement,
)
from trend_processor.processing.manual import (
    EDIT_FIELDS,
    edited_by_user,
    may_open,
)
from trend_processor.processing.review_rules import cleared
from trend_processor.processing.trend_rules import (
    EMERGING,
    OpenDecision,
    count_window,
    day_window,
    decide_open,
)
from trend_processor.steps.base import StepContext, StepResult
from trend_processor.steps.batching import chunked
from trend_processor.steps.embed_documents import require_embedding
from trend_processor.steps.topic_pairs import close_pairs, live_topics
from trend_processor.steps.trend_inputs import (
    RunPosts,
    load_posts,
    outages,
    trends_open_before,
)
from trend_processor.storage.mongo import OBSERVATIONS, connect
from trend_processor.storage.observations import ItemMetrics, latest_metrics
from trend_processor.storage.processing import (
    LOOKUP_BATCH,
    TOPIC_OBSERVATIONS,
    TOPICS,
    TRENDS,
    item_channels,
)
from trend_processor.worker.schemas import JobInput, ProcessingParameters

logger = logging.getLogger("trend_processor.steps.detect_trends")
TREND_NAMESPACE = uuid.UUID("c1a7f0d4-3b52-4e0e-8c55-91f7b0a6d2e8")


def new_trend_id(run_id: str, topic_id: str) -> str:
    """Return the ID of the trend a run opens on a topic; retrying the run gives the same one."""

    return str(uuid.uuid5(TREND_NAMESPACE, f"{run_id}:{topic_id}"))


class DetectTrendsStep:
    """Write one `topic_observations` row per topic and open trends."""

    def __init__(self, settings: Settings) -> None:
        """Wire the processor settings."""

        self._settings = settings

    def __call__(self, job_input: JobInput, context: StepContext) -> StepResult:
        """Observe every topic that has posts in this run or a trend open, and open trends on the hot ones.

        A topic with an open trend always gets a row, also without posts: a missing row would leave a hole in its chart
        and break the count of quiet runs.

        Args:
            job_input: Evaluation time, parameters and the last successful crawl per source.
            context: Job context.

        Returns:
            Counters of topics observed, trends opened and the first rule that kept each other topic closed; output
            `down_sources` with the reason per source.
        """

        params, evaluated_at, run_id = job_input.parameters, job_input.evaluated_at, context.run_id
        namespace, now = params.topic_namespace, datetime.now(timezone.utc)
        counts: Counter[str] = Counter(dict.fromkeys((
            "topics_observed", "trends_opened", "topics_few_posts", "topics_few_channels", "topics_few_sources", "topics_not_growing",
            "topics_not_passed", "topics_not_compared", "topics_blocked", "topics_with_open_trend", "sources_down"), 0))
        target = self._settings.mongo
        with connect(target) as client:
            db = client[target.database]
            posts = load_posts(db, run_id)
            down = outages(posts, job_input)
            counts["sources_down"] = len(down)
            open_trends = trends_open_before(db, run_id, namespace, evaluated_at)
            topic_ids = sorted({*posts.topics, *open_trends})
            topics = {row["_id"]: row for row in db[TOPICS].find({"_id": {"$in": topic_ids}}, projection={
                "confirmed": 1, "removed": 1, "check": 1, "created_by_run_id": 1, "identity_key": 1, "centroid": 1, **dict.fromkeys(EDIT_FIELDS, 1)})}
            # Without the language model nobody checks topics, and it never checks those a user decided on.
            checking = params.review.check_matter == "on" and params.analysis_mode == "full" and self._settings.llm is not None

            def decide(topic_id: str, *, compared: bool = True) -> OpenDecision:
                """Apply the opening rules to one topic without an open trend."""

                topic = topics.get(topic_id, {})
                return decide_open(posts.topics.get(topic_id, []), posts.everything, evaluated_at, confirmed=bool(topic.get("confirmed")), down=down,
                                   params=params.trend, passed=not checking or edited_by_user(topic) or cleared(topic), compared=compared)

            born = [topic for topic_id, topic in topics.items() if topic.get("created_by_run_id") == run_id and topic_id not in open_trends
                    and not edited_by_user(topic) and may_open(topic, evaluated_at) and decide(topic_id).opens]
            waiting = self._look_alikes(db, born, params, evaluated_at, run_id)
            context.checkpoint()
            metrics = latest_metrics(db[OBSERVATIONS], sorted({row["content_item_id"] for row in posts.items}), evaluated_at)
            engagement = self._engagement(posts, metrics, evaluated_at)
            context.checkpoint()
            observations, trends, opened_ids = [], [], set()
            for topic_id in topic_ids:
                own = posts.topics.get(topic_id, [])
                today, before = count_window(own, evaluated_at), count_window(own, evaluated_at, 1)
                topic, trend = topics.get(topic_id, {}), open_trends.get(topic_id)
                decision: OpenDecision | None = None
                if trend:
                    counts["topics_with_open_trend"] += 1
                elif not may_open(topic, evaluated_at):
                    counts["topics_blocked"] += 1
                else:
                    decision = decide(topic_id, compared=topic_id not in waiting)
                    counts["trends_opened" if decision.opens else f"topics_{decision.reason}"] += 1
                opened = decision is not None and decision.opens
                trend_id = trend["_id"] if trend else new_trend_id(run_id, topic_id) if opened else None
                numbers = {"posts_24h": today.posts, "previous_posts_24h": before.posts, "channels_24h": today.channels,
                           "sources_24h": dict(today.sources)}
                state = {"trend_status": EMERGING, "low_streak": 0, "peak_posts": today.posts, "peak_at": evaluated_at} if opened else {
                    "trend_status": None, "low_streak": None, "peak_posts": None, "peak_at": None}
                observations.append(ReplaceOne({"_id": f"{run_id}:{topic_id}"}, {
                    "run_id": run_id, "topic_id": topic_id, "namespace": namespace, "observed_at": evaluated_at, **numbers,
                    "engagement_24h": engagement.get(topic_id, {"score": None, "posts": 0}), "posts": len(own),
                    "sources": dict(sorted(Counter(post.source for post in own).items())), "down_sources": down,
                    "trend_id": trend_id, **state, "end_reason": None,
                    "opening": None if decision is None else {"opens": opened, "reason": decision.reason, "threshold": decision.threshold,
                                                             "growth": decision.growth}}, upsert=True))
                if opened:
                    opened_ids.add(trend_id)
                    trends.append(UpdateOne({"_id": trend_id}, {
                        "$set": {**numbers, "status": EMERGING, "peak_posts": today.posts, "peak_at": evaluated_at, "low_streak": 0,
                                 "open_reason": decision.reason, "open_threshold": decision.threshold, "ended_at": None, "end_reason": None,
                                 "ended_run_id": None, "last_run_id": run_id, "observed_at": evaluated_at, "updated_at": now},
                        "$setOnInsert": {"topic_id": topic_id, "namespace": namespace, "started_at": evaluated_at,
                                         "created_by_run_id": run_id}}, upsert=True))
                    logger.info("trend opened", extra={"run_id": run_id, "step": "DETECT_TRENDS", "topic_id": topic_id, "trend_id": trend_id,
                                                       "reason": decision.reason, **numbers})
            counts["topics_observed"] = len(observations)
            # An earlier attempt of this run may have seen other topics or opened other trends.
            db[TOPIC_OBSERVATIONS].delete_many({"run_id": run_id, "topic_id": {"$nin": topic_ids}})
            db[TRENDS].delete_many({"created_by_run_id": run_id, "_id": {"$nin": sorted(opened_ids)}})
            for collection, operations in ((TOPIC_OBSERVATIONS, observations), (TRENDS, trends)):
                for chunk in chunked(operations, LOOKUP_BATCH):
                    db[collection].bulk_write(chunk, ordered=False)
            context.checkpoint()
            self._describe_spread(db, posts.rows, metrics, evaluated_at)
        logger.info("trends detected", extra={"run_id": run_id, "step": "DETECT_TRENDS", "counts": dict(counts), "down_sources": down})
        return StepResult(dict(counts), {"down_sources": down})

    def _look_alikes(self, db: Database, born: list[dict], params: ProcessingParameters, evaluated_at: datetime, run_id: str) -> set[str]:
        """Return the new topics that look like an older one, by the same signals REVIEW_TOPICS picks its pairs with.

        REVIEW_TOPICS runs before new topics have an identity, so it compares them one run later. Opening a trend at once
        would show the same story twice until then. When nothing compares topics, waiting would not settle anything.

        Args:
            db: Processor database.
            born: Topics created in this run that would open a trend.
            params: Processing parameters.
            evaluated_at: Evaluation time T.
            run_id: Current run.

        Returns:
            IDs of the topics that wait for the comparison.
        """

        if not born or params.review.merge_duplicates != "on" or params.analysis_mode == "none" or self._settings.llm is None:
            return set()
        new = {topic["_id"] for topic in born}
        encoder = identity_of(require_embedding(self._settings, params))
        pairs = close_pairs(db, [*live_topics(db, evaluated_at, run_id, params), *born], encoder.key, params, evaluated_at, run_id)
        return {pair.drop for pair in pairs if pair.drop in new and pair.keep not in new}

    @staticmethod
    def _engagement(posts: RunPosts, metrics: Mapping[str, ItemMetrics], evaluated_at: datetime) -> dict[str, dict]:
        """Score the engagement of the posts each topic published in the last 24 hours, for ranking only.

        Args:
            posts: Posts of the run; a topic's posts are compared with all of them, not only with those of topics.
            metrics: Numbers known at the evaluation time per content item.
            evaluated_at: Evaluation time T.

        Returns:
            Average score and number of scored posts per topic ID.
        """

        scores = post_scores(EngagedPost(row["content_item_id"], row["source"], row["published_at"], found.read_at, found.interactions)
                             for row in posts.items if (found := metrics.get(row["content_item_id"])) and found.read_at is not None)
        start, end = day_window(evaluated_at)
        result = {}
        for topic_id, own in posts.rows.items():
            found = topic_engagement((row["content_item_id"] for row in own if start < row["published_at"] <= end), scores)
            result[topic_id] = {"score": found.score, "posts": found.posts}
        return result

    @staticmethod
    def _describe_spread(db: Database, rows: Mapping[str, list[dict]], metrics: Mapping[str, ItemMetrics], evaluated_at: datetime) -> None:
        """Store engagement and spread numbers on the topics of this run, for display only."""

        channels = item_channels(db, sorted({row["content_item_id"] for own in rows.values() for row in own}))
        operations = []
        for topic_id, own in rows.items():
            members = []
            for row in own:
                found = metrics.get(row["content_item_id"])
                members.append(Member(row["published_at"], row["source"], row.get("channel"), found.interactions if found else None,
                                      row["document_id"], found.views if found else None))
            seeds = {row["channel"] for row in own if row.get("channel") and (known := channels.get(row["content_item_id"])) and known.seed}
            operations.append(UpdateOne({"_id": topic_id}, {"$set": {
                "engagement": engagement_summary(members), "dynamics": topic_dynamics(members, seeds, evaluated_at, DYNAMICS_WINDOW_HOURS)}}))
        for chunk in chunked(operations, LOOKUP_BATCH):
            db[TOPICS].bulk_write(chunk, ordered=False)
