"""MongoDB reads and writes of the Processing stage collections.

Every write uses deterministic IDs so a retried step overwrites its own earlier attempt.
"""

from __future__ import annotations

import hashlib
from collections.abc import Iterable, Mapping, Sequence
from dataclasses import dataclass
from datetime import datetime

from bson.binary import Binary
from pymongo import ASCENDING, IndexModel, ReplaceOne, UpdateOne
from pymongo.collection import Collection
from pymongo.database import Database

from trend_processor.preprocessing.cleaning import EXCLUDING_FLAGS
from trend_processor.processing.embedding import from_binary, to_binary
from trend_processor.steps.batching import chunked
from trend_processor.storage.mongo import DOCUMENTS, OBSERVATIONS

EMBEDDINGS = "document_embeddings"
QUERY_EMBEDDINGS = "query_embeddings"
TOPICS = "topics"
ASSIGNMENTS = "topic_assignments"
TOPIC_OBSERVATIONS = "topic_observations"
TRENDS = "trends"
TREND_OBSERVATIONS = "trend_observations"

LOOKUP_BATCH = 1000


def ensure_processing_indexes(db: Database) -> None:
    """Create lookup indexes of the Processing collections (no-op when present).

    Args:
        db: Processor database.

    Raises:
        pymongo.errors.PyMongoError: Index creation failed.
    """

    db[TOPICS].create_indexes([
        IndexModel([("identity_key", ASCENDING), ("last_seen_at", ASCENDING)], name="identity_recent"),
        IndexModel([("last_evaluated_at", ASCENDING)], name="last_evaluated"),
    ])
    db[ASSIGNMENTS].create_indexes([
        IndexModel([("run_id", ASCENDING), ("topic_id", ASCENDING)], name="run_topic"),
        IndexModel([("topic_id", ASCENDING), ("evaluated_at", ASCENDING)], name="topic_time"),
    ])
    db[TOPIC_OBSERVATIONS].create_indexes([
        IndexModel([("topic_id", ASCENDING), ("observed_at", ASCENDING)], name="topic_time"),
        IndexModel([("run_id", ASCENDING)], name="run"),
    ])
    db[TRENDS].create_indexes([
        IndexModel([("topic_id", ASCENDING), ("status", ASCENDING)], name="topic_status"),
        IndexModel([("status", ASCENDING), ("updated_at", ASCENDING)], name="status_updated"),
    ])
    db[TREND_OBSERVATIONS].create_indexes([
        IndexModel([("trend_id", ASCENDING), ("observed_at", ASCENDING)], name="trend_time"),
    ])


@dataclass(frozen=True)
class EligibleDocument:
    """A document that takes part in Processing at T.

    Attributes:
        id: `item_documents` ID.
        content_item_id: Content item ID.
        source: Platform.
        published_at: Publication time.
        text: Analysis text.
    """

    id: str
    content_item_id: str
    source: str
    published_at: datetime
    text: str


def eligible_documents(db: Database, *, version: str, start: datetime, end: datetime) -> list[EligibleDocument]:
    """Return documents of one version published in `[start, end]` without excluding flags, ordered by ID.

    Args:
        db: Processor database.
        version: Preprocessing version.
        start: Earliest publication time (T - cluster window).
        end: Evaluation time T.

    Returns:
        Eligible documents; older or junk-flagged documents stay stored but are excluded.
    """

    # `$ne: True` keeps documents built before a flag existed eligible for that flag.
    flags = {f"flags.{name}": {"$ne": True} for name in EXCLUDING_FLAGS}
    cursor = db[DOCUMENTS].find(
        {"preprocessing_version": version, **flags, "published_at": {"$gte": start, "$lte": end}},
        projection={"content_item_id": 1, "source": 1, "published_at": 1, "analysis_text": 1},
    ).sort("_id", ASCENDING)
    return [EligibleDocument(row["_id"], row["content_item_id"], row["source"], row["published_at"], row["analysis_text"])
            for row in cursor]


def embedding_id(document_id: str, identity_key: str) -> str:
    """Return the `document_embeddings` ID of a document and encoder identity."""

    return f"{document_id}:{identity_key}"


def text_hash(text: str) -> str:
    """Return the SHA-256 hex digest of an analysis text, stored next to its vector."""

    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def embedded_document_ids(collection: Collection, texts: Mapping[str, str], identity_key: str) -> set[str]:
    """Return the documents whose stored vector of this identity encodes their current text.

    A rebuilt document can change text under the same ID (a transcript arrives, boilerplate
    hashtags change), so a vector is reused only when its stored text hash still matches.

    Args:
        collection: `document_embeddings`.
        texts: Current analysis text per candidate document ID.
        identity_key: Encoder identity key.

    Returns:
        Document IDs with an up-to-date vector.
    """

    found: set[str] = set()
    for chunk in chunked(list(texts), LOOKUP_BATCH):
        ids = [embedding_id(document_id, identity_key) for document_id in chunk]
        for row in collection.find({"_id": {"$in": ids}}, projection={"document_id": 1, "text_sha256": 1}):
            if row.get("text_sha256") == text_hash(texts[row["document_id"]]):
                found.add(row["document_id"])
    return found


def write_embeddings(collection: Collection, rows: Iterable[tuple[str, str, object]], *, identity: dict, identity_key: str,
                     run_id: str, created_at: datetime) -> int:
    """Upsert vectors of one encoder identity.

    Args:
        collection: `document_embeddings`.
        rows: `(document_id, analysis_text, vector)` triples; the text is stored only as a hash.
        identity: Encoder identity fields, stored for provenance.
        identity_key: Encoder identity key.
        run_id: Run that computed the vectors.
        created_at: Write time.

    Returns:
        Number of vectors written.
    """

    operations = [ReplaceOne({"_id": embedding_id(document_id, identity_key)}, {
        "document_id": document_id, "identity_key": identity_key, "identity": identity, "text_sha256": text_hash(text),
        "vector": Binary(to_binary(vector)), "dimension": len(vector), "run_id": run_id, "created_at": created_at,
    }, upsert=True) for document_id, text, vector in rows]
    if not operations:
        return 0
    collection.bulk_write(operations, ordered=False)
    return len(operations)


def load_embeddings(collection: Collection, document_ids: Sequence[str], identity_key: str) -> dict[str, object]:
    """Load stored vectors of one identity.

    Args:
        collection: `document_embeddings`.
        document_ids: Documents to load.
        identity_key: Encoder identity key.

    Returns:
        Vector per document ID; missing documents are absent.
    """

    vectors: dict[str, object] = {}
    for chunk in chunked(document_ids, LOOKUP_BATCH):
        ids = [embedding_id(document_id, identity_key) for document_id in chunk]
        for row in collection.find({"_id": {"$in": ids}}, projection={"document_id": 1, "vector": 1}):
            vectors[row["document_id"]] = from_binary(bytes(row["vector"]))
    return vectors


def query_embedding_id(query: str, identity_key: str) -> str:
    """Return the `query_embeddings` ID of a search query and encoder identity."""

    return f"{text_hash(query)}:{identity_key}"


def stored_queries(collection: Collection, queries: Sequence[str], identity_key: str) -> set[str]:
    """Return the queries that already have a vector of this identity.

    Args:
        collection: `query_embeddings`.
        queries: Candidate queries.
        identity_key: Encoder identity key.

    Returns:
        Queries with a stored vector.
    """

    found: set[str] = set()
    for chunk in chunked(list(queries), LOOKUP_BATCH):
        ids = [query_embedding_id(query, identity_key) for query in chunk]
        for row in collection.find({"_id": {"$in": ids}}, projection={"query": 1}):
            found.add(row["query"])
    return found


def write_query_embeddings(collection: Collection, rows: Iterable[tuple[str, object]], *, identity: dict, identity_key: str,
                           run_id: str, created_at: datetime) -> int:
    """Upsert vectors of search queries, encoded exactly like documents.

    Args:
        collection: `query_embeddings`.
        rows: `(query, vector)` pairs.
        identity: Encoder identity fields, stored for provenance.
        identity_key: Encoder identity key.
        run_id: Run that computed the vectors.
        created_at: Write time.

    Returns:
        Number of vectors written.
    """

    operations = [ReplaceOne({"_id": query_embedding_id(query, identity_key)}, {
        "query": query, "identity_key": identity_key, "identity": identity, "vector": Binary(to_binary(vector)),
        "dimension": len(vector), "run_id": run_id, "created_at": created_at,
    }, upsert=True) for query, vector in rows]
    if not operations:
        return 0
    collection.bulk_write(operations, ordered=False)
    return len(operations)


def load_query_embeddings(collection: Collection, queries: Sequence[str], identity_key: str) -> dict[str, object]:
    """Load stored query vectors of one identity.

    Args:
        collection: `query_embeddings`.
        queries: Queries to load.
        identity_key: Encoder identity key.

    Returns:
        Vector per query; missing queries are absent.
    """

    vectors: dict[str, object] = {}
    for chunk in chunked(list(queries), LOOKUP_BATCH):
        ids = [query_embedding_id(query, identity_key) for query in chunk]
        for row in collection.find({"_id": {"$in": ids}}, projection={"query": 1, "vector": 1}):
            vectors[row["query"]] = from_binary(bytes(row["vector"]))
    return vectors


@dataclass(frozen=True)
class ItemDiscovery:
    """How the observations of one content item were found.

    Attributes:
        seed: Whether any observation came from a seed channel.
        queries: Distinct keyword queries of its expanded-search observations, sorted.
    """

    seed: bool
    queries: tuple[str, ...]


def item_discovery(db: Database, item_ids: Sequence[str]) -> dict[str, ItemDiscovery]:
    """Collect the discovery scope and keyword queries of items from their observations.

    Args:
        db: Processor database.
        item_ids: Content item IDs.

    Returns:
        Discovery per item ID; items without observations are absent.
    """

    found: dict[str, ItemDiscovery] = {}
    for chunk in chunked(list(item_ids), LOOKUP_BATCH):
        pipeline = [
            {"$match": {"content_item_id": {"$in": chunk}}},
            {"$group": {"_id": "$content_item_id",
                        "found": {"$addToSet": {"scope": "$discovery.scope", "query": "$discovery.query"}}}},
        ]
        for row in db[OBSERVATIONS].aggregate(pipeline):
            pairs = row["found"]
            queries = sorted({pair["query"] for pair in pairs if pair.get("scope") == "expanded" and pair.get("query")})
            found[row["_id"]] = ItemDiscovery(any(pair.get("scope") == "seed" for pair in pairs), tuple(queries))
    return found


@dataclass(frozen=True)
class ItemChannel:
    """Channel identity of one content item.

    Attributes:
        channel: `source:author` key from the latest observation, or None when unknown.
        seed: Whether any observation was discovered from seed channels.
    """

    channel: str | None
    seed: bool


def item_channels(db: Database, item_ids: Sequence[str]) -> dict[str, ItemChannel]:
    """Derive the channel and seed flag of items from their observations.

    The author external ID identifies a channel; Threads only reports a username, which is used instead.

    Args:
        db: Processor database.
        item_ids: Content item IDs.

    Returns:
        Channel per item ID.
    """

    channels: dict[str, ItemChannel] = {}
    for chunk in chunked(item_ids, LOOKUP_BATCH):
        pipeline = [
            {"$match": {"content_item_id": {"$in": chunk}}},
            {"$sort": {"collected_at": 1}},
            {"$group": {
                "_id": "$content_item_id",
                "source": {"$last": "$source"},
                "author": {"$last": {"$ifNull": ["$author.external_id", "$author.username"]}},
                "seed": {"$max": {"$eq": ["$discovery.scope", "seed"]}},
            }},
        ]
        for row in db[OBSERVATIONS].aggregate(pipeline):
            channel = f"{row['source']}:{row['author']}" if row.get("author") else None
            channels[row["_id"]] = ItemChannel(channel, bool(row["seed"]))
    return channels


def collection_start(db: Database) -> datetime | None:
    """Return the earliest `collected_at` of any observation, i.e. when collection coverage began.

    Args:
        db: Processor database.

    Returns:
        Earliest collection time, or None without observations.
    """

    rows = list(db[OBSERVATIONS].aggregate([{"$group": {"_id": None, "start": {"$min": "$collected_at"}}}]))
    value = rows[0]["start"] if rows else None
    if isinstance(value, str):
        return datetime.fromisoformat(value.replace("Z", "+00:00"))
    return value
