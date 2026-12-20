"""Create MongoDB clients and the indexes processor collections rely on."""

from __future__ import annotations

from pymongo import ASCENDING, DESCENDING, IndexModel, MongoClient
from pymongo.database import Database

from trend_processor.config import MongoTarget

OBSERVATIONS = "item_observations"
ITEMS = "content_items"
DOCUMENTS = "item_documents"
COMMENTS = "item_comments"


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

    # Drop the legacy unique Kafka-coordinate index so rebuilding a Kafka broker (resetting offsets
    # to 0) cannot collide with existing observations; `_id` (`event_id`) enforces deduplication.
    existing_obs_indexes = db[OBSERVATIONS].index_information()
    if existing_obs_indexes.get("uq_kafka_coordinates", {}).get("unique"):
        db[OBSERVATIONS].drop_index("uq_kafka_coordinates")

    db[OBSERVATIONS].create_indexes([
        IndexModel([("kafka.topic", ASCENDING), ("kafka.partition", ASCENDING), ("kafka.offset", ASCENDING)],
                   name="kafka_coordinates"),
        IndexModel([("content_item_id", ASCENDING), ("collected_at", ASCENDING)], name="item_history"),
        # Channel lookups of BUILD_DOCUMENTS (channel_signatures): without them every batch of channels scanned
        # the whole collection, which took about 4 minutes on 67k observations (plan v0.6, S5).
        IndexModel([("source", ASCENDING), ("author.external_id", ASCENDING)], name="channel_external_id"),
        IndexModel([("source", ASCENDING), ("author.username", ASCENDING)], name="channel_username"),
        # The server's keyword expiry sweep counts items one keyword's crawl pulled in (ADR-0033).
        IndexModel([("source", ASCENDING), ("discovery.query", ASCENDING), ("collected_at", ASCENDING)], name="keyword_crawls"),
    ])
    db[ITEMS].create_indexes([
        IndexModel([("source", ASCENDING), ("external_id", ASCENDING)], unique=True, name="uq_source_external_id"),
        IndexModel([("last_seen_at", ASCENDING), ("source", ASCENDING)], name="last_seen_window"),
    ])
    db[DOCUMENTS].create_indexes([
        IndexModel([("content_item_id", ASCENDING), ("preprocessing_version", ASCENDING)], unique=True, name="uq_item_version"),
        IndexModel([("preprocessing_version", ASCENDING), ("published_at", ASCENDING)], name="version_window"),
        # Matches the Backend document list order, so deep pages avoid in-memory sorts.
        IndexModel([("collected_at", DESCENDING), ("_id", ASCENDING)], name="collected_desc"),
    ])
    db[COMMENTS].create_indexes([
        IndexModel([("source", ASCENDING), ("observed_at", DESCENDING)], name="source_observed_desc"),
        IndexModel([("status", ASCENDING), ("observed_at", DESCENDING)], name="status_observed_desc"),
    ])
