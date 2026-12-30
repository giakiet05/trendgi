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
        # The newest posts of a channel for BUILD_DOCUMENTS (channel_signatures), found without opening an observation:
        # reading whole channels took hundreds of thousands of them per run (plan v0.9.31).
        *(IndexModel([("source", ASCENDING), (field, ASCENDING), ("collected_at", DESCENDING), ("content_item_id", ASCENDING), ("_id", ASCENDING)],
                     name=name) for field, name in (("author.external_id", "channel_id_newest"), ("author.username", "channel_username_newest"))),
        # The server's keyword expiry sweep counts items one keyword's crawl pulled in (ADR-0033).
        IndexModel([("source", ASCENDING), ("discovery.query", ASCENDING), ("collected_at", ASCENDING)], name="keyword_crawls"),
    ])
    for replaced in ("channel_external_id", "channel_username"):
        # The two indexes above start with the same fields.
        if replaced in existing_obs_indexes:
            db[OBSERVATIONS].drop_index(replaced)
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
