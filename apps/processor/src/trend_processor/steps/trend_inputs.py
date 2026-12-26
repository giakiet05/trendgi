"""What DETECT_TRENDS and UPDATE_TRENDS both read: the posts of the run, source outages and the trends open before it."""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass
from datetime import datetime

from pymongo.database import Database

from trend_processor.processing.manual import USER
from trend_processor.processing.trend_rules import OPEN_STATUSES, Post, down_sources
from trend_processor.storage.processing import RUN_DOCUMENTS, TRENDS
from trend_processor.worker.schemas import JobInput


@dataclass(frozen=True)
class RunPosts:
    """Posts of one run.

    Attributes:
        rows: `run_documents` rows with a topic, per topic ID.
        topics: The same posts reduced to what the trend rules count.
        everything: Every post of the run, with or without a topic.
        items: The `run_documents` rows of those same posts.
    """

    rows: Mapping[str, list[dict]]
    topics: Mapping[str, list[Post]]
    everything: list[Post]
    items: list[dict]


def load_posts(db: Database, run_id: str) -> RunPosts:
    """Load the posts SELECT_DOCUMENTS froze for a run with the topics MATCH_TOPICS gave them."""

    rows: dict[str, list[dict]] = {}
    topics: dict[str, list[Post]] = {}
    everything, items = [], []
    for row in db[RUN_DOCUMENTS].find({"run_id": run_id}, projection={
            "document_id": 1, "content_item_id": 1, "source": 1, "channel": 1, "published_at": 1, "topic_id": 1, "assigned_by": 1}).sort("_id", 1):
        post = Post(row["source"], row.get("channel"), row["published_at"])
        everything.append(post)
        items.append(row)
        if row.get("topic_id"):
            rows.setdefault(row["topic_id"], []).append(row)
            topics.setdefault(row["topic_id"], []).append(post)
    return RunPosts(rows, topics, everything, items)


def outages(posts: RunPosts, job_input: JobInput) -> dict[str, str]:
    """Return the reason per source that is down at T; both steps get the same answer from the same input."""

    return down_sources(posts.everything, job_input.source_last_success, job_input.evaluated_at, job_input.parameters.trend)


def trends_open_before(db: Database, run_id: str, namespace: str | None, evaluated_at: datetime) -> dict[str, dict]:
    """Return the trend each topic had open when the run started.

    Trends the run opened itself are ignored and a trend it ended counts as open, so a retried step decides from the
    same state as its first attempt. A trend a user dismissed is final, and so is one REVIEW_TOPICS merged into another.

    Args:
        db: Processor database.
        run_id: Current run.
        namespace: Topic namespace; None for live data.
        evaluated_at: Evaluation time T; replaying a past T must not see later trends.

    Returns:
        Trend document per topic ID.
    """

    query = {"namespace": namespace, "started_at": {"$lt": evaluated_at}, "created_by_run_id": {"$ne": run_id}, "dismissed_by": {"$ne": USER},
             "merged_into": None, "$or": [{"status": {"$in": sorted(OPEN_STATUSES)}}, {"ended_run_id": run_id}]}
    return {row["topic_id"]: row for row in db[TRENDS].find(query).sort("started_at", 1)}
