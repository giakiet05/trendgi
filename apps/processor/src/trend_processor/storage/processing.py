"""MongoDB reads and writes of the Processing stage collections.

Every write uses deterministic IDs so a retried step overwrites its own earlier attempt.
"""

from __future__ import annotations

import hashlib
import uuid
from collections.abc import Iterable, Mapping, Sequence
from dataclasses import dataclass
from datetime import datetime

from bson.binary import Binary
from pymongo import ASCENDING, IndexModel, ReplaceOne, UpdateOne
from pymongo.collection import Collection
from pymongo.database import Database
from pymongo.errors import DuplicateKeyError

from trend_processor.preprocessing.cleaning import EXCLUDING_FLAGS
from trend_processor.processing.embedding import from_binary, to_binary
from trend_processor.processing.keywords import keyword_tokens_version
from trend_processor.steps.batching import chunked
from trend_processor.storage.mongo import DOCUMENTS, OBSERVATIONS

EMBEDDINGS = "document_embeddings"
# Texts a non-default compose recipe produced, keyed by SHA-256, with their keyword tokens (ADR-0035).
COMPOSED_TEXTS = "composed_texts"
QUERY_EMBEDDINGS = "query_embeddings"
TOPICS = "topics"
ASSIGNMENTS = "topic_assignments"
TOPIC_OBSERVATIONS = "topic_observations"
# One record per LLM analysis of a topic; `topics.analysis` keeps only the latest (plan v0.7, T4).
TOPIC_ANALYSES = "topic_analyses"
# LLM answers keyed by analyzer identity + evidence hash; survives analytics resets (plan v0.7, S2).
LLM_ANALYSIS_CACHE = "llm_analysis_cache"
TRENDS = "trends"
TREND_OBSERVATIONS = "trend_observations"
# One record per LLM analysis of a trend; `trends.analysis` keeps only the latest (ADR-0027).
TREND_ANALYSES = "trend_analyses"
RUN_DOCUMENTS = "run_documents"
RUN_CLUSTERS = "run_clusters"
RUN_CLUSTER_MAPS = "run_cluster_maps"
KEYWORD_PROPOSALS = "keyword_proposals"
# Owned by the server; the processor only reads it to skip queries that are already crawled.
SCRAPER_KEYWORDS = "scraper_keywords"
# Owned by the server; the processor reads renewal thresholds when re-proposing expired keywords.
KEYWORD_POLICY = "keyword_policy"
DEFAULT_RENEWAL_MIN_NATURAL_ITEMS = 3
PROPOSAL_NAMESPACE = uuid.uuid5(uuid.NAMESPACE_URL, "urn:trend-processor:keyword-proposal")

LOOKUP_BATCH = 1000
OFF_QUERY = "off_query"


def ensure_processing_indexes(db: Database) -> None:
    """Create lookup indexes of the Processing collections (no-op when present).

    Args:
        db: Processor database.

    Raises:
        pymongo.errors.PyMongoError: Index creation failed.
    """

    db[RUN_CLUSTER_MAPS].create_indexes([IndexModel([("run_id", ASCENDING)], name="run", unique=True)])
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
    db[TOPIC_ANALYSES].create_indexes([
        IndexModel([("topic_id", ASCENDING), ("evaluated_at", ASCENDING)], name="topic_time"),
        IndexModel([("run_id", ASCENDING)], name="run"),
    ])
    db[TRENDS].create_indexes([
        IndexModel([("topic_id", ASCENDING), ("status", ASCENDING)], name="topic_status"),
        IndexModel([("status", ASCENDING), ("updated_at", ASCENDING)], name="status_updated"),
    ])
    db[TREND_OBSERVATIONS].create_indexes([
        IndexModel([("trend_id", ASCENDING), ("observed_at", ASCENDING)], name="trend_time"),
    ])
    db[TREND_ANALYSES].create_indexes([
        IndexModel([("trend_id", ASCENDING), ("evaluated_at", ASCENDING)], name="trend_time"),
        IndexModel([("run_id", ASCENDING)], name="run"),
    ])
    db[RUN_DOCUMENTS].create_indexes([
        IndexModel([("run_id", ASCENDING), ("excluded_reason", ASCENDING)], name="run_excluded"),
    ])
    db[RUN_CLUSTERS].create_indexes([IndexModel([("run_id", ASCENDING), ("label", ASCENDING)], name="run_label")])
    # Unique on the query, whatever the status: a rejected query is never proposed again.
    db[KEYWORD_PROPOSALS].create_indexes([
        IndexModel([("query", ASCENDING)], name="query_unique", unique=True),
        IndexModel([("status", ASCENDING), ("created_at", ASCENDING)], name="status_created"),
    ])


def proposal_id(query: str) -> str:
    """Return the deterministic proposal ID of a normalized query.

    Args:
        query: Normalized search query.

    Returns:
        UUIDv5 string, so a retried step targets the same document.
    """

    return str(uuid.uuid5(PROPOSAL_NAMESPACE, query))


def renewal_min_natural_items(db: Database, *, default: int = DEFAULT_RENEWAL_MIN_NATURAL_ITEMS) -> int:
    """Read the minimum seed/RSS items needed to propose renewing an expired keyword from `keyword_policy`.

    Args:
        db: Processor database (shared with the server).
        default: Fallback threshold when the policy document or field is absent.

    Returns:
        Non-negative threshold of organic items required for keyword renewal.
    """

    doc = db[KEYWORD_POLICY].find_one({"_id": "current"}, projection={"renewal_min_natural_items": 1})
    value = (doc or {}).get("renewal_min_natural_items")
    if isinstance(value, int) and value >= 0:
        return value
    return default


def count_natural_items(db: Database, topic_id: str, run_id: str) -> int:
    """Count topic members discovered organically from seed channels or RSS (not keyword search).

    Args:
        db: Processor database.
        topic_id: Topic to inspect.
        run_id: Run whose topic assignments define the current window.

    Returns:
        Count of distinct content items with at least one `seed` discovery observation.
    """

    rows = list(db[ASSIGNMENTS].find({"run_id": run_id, "topic_id": topic_id}, projection={"content_item_id": 1}))
    item_ids = sorted({row["content_item_id"] for row in rows})
    if not item_ids:
        return 0
    return sum(1 for info in item_discovery(db, item_ids).values() if info.seed)


def propose_keywords(db: Database, *, topic_id: str, topic_name: str | None, coherence: str, queries: Sequence[str],
                     run_id: str, namespace: str | None, created_at: datetime,
                     natural_items_count: int | None = None,
                     min_natural_items: int = DEFAULT_RENEWAL_MIN_NATURAL_ITEMS) -> int:
    """Insert PENDING keyword proposals or re-open live APPROVED ones whose keywords expired (plan v0.9 3.13).

    Active keywords and manually disabled (`MANUAL`) keywords are never proposed. Expired/archived keywords
    are proposed as renewals only on live runs when the topic still has at least `min_natural_items` organic
    seed/RSS items, preventing keyword-only feedback loops. Rejected and already-pending/expired proposals
    are never overwritten.

    Args:
        db: Processor database (shared with the server).
        topic_id: Topic the queries describe.
        topic_name: LLM name of the topic.
        coherence: Coherence level of the topic.
        queries: Normalized search queries.
        run_id: Run that produced them.
        namespace: Topic namespace of the run; a backtest series stores its own, live data stores None. Only live
            proposals can be approved or renewed (ADR-0038).
        created_at: Creation time.
        natural_items_count: Organic seed/RSS items in the topic for this run; stored on the proposal and checked
            against `min_natural_items` for renewals.
        min_natural_items: Minimum organic items required to propose renewing an expired keyword.

    Returns:
        Number of proposals inserted or re-opened for renewal.

    Raises:
        pymongo.errors.PyMongoError: A read or write failed.
    """

    if not queries:
        return 0
    rows = list(db[SCRAPER_KEYWORDS].find(
        {"query": {"$in": list(queries)}},
        projection={"query": 1, "is_active": 1, "disabled_reason": 1},
    ))
    blocked: set[str] = set()
    seen_in_keywords: set[str] = set()
    for row in rows:
        q = row["query"]
        seen_in_keywords.add(q)
        if row.get("is_active", True) or row.get("disabled_reason") == "MANUAL":
            blocked.add(q)
    expired_queries = seen_in_keywords - blocked
    created = 0
    for query in queries:
        if query in blocked:
            continue
        pid = proposal_id(query)
        is_renewal = query in expired_queries
        if is_renewal:
            if namespace is not None:
                continue
            if natural_items_count is None or natural_items_count < min_natural_items:
                continue
            reopened = db[KEYWORD_PROPOSALS].update_one(
                {"_id": pid, "status": "APPROVED"},
                {
                    "$set": {
                        "status": "PENDING", "topic_id": topic_id, "topic_name": topic_name, "coherence": coherence,
                        "created_by_run_id": run_id, "namespace": None, "created_at": created_at,
                        "is_renewal": True, "natural_items_count": natural_items_count,
                    },
                    "$unset": {"decided_at": "", "expired_reason": "", "restored_at": "", "review": "", "keywords": ""},
                    "$inc": {"revision": 1},
                },
            )
            if reopened.modified_count:
                created += 1
                continue
        document = {"topic_id": topic_id, "query": query, "status": "PENDING", "topic_name": topic_name, "coherence": coherence,
                    "created_by_run_id": run_id, "namespace": namespace, "created_at": created_at, "revision": 0,
                    "is_renewal": is_renewal}
        if natural_items_count is not None:
            document["natural_items_count"] = natural_items_count
        try:
            result = db[KEYWORD_PROPOSALS].update_one({"_id": pid}, {"$setOnInsert": document}, upsert=True)
        except DuplicateKeyError:
            # A concurrent writer inserted the same query between the match and the insert; it already exists.
            continue
        created += result.upserted_id is not None
    return created


@dataclass(frozen=True)
class EligibleDocument:
    """A document that takes part in Processing at T.

    Attributes:
        id: `item_documents` ID.
        content_item_id: Content item ID.
        source: Platform.
        published_at: Publication time.
        text: Analysis text.
        keyword_tokens: Keyword tokens stored by BUILD_DOCUMENTS in the current `keyword_tokens_version`,
            None when missing or stale (they are then segmented again).
    """

    id: str
    content_item_id: str
    source: str
    published_at: datetime
    text: str
    keyword_tokens: str | None = None


def population_filter(db: Database, *, version: str, start: datetime, end: datetime,
                      sources: Sequence[str] | None, seed_only: bool) -> tuple[dict, dict[str, int]]:
    """Build document filters and exclusion counters for a retrospective corpus population.

    Args:
        db: Processor database.
        version: Preprocessing version.
        start: Start of the publication window.
        end: Evaluation time bounding publication dates; discovery uses all stored evidence.
        sources: Allowed platforms, or None for all.
        seed_only: Require at least one seed observation; mixed discovery remains eligible.

    Returns:
        Additional document query and sequential source/discovery exclusion counts.
    """

    counts = {"documents_excluded_source": 0, "documents_excluded_discovery": 0}
    if sources is None and not seed_only:
        return {}, counts
    window = {"preprocessing_version": version, "published_at": {"$gte": start, "$lte": end}}
    selected = {} if sources is None else {"source": {"$in": list(sources)}}
    before = db[DOCUMENTS].count_documents(window)
    after_sources = db[DOCUMENTS].count_documents({**window, **selected}) if sources is not None else before
    counts["documents_excluded_source"] = before - after_sources
    if seed_only:
        observed = {"discovery.scope": "seed", **selected}
        rows = db[OBSERVATIONS].aggregate([
            {"$match": observed},
            {"$group": {"_id": "$content_item_id"}},
        ])
        selected["content_item_id"] = {"$in": [row["_id"] for row in rows]}
        counts["documents_excluded_discovery"] = after_sources - db[DOCUMENTS].count_documents({**window, **selected})
    return selected, counts


def eligible_documents(db: Database, *, version: str, start: datetime, end: datetime,
                       population: dict | None = None) -> list[EligibleDocument]:
    """Return documents of one version published in `[start, end]` without excluding flags, ordered by ID.

    Args:
        db: Processor database.
        version: Preprocessing version.
        start: Earliest publication time (T - cluster window).
        end: Evaluation time T.
        population: Additional source and discovery population query, or None for all.

    Returns:
        Eligible documents; older or junk-flagged documents stay stored but are excluded.
    """

    # `$ne: True` keeps documents built before a flag existed eligible for that flag.
    flags = {f"flags.{name}": {"$ne": True} for name in EXCLUDING_FLAGS}
    cursor = db[DOCUMENTS].find(
        {"preprocessing_version": version, **flags, "published_at": {"$gte": start, "$lte": end}, **(population or {})},
        projection={"content_item_id": 1, "source": 1, "published_at": 1, "analysis_text": 1},
    ).sort("_id", ASCENDING)
    return [EligibleDocument(row["_id"], row["content_item_id"], row["source"], row["published_at"], row["analysis_text"])
            for row in cursor]


def excluded_flag_counts(db: Database, *, version: str, start: datetime, end: datetime,
                         population: dict | None = None) -> dict[str, int]:
    """Count documents of the window that each excluding flag removes (a document can carry several flags).

    Args:
        db: Processor database.
        version: Preprocessing version.
        start: Earliest publication time (T - cluster window).
        end: Evaluation time T.
        population: Additional source and discovery population query, or None for all.

    Returns:
        Count per flag name, including zeros.
    """

    group = {"_id": None, **{name: {"$sum": {"$cond": [{"$eq": [f"$flags.{name}", True]}, 1, 0]}} for name in EXCLUDING_FLAGS}}
    rows = list(db[DOCUMENTS].aggregate([
        {"$match": {"preprocessing_version": version, "published_at": {"$gte": start, "$lte": end}, **(population or {})}},
        {"$group": group},
    ]))
    return {name: int(rows[0][name]) if rows else 0 for name in EXCLUDING_FLAGS}


def write_run_documents(collection: Collection, documents: Sequence[EligibleDocument], *, run_id: str,
                        evaluated_at: datetime, composed: bool = False) -> int:
    """Replace the frozen document selection of one run.

    Args:
        collection: `run_documents`.
        documents: Eligible documents at T, ordered by ID.
        run_id: Run that owns the selection.
        evaluated_at: Evaluation time T.

    Returns:
        Number of rows written.
    """

    collection.delete_many({"run_id": run_id})
    rows = [{"_id": f"{run_id}:{document.id}", "run_id": run_id, "document_id": document.id,
             "content_item_id": document.content_item_id, "source": document.source, "published_at": document.published_at,
             "evaluated_at": evaluated_at, "excluded_reason": None, "query_relevance": None, "cluster_label": None,
             **({"text_sha256": text_hash(document.text)} if composed else {})}
            for document in documents]
    for chunk in chunked(rows, LOOKUP_BATCH):
        collection.insert_many(chunk, ordered=False)
    return len(rows)


def selected_documents(db: Database, run_id: str, *, kept_only: bool = False, with_text: bool = True) -> list[EligibleDocument]:
    """Return the documents SELECT_DOCUMENTS froze for a run, ordered by document ID.

    Args:
        db: Processor database.
        run_id: Run.
        kept_only: Only documents no filter excluded.
        with_text: Load the current analysis text from `item_documents` (empty string otherwise), with its
            keyword tokens when they match `keyword_tokens_version`.

    Returns:
        Selected documents.
    """

    query: dict = {"run_id": run_id}
    if kept_only:
        query["excluded_reason"] = None
    rows = list(db[RUN_DOCUMENTS].find(query, projection={"document_id": 1, "content_item_id": 1, "source": 1, "published_at": 1,
                                                         "text_sha256": 1})
                .sort("document_id", ASCENDING))
    texts: dict[str, str] = {}
    tokens: dict[str, str] = {}
    if with_text:
        version = keyword_tokens_version()
        # Runs of a non-default compose recipe point at their own texts (ADR-0035).
        hashes = {row["document_id"]: row["text_sha256"] for row in rows if row.get("text_sha256")}
        by_digest: dict[str, list[str]] = {}
        for document_id, digest in hashes.items():
            by_digest.setdefault(digest, []).append(document_id)
        for chunk in chunked(sorted(by_digest), LOOKUP_BATCH):
            for row in db[COMPOSED_TEXTS].find({"_id": {"$in": chunk}}, projection={"text": 1, "keyword_tokens": 1, "keyword_version": 1}):
                for document_id in by_digest[row["_id"]]:
                    texts[document_id] = row["text"]
                    if row.get("keyword_version") == version and row.get("keyword_tokens") is not None:
                        tokens[document_id] = row["keyword_tokens"]
        for chunk in chunked([row["document_id"] for row in rows if row["document_id"] not in hashes], LOOKUP_BATCH):
            for row in db[DOCUMENTS].find({"_id": {"$in": chunk}},
                                          projection={"analysis_text": 1, "keyword_tokens": 1, "keyword_version": 1}):
                texts[row["_id"]] = row["analysis_text"]
                if row.get("keyword_version") == version and row.get("keyword_tokens") is not None:
                    tokens[row["_id"]] = row["keyword_tokens"]
    return [EligibleDocument(row["document_id"], row["content_item_id"], row["source"], row["published_at"],
                             texts.get(row["document_id"], ""), tokens.get(row["document_id"])) for row in rows]


def mark_query_relevance(collection: Collection, run_id: str, scores: Mapping[str, float], off: Iterable[str]) -> None:
    """Store query relevance scores and off-query exclusions of one run, replacing an earlier attempt.

    Args:
        collection: `run_documents`.
        run_id: Run.
        scores: Centered query cosine per scored document ID (documents without a query are absent).
        off: Document IDs the gate excludes.
    """

    collection.update_many({"run_id": run_id}, {"$set": {"excluded_reason": None, "query_relevance": None}})
    excluded = set(off)
    operations = [UpdateOne({"_id": f"{run_id}:{document_id}"}, {"$set": {
        "query_relevance": round(float(score), 6), "excluded_reason": OFF_QUERY if document_id in excluded else None}})
        for document_id, score in scores.items()]
    for chunk in chunked(operations, LOOKUP_BATCH):
        collection.bulk_write(chunk, ordered=False)


def write_run_clusters(db: Database, run_id: str, rows: Sequence[dict], labels: Mapping[str, int]) -> None:
    """Replace the clusters of one run and the cluster label of each clustered document.

    Args:
        db: Processor database.
        run_id: Run.
        rows: Cluster documents (without `_id`/`run_id`), one per label.
        labels: Cluster label per clustered document ID; -1 marks an outlier.
    """

    db[RUN_CLUSTERS].delete_many({"run_id": run_id})
    if rows:
        db[RUN_CLUSTERS].insert_many([{"_id": f"{run_id}:{row['label']}", "run_id": run_id, **row} for row in rows], ordered=False)
    db[RUN_DOCUMENTS].update_many({"run_id": run_id}, {"$set": {"cluster_label": None}})
    operations = [UpdateOne({"_id": f"{run_id}:{document_id}"}, {"$set": {"cluster_label": label}})
                  for document_id, label in labels.items()]
    for chunk in chunked(operations, LOOKUP_BATCH):
        db[RUN_DOCUMENTS].bulk_write(chunk, ordered=False)


def run_clusters(db: Database, run_id: str) -> list[dict]:
    """Return the clusters of one run ordered by label, with their member document IDs.

    Args:
        db: Processor database.
        run_id: Run.

    Returns:
        Cluster documents, each with `members` (document IDs ordered by ID).
    """

    members: dict[int, list[str]] = {}
    for row in db[RUN_DOCUMENTS].find({"run_id": run_id, "cluster_label": {"$gte": 0}},
                                      projection={"document_id": 1, "cluster_label": 1}).sort("document_id", ASCENDING):
        members.setdefault(row["cluster_label"], []).append(row["document_id"])
    clusters = list(db[RUN_CLUSTERS].find({"run_id": run_id}).sort("label", ASCENDING))
    return [{**row, "members": members.get(row["label"], [])} for row in clusters]


def vector_key(identity_key: str, recipe: str | None) -> str:
    """Return the key document vectors are stored under for an encoder and a compose recipe.

    The default recipe keeps the bare encoder key, so vectors stored before recipes existed stay valid; any
    other recipe gets its own slot, so runs of different recipes never overwrite each other's vectors (ADR-0035).

    Args:
        identity_key: Encoder identity key.
        recipe: Compose recipe name of the run; None means the default.

    Returns:
        Storage key of the vectors.
    """

    from trend_contracts.compose_recipes import load_recipes

    name = recipe or load_recipes().default
    return identity_key if name == load_recipes().default else f"{identity_key}+{name}"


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


def population_collection_start(db: Database, *, sources: Sequence[str] | None, seed_only: bool) -> datetime | None:
    """Return earliest valid observation of the filtered sources/discovery in the stored corpus.

    Args:
        db: Processor database.
        sources: Allowed platforms, or None for all; history outside the cluster window counts.
        seed_only: Count only seed evidence when seed discovery defines the population.

    Returns:
        Earliest qualifying observation, or None when coverage is unavailable.
    """

    match = {} if sources is None else {"source": {"$in": list(sources)}}
    if seed_only:
        match["discovery.scope"] = "seed"
    rows = list(db[OBSERVATIONS].aggregate([
        {"$match": match},
        {"$set": {"_observed_at": {"$convert": {"input": "$collected_at", "to": "date", "onError": None, "onNull": None}}}},
        {"$match": {"_observed_at": {"$ne": None}}},
        {"$group": {"_id": None, "start": {"$min": "$_observed_at"}}},
    ]))
    return rows[0]["start"] if rows else None


def write_run_cluster_map(db: Database, artifact: dict) -> None:
    """Replace a display artifact idempotently by run ID.

    Args:
        db: Processor database.
        artifact: Complete map with `_id` equal to `run_id`.

    Raises:
        pymongo.errors.PyMongoError: The write could not be completed.
    """
    db[RUN_CLUSTER_MAPS].replace_one({"_id": artifact["run_id"]}, artifact, upsert=True)
