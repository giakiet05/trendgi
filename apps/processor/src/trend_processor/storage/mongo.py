"""Create MongoDB clients and the indexes processor collections rely on."""

from __future__ import annotations

from pymongo import ASCENDING, DESCENDING, IndexModel, MongoClient
from pymongo.database import Database

from trend_processor.config import MongoTarget

OBSERVATIONS = "item_observations"
ITEMS = "content_items"
DOCUMENTS = "item_documents"
RUNS = "processing_runs"


def connect(target: MongoTarget) -> MongoClient:
    """Open a timezone-aware MongoDB client.

    Args:
        target: Connection details.

    Returns:
        Client; callers must close it.
    """

    return MongoClient(target.uri, tz_aware=True, appname="trend-processor", serverSelectionTimeoutMS=target.timeout_ms)


def ensure_indexes(db: Database) -> None:
    """Create idempotency, lookup and lock indexes (no-op when they already exist).

    Args:
        db: Processor database.

    Raises:
        pymongo.errors.PyMongoError: Index creation failed.
    """

    db[OBSERVATIONS].create_indexes([
        IndexModel([("kafka.topic", ASCENDING), ("kafka.partition", ASCENDING), ("kafka.offset", ASCENDING)],
                   unique=True, name="uq_kafka_coordinates"),
        IndexModel([("content_item_id", ASCENDING), ("collected_at", ASCENDING)], name="item_history"),
    ])
    db[ITEMS].create_indexes([
        IndexModel([("source", ASCENDING), ("external_id", ASCENDING)], unique=True, name="uq_source_external_id"),
        IndexModel([("last_seen_at", ASCENDING), ("source", ASCENDING)], name="last_seen_window"),
    ])
    db[DOCUMENTS].create_indexes([
        IndexModel([("content_item_id", ASCENDING), ("preprocessing_version", ASCENDING)], unique=True, name="uq_item_version"),
        IndexModel([("preprocessing_version", ASCENDING), ("published_at", ASCENDING)], name="version_window"),
    ])
    db[RUNS].create_indexes([
        # At most one run may hold `active: true`; this is the module-wide execution lock.
        IndexModel([("active", ASCENDING)], unique=True, partialFilterExpression={"active": True}, name="uq_active_run"),
        IndexModel([("kind", ASCENDING), ("status", ASCENDING), ("finished_at", DESCENDING)], name="kind_status_finished"),
    ])
