"""MATCH_TOPICS: turn the clusters of a run into long-lived topics with stable IDs."""

from __future__ import annotations

import logging
from collections import Counter, defaultdict
from datetime import datetime, timedelta, timezone

import numpy as np
from bson.binary import Binary
from pymongo import InsertOne, UpdateOne
from pymongo.database import Database

from trend_processor.config import Settings
from trend_processor.processing.clustering import group_keywords, normalize
from trend_processor.processing.embedding import from_binary, identity_of, to_binary
from trend_processor.processing.matching import (
    CandidateTopic,
    Match,
    absorbed_topics,
    centred,
    guard_merged_clusters,
    match_by_shared_items,
    match_clusters,
    top_term_weights,
)
from trend_processor.processing.topic_status import ACTIVE, DORMANT, status_filters
from trend_processor.steps.base import StepContext, StepResult
from trend_processor.steps.batching import chunked
from trend_processor.steps.embed_documents import require_embedding
from trend_processor.steps.evaluate_trends import trends_before_run
from trend_processor.storage.mongo import ITEMS, connect
from trend_processor.storage.processing import (
    ASSIGNMENTS,
    EMBEDDINGS,
    RUN_CLUSTERS,
    TOPICS,
    EligibleDocument,
    load_embeddings,
    run_clusters,
    selected_documents,
    vector_key,
)
from trend_processor.worker.schemas import JobInput, ProcessingParameters

logger = logging.getLogger("trend_processor.steps.match_topics")
TOPIC_NAME_KEYWORDS = 3
# Evidence kept on a topic that only holds items handed back by the merge guard this run.
GUARD_REPRESENTATIVES = 3
GUARD_SAMPLES = 20


def candidate_topics(db: Database, *, identity_key: str, evaluated_at: datetime, run_id: str,
                     params: ProcessingParameters) -> list[CandidateTopic]:
    """Return topics of the same embedding space seen within the item-age limit, as they were before this run.

    Topics created by this run are excluded and topics already updated by it expose their previous
    centroid and member run, so a retried step reproduces the same matching. Topics created after T
    are excluded so a replay of a past T (lab series, backfill) cannot match topics from its future,
    and only topics of the run's `topic_namespace` take part (None: topics without a namespace).

    Args:
        db: Processor database.
        identity_key: Encoder identity key; vectors of other encoders are not comparable.
        evaluated_at: Evaluation time T.
        run_id: Current run.
        params: Run parameters.

    Returns:
        Candidate topics ordered by ID.
    """

    since = evaluated_at - timedelta(hours=params.max_item_age_hours)
    query = {"identity_key": identity_key, "last_seen_at": {"$gte": since}, "created_at": {"$lte": evaluated_at},
             "created_by_run_id": {"$ne": run_id}, "namespace": params.topic_namespace}
    cursor = db[TOPICS].find(query, projection={"centroid": 1, "centroid_before": 1, "last_run_id": 1,
                                                "previous_run_id": 1}).sort("_id", 1)
    candidates = []
    for row in cursor:
        updated_by_this_run = row.get("last_run_id") == run_id
        stored = row["centroid_before"] if updated_by_this_run else row["centroid"]
        member_run_id = row.get("previous_run_id") if updated_by_this_run else row.get("last_run_id")
        candidates.append(CandidateTopic(row["_id"], from_binary(bytes(stored)), member_run_id))
    return candidates


def topic_members(db: Database, candidates: list[CandidateTopic]) -> dict[str, set[str]]:
    """Return the content item IDs of each candidate topic at its latest appearance before this run.

    Args:
        db: Processor database.
        candidates: Candidate topics with their member runs.

    Returns:
        Content item IDs per topic ID; topics without a member run are absent.
    """

    run_of = {candidate.id: candidate.member_run_id for candidate in candidates if candidate.member_run_id}
    members: dict[str, set[str]] = {}
    if not run_of:
        return members
    cursor = db[ASSIGNMENTS].find({"run_id": {"$in": sorted(set(run_of.values()))}, "topic_id": {"$in": sorted(run_of)}},
                                  projection={"_id": 0, "run_id": 1, "topic_id": 1, "content_item_id": 1})
    for row in cursor:
        if run_of.get(row["topic_id"]) == row["run_id"]:
            members.setdefault(row["topic_id"], set()).add(row["content_item_id"])
    return members


def topic_anchors(db: Database, candidates: list[CandidateTopic]) -> dict[str, set[str]]:
    """Return the anchor content items of each candidate topic: the representative and sample documents of the
    clusters it took at its latest appearance before this run (the evidence its name and analysis came from).

    Read from `run_clusters` of the member run rather than `topics`, which a retried MATCH_TOPICS already
    overwrote with this run's evidence, so a retry matches the same way.

    Args:
        db: Processor database.
        candidates: Candidate topics with their member runs.

    Returns:
        Anchor content item IDs per topic ID; topics without stored evidence are absent.
    """

    run_of = {candidate.id: candidate.member_run_id for candidate in candidates if candidate.member_run_id}
    if not run_of:
        return {}
    evidence: dict[str, set[str]] = defaultdict(set)
    for row in db[RUN_CLUSTERS].find({"run_id": {"$in": sorted(set(run_of.values()))}},
                                     projection={"run_id": 1, "representative_document_ids": 1, "sample_document_ids": 1}):
        evidence[row["run_id"]].update(row.get("representative_document_ids") or [], row.get("sample_document_ids") or [])
    if not evidence:
        return {}
    anchors: dict[str, set[str]] = {}
    for run_id, documents in evidence.items():
        cursor = db[ASSIGNMENTS].find({"run_id": run_id, "document_id": {"$in": sorted(documents)}},
                                      projection={"_id": 0, "topic_id": 1, "content_item_id": 1})
        for row in cursor:
            if run_of.get(row["topic_id"]) == run_id:
                anchors.setdefault(row["topic_id"], set()).add(row["content_item_id"])
    return anchors


def mark_absorbed(db: Database, candidates: list[CandidateTopic], clusters: list[dict], *, run_id: str,
                  evaluated_at: datetime) -> dict[str, tuple[str, float]]:
    """Mark candidate topics whose story this run's assignments moved into another topic as absorbed (DORMANT).

    Runs after this run's assignments are written, so it reads them back; the candidates' own members come from
    their member runs, so a retry marks the same topics. Only display state changes (`lifecycle_status`,
    `absorbed_into`); matching, assignments and trends are untouched, and continuing the topic later clears it.

    Args:
        db: Processor database.
        candidates: Candidate topics of this run, with their centroids before this run.
        clusters: Run clusters, whose mean centroid centres the similarity check.
        run_id: Current run.
        evaluated_at: Evaluation time T.

    Returns:
        `(absorbing topic ID, share)` per topic marked absorbed by this run.
    """

    item_topic = {row["content_item_id"]: row["topic_id"] for row in db[ASSIGNMENTS].find(
        {"run_id": run_id}, projection={"_id": 0, "content_item_id": 1, "topic_id": 1})}
    now_centroids = {row["_id"]: from_binary(bytes(row["centroid"])) for row in db[TOPICS].find(
        {"last_run_id": run_id}, projection={"centroid": 1}) if row.get("centroid")}
    seen = set(item_topic.values()) | set(now_centroids)
    if not clusters or not candidates:
        return {}
    mean = np.mean(np.stack([from_binary(bytes(cluster["centroid"])) for cluster in clusters]), axis=0)
    before = {candidate.id: candidate.centroid for candidate in candidates}

    def cosine(topic_id: str, holder: str) -> float | None:
        if topic_id not in before or holder not in now_centroids:
            return None
        return float(centred(before[topic_id], mean) @ centred(now_centroids[holder], mean))

    marked: dict[str, tuple[str, float]] = {}
    for topic_id, (holder, share) in absorbed_topics(topic_members(db, candidates), item_topic, seen, cosine=cosine).items():
        # Only topics still shown as ACTIVE (or absorbed by an earlier attempt of this run): an older DORMANT or
        # ARCHIVED topic whose items drifted elsewhere long ago is no duplicate and keeps its status.
        result = db[TOPICS].update_one(
            {"_id": topic_id, "last_run_id": {"$ne": run_id},
             "$or": [{"lifecycle_status": {"$in": [ACTIVE, None]}}, {"absorbed_into.run_id": run_id}]},
            {"$set": {"lifecycle_status": DORMANT,
                      "absorbed_into": {"topic_id": holder, "run_id": run_id, "share": share, "evaluated_at": evaluated_at}}})
        if not result.matched_count:
            continue
        marked[topic_id] = (holder, share)
        logger.info("topic absorbed by another topic", extra={"run_id": run_id, "step": "MATCH_TOPICS", "topic_id": topic_id,
                                                              "absorbed_into": holder, "share": share})
    return marked


def match_run(db: Database, clusters: list[dict], documents: list[EligibleDocument], candidates: list[CandidateTopic],
              params: ProcessingParameters, run_id: str) -> list[Match]:
    """Match this run's clusters to candidate topics with the run's `topic_match_mode`.

    Args:
        db: Processor database (read for previous members in shared_items mode).
        clusters: Run clusters with `centroid` and `members` (document IDs).
        documents: Kept documents of the run, to map documents to content items.
        candidates: Candidate topics.
        params: Run parameters.
        run_id: Current run.

    Returns:
        One match per cluster, ordered by label.
    """

    if params.topic_match_mode == "shared_items":
        item_of = {document.id: document.content_item_id for document in documents}
        cluster_items = {cluster["label"]: {item_of[document_id] for document_id in cluster["members"] if document_id in item_of}
                         for cluster in clusters}
        cluster_lex = None
        if params.topic_join_min_lex_cos:
            tokens_of = {document.id: document.keyword_tokens for document in documents}
            cluster_lex = {cluster["label"]: top_term_weights([tokens_of.get(doc_id) for doc_id in cluster["members"]])
                           for cluster in clusters}
        # An item listed by several topics counts for the one that held it most recently (run IDs are UUIDv7), so
        # matching no longer depends on random topic IDs (plan v0.7 section 3.11, lab match-v07-owner).
        recency = {candidate.id: candidate.member_run_id for candidate in candidates if candidate.member_run_id}
        return match_by_shared_items(cluster_items, topic_members(db, candidates), recency=recency,
                                     min_overlap=params.topic_match_min_overlap, run_id=run_id,
                                     min_topic_share=params.topic_match_min_topic_share,
                                     join_min_overlap=params.topic_join_min_overlap or None,
                                     join_min_cos=params.topic_join_min_cos,
                                     join_min_lex_cos=params.topic_join_min_lex_cos,
                                     centroids={cluster["label"]: from_binary(bytes(cluster["centroid"])) for cluster in clusters},
                                     cluster_lex=cluster_lex, anchors=topic_anchors(db, candidates))
    return match_clusters({cluster["label"]: from_binary(bytes(cluster["centroid"])) for cluster in clusters}, candidates,
                          threshold=params.topic_match_threshold, run_id=run_id)


def guard_run(db: Database, clusters: list[dict], documents: list[EligibleDocument], candidates: list[CandidateTopic],
              matches: list[Match], params: ProcessingParameters, run_id: str) -> dict[int, dict[str, str]]:
    """Apply the merge guard (`topic_guard_min_items`, `topic_guard_trend_min_items`; shared_items only) to this run's matches.

    Args:
        db: Processor database (read for previous members and, with the trend rule, open trends).
        clusters: Run clusters with `members` (document IDs).
        documents: Kept documents of the run.
        candidates: Candidate topics.
        matches: Matching decisions, one per cluster.
        params: Run parameters.
        run_id: Current run; open trends are read as they were before it.

    Returns:
        Topic per handed-back content item, per guarded cluster label; empty when the guard is off.
    """

    if params.topic_match_mode != "shared_items" or (params.topic_guard_min_items <= 0 and params.topic_guard_trend_min_items <= 0):
        return {}
    trending: set[str] = set()
    if params.topic_guard_trend_min_items > 0:
        # Trends this run has not evaluated yet, or their state before it on a retry (plan v0.9 section 3.5).
        open_by_topic, _closed, _ended = trends_before_run(db, run_id, params.topic_namespace)
        trending = set(open_by_topic)
    item_of = {document.id: document.content_item_id for document in documents}
    cluster_items = {cluster["label"]: {item_of[document_id] for document_id in cluster["members"] if document_id in item_of}
                     for cluster in clusters}
    # Run IDs are UUIDv7, so the member run ID orders topics by their latest appearance.
    recency = {candidate.id: candidate.member_run_id for candidate in candidates if candidate.member_run_id}
    return guard_merged_clusters(cluster_items, topic_members(db, candidates), {match.label: match.topic_id for match in matches},
                                 recency=recency, min_items=params.topic_guard_min_items,
                                 min_share=params.topic_guard_min_share, trending=trending,
                                 trend_min_items=params.topic_guard_trend_min_items)


def guard_evidence(clusters: list[dict], documents: list[EligibleDocument], assigned: dict[str, str]) -> dict[str, dict]:
    """Recount size, sources and evidence of every topic of a run from its final members.

    Used only when the merge guard moved items: a cluster's counts and evidence then no longer belong to
    one topic. Evidence keeps the clusters' order and falls back to the first members by document ID.

    Args:
        clusters: Run clusters.
        documents: Kept documents of the run.
        assigned: Final topic per document ID.

    Returns:
        Topic fields `size`, `sources`, `representative_document_ids` and `sample_document_ids` per topic ID.
    """

    source_of = {document.id: document.source for document in documents}
    members: dict[str, list[str]] = defaultdict(list)
    for document_id in sorted(assigned):
        members[assigned[document_id]].append(document_id)
    evidence = [doc for cluster in clusters for doc in cluster["representative_document_ids"]]
    samples = [doc for cluster in clusters for doc in cluster["sample_document_ids"]]
    fields = {}
    for topic_id, own in members.items():
        sources: dict[str, int] = defaultdict(int)
        for document_id in own:
            sources[source_of.get(document_id, "unknown")] += 1
        fields[topic_id] = {
            "size": len(own), "sources": dict(sorted(sources.items())),
            "representative_document_ids": [doc for doc in evidence if assigned.get(doc) == topic_id] or own[:GUARD_REPRESENTATIVES],
            "sample_document_ids": [doc for doc in samples if assigned.get(doc) == topic_id] or own[:GUARD_SAMPLES],
        }
    return fields


def guard_descriptions(clusters: list[dict], documents: list[EligibleDocument], assigned: dict[str, str],
                       guarded: dict[int, dict[str, str]], embeddings: dict[str, np.ndarray]) -> dict[str, dict]:
    """Recompute name, keywords and centroid of every topic that holds items of a guarded cluster.

    A guarded cluster's keywords and centroid describe the merged topics together (ADR-0026: the
    labour topic carried "lào, quốc hội lào" with no Laos item left). Keywords are c-TF-IDF over the
    whole run with each guarded cluster split by final topic, and other clusters and the outliers as
    their own groups; the centroid is the mean of the topic's final members in this run.

    Args:
        clusters: Run clusters with `members` (document IDs).
        documents: Kept documents of the run, with text.
        assigned: Final topic per clustered document ID.
        guarded: Handed-back items per guarded cluster label (`guard_run`).
        embeddings: Vector per document ID of the topics' members.

    Returns:
        Fields `name`, `keywords` and `centroid` per topic ID; `centroid` is absent when no member
        vector was found.
    """

    cluster_of = {document_id: cluster["label"] for cluster in clusters for document_id in cluster["members"]}
    guarded_docs = {document_id for document_id, label in cluster_of.items() if label in guarded}

    def group(document_id: str) -> str:
        """Return the c-TF-IDF group of a document."""

        if document_id in guarded_docs:
            return f"topic:{assigned[document_id]}" if document_id in assigned else "outliers"
        return f"cluster:{cluster_of[document_id]}" if document_id in cluster_of else "outliers"

    keywords = group_keywords([document.text for document in documents], [group(document.id) for document in documents],
                              tokens=[document.keyword_tokens for document in documents])
    touched = sorted({assigned[document_id] for document_id in guarded_docs if document_id in assigned})
    fields = {}
    for topic_id in touched:
        terms = [{"term": term, "weight": round(weight, 6)} for term, weight in keywords.get(f"topic:{topic_id}", [])]
        described: dict = {"keywords": terms,
                           "name": ", ".join(entry["term"] for entry in terms[:TOPIC_NAME_KEYWORDS]) or f"topic {topic_id[:8]}"}
        vectors = [embeddings[document_id] for document_id in sorted(assigned)
                   if assigned[document_id] == topic_id and document_id in embeddings]
        if vectors:
            described["centroid"] = Binary(to_binary(normalize(np.mean(np.stack(vectors), axis=0))))
        fields[topic_id] = described
    return fields


def topic_fields(cluster: dict, match: Match, joined: list[dict] | None = None) -> dict:
    """Describe the run clusters of one topic for its topic record.

    The cluster that kept the topic gives the name, keywords and evidence; clusters that joined it
    (v0.7 round 3) add their size, sources and evidence after the kept cluster's.

    Args:
        cluster: `run_clusters` document of the cluster that kept or created the topic.
        match: Matching decision of that cluster.
        joined: Other clusters of the run that joined the topic.

    Returns:
        Topic fields shared by new and matched topics, with `joined_clusters` (0 without joins).
    """

    joined = joined or []
    keywords = [{"term": entry["term"], "weight": round(entry["weight"], 6)} for entry in cluster["keywords"]]
    sources: dict[str, int] = defaultdict(int)
    for part in (cluster, *joined):
        for source, count in part["sources"].items():
            sources[source] += count
    return {
        "name": ", ".join(entry["term"] for entry in keywords[:TOPIC_NAME_KEYWORDS]) or f"topic {cluster['label']}",
        "keywords": keywords,
        "size": sum(part["size"] for part in (cluster, *joined)),
        "sources": dict(sorted(sources.items())),
        "representative_document_ids": [doc for part in (cluster, *joined) for doc in part["representative_document_ids"]],
        "sample_document_ids": [doc for part in (cluster, *joined) for doc in part["sample_document_ids"]],
        "last_similarity": None if match.similarity is None else round(match.similarity, 6),
        "joined_clusters": len(joined),
    }


def topic_centroid(clusters: list[dict]) -> bytes:
    """Return the stored centroid of a topic made of one or several clusters of a run.

    One cluster keeps its centroid bytes unchanged; several give their size-weighted mean, L2-normalized.

    Args:
        clusters: `run_clusters` documents of the topic.

    Returns:
        Centroid as float32 bytes.
    """

    if len(clusters) == 1:
        return bytes(clusters[0]["centroid"])
    vectors = np.stack([from_binary(bytes(cluster["centroid"])) for cluster in clusters])
    mean = np.average(vectors, axis=0, weights=[max(cluster["size"], 1) for cluster in clusters])
    norm = float(np.linalg.norm(mean))
    return to_binary(mean / norm if norm else mean)


def _min_new_topic_size(params: ProcessingParameters) -> int:
    """Return the minimum cluster size required to open a new topic for the active clustering method.

    Args:
        params: Pipeline run parameters.

    Returns:
        `valley_carve.min_topic_size` when using `valley_carve`, otherwise `min_cluster_size`.
    """

    if params.clustering_method == "valley_carve":
        return params.valley_carve.min_topic_size
    return params.min_cluster_size


def _assign_documents(clusters: list[dict], documents: list[EligibleDocument], matches: list[Match],
                      guarded: dict[int, dict[str, str]], drop_remnant_below: int = 0,
                      min_new_topic_size: int = 0) -> dict[str, str]:
    """Compute final topic ID per clustered document after applying merge guard and remnant size gates.

    Args:
        clusters: Run clusters with `label` and `members` (document IDs).
        documents: Kept documents of the run.
        matches: Matching decisions aligned with `clusters`.
        guarded: Handed-back item-to-topic map per guarded cluster label.
        drop_remnant_below: Drop unmoved remnant documents of a guarded cluster when fewer than this count.
        min_new_topic_size: Minimum remnant size required to open a brand-new topic from a guarded cluster;
            existing matched topics continue to use `drop_remnant_below`.

    Returns:
        Mapping from assigned document ID to final topic ID (dropped remnants are omitted).
    """

    item_of = {document.id: document.content_item_id for document in documents}
    match_of = {cluster["label"]: match for cluster, match in zip(clusters, matches, strict=True)}
    assigned: dict[str, str] = {}
    for cluster in clusters:
        label = cluster["label"]
        moved = guarded.get(label, {})
        match = match_of[label]
        default_topic = match.topic_id
        remnant_count = sum(1 for doc_id in cluster["members"] if item_of.get(doc_id) not in moved)
        threshold = max(drop_remnant_below, min_new_topic_size) if match.is_new else drop_remnant_below
        drop_remnant = bool(moved) and threshold > 0 and remnant_count < threshold
        for doc_id in cluster["members"]:
            item_id = item_of.get(doc_id)
            if item_id in moved:
                assigned[doc_id] = moved[item_id]
            elif not drop_remnant:
                assigned[doc_id] = default_topic
    return assigned


class MatchTopicsStep:
    """Match run clusters to existing topics and record which topic every document joined.

    Matching is one-to-one unless `topic_join_min_overlap` lets split parts join their topic.
    """

    def __init__(self, settings: Settings) -> None:
        """Wire dependencies.

        Args:
            settings: Processor settings.
        """

        self._settings = settings

    def __call__(self, job_input: JobInput, context: StepContext) -> StepResult:
        """Match the clusters of this run and write topics, assignments and item membership.

        Args:
            job_input: Evaluation time and parameters (match threshold, item age).
            context: Job context.

        Returns:
            Counters `topics_created`, `topics_matched`, `topics_joined` (clusters that joined a topic
            another cluster continued), `candidate_topics`.
        """

        identity = identity_of(require_embedding(self._settings, job_input.parameters))
        params, evaluated_at, run_id = job_input.parameters, job_input.evaluated_at, context.run_id
        target = self._settings.mongo
        with connect(target) as client:
            db = client[target.database]
            clusters = run_clusters(db, run_id)
            documents = selected_documents(db, run_id, kept_only=True, with_text=bool(params.topic_join_min_lex_cos))
            candidates = candidate_topics(db, identity_key=identity.key, evaluated_at=evaluated_at, run_id=run_id, params=params)
            matches = match_run(db, clusters, documents, candidates, params, run_id)
            guarded = guard_run(db, clusters, documents, candidates, matches, params, run_id)
            context.checkpoint()
            min_new = _min_new_topic_size(params)
            described = self._describe_guarded(db, run_id, vector_key(identity.key, params.compose_recipe), clusters, documents,
                                               matches, guarded, drop_remnant_below=params.topic_guard_drop_remnant_below,
                                               min_new_topic_size=min_new)
            kept = self._write(db, documents, clusters, matches, candidates, identity.key, evaluated_at, run_id,
                               params.topic_namespace, guarded, described, embedding_model=identity.label,
                               drop_remnant_below=params.topic_guard_drop_remnant_below,
                               min_new_topic_size=min_new)
            absorbed = mark_absorbed(db, candidates, clusters, run_id=run_id, evaluated_at=evaluated_at)
        for cluster, match in zip(clusters, matches, strict=True):
            name = ", ".join(entry["term"] for entry in cluster["keywords"][:TOPIC_NAME_KEYWORDS]) or f"cluster {cluster['label']}"
            message = "cluster became a new topic" if match.is_new else (
                "split cluster joined a continued topic" if match.joined else "cluster joined a topic")
            logger.info(message,
                        extra={"run_id": run_id, "step": "MATCH_TOPICS", "cluster": cluster["label"], "size": len(cluster["members"]),
                               "topic_id": match.topic_id, "score": None if match.similarity is None else round(match.similarity, 3), "keywords": name})
        scores = sorted(match.similarity for match in matches if match.similarity is not None)
        counts = {"topics_created": sum(match.is_new for match in matches),
                  "topics_matched": sum(not match.is_new and not match.joined for match in matches),
                  "topics_joined": sum(match.joined for match in matches), "candidate_topics": len(candidates),
                  "clusters_guarded": len(guarded), "topics_kept_by_guard": kept, "topics_absorbed": len(absorbed)}
        for label, moved in guarded.items():
            logger.info("merged cluster handed items back to their topics",
                        extra={"run_id": run_id, "step": "MATCH_TOPICS", "cluster": label,
                               "topics": dict(sorted(Counter(moved.values()).items()))})
        logger.info("topics matched", extra={"run_id": run_id, "step": "MATCH_TOPICS", "counts": counts,
                                             "match_mode": params.topic_match_mode,
                                             "median_match_score": round(scores[len(scores) // 2], 4) if scores else None})
        return StepResult(counts, {})

    @staticmethod
    def _describe_guarded(db: Database, run_id: str, identity_key: str, clusters: list[dict], documents: list[EligibleDocument],
                          matches: list[Match], guarded: dict[int, dict[str, str]],
                          drop_remnant_below: int = 0, min_new_topic_size: int = 0) -> dict[str, dict]:
        """Load texts and vectors only when the merge guard moved items, then describe the touched topics.

        Args:
            db: Processor database.
            run_id: Current run.
            identity_key: Encoder identity key of the stored vectors.
            clusters: Run clusters.
            documents: Kept documents of the run (without text).
            matches: Matching decisions, one per cluster.
            guarded: Handed-back items per guarded cluster label.
            drop_remnant_below: Drop unmoved remnants of a guarded cluster below this count.
            min_new_topic_size: Minimum remnant size required to open a brand-new topic from a guarded cluster.

        Returns:
            `guard_descriptions` per topic ID; empty when nothing was guarded.
        """

        if not guarded:
            return {}
        assigned = _assign_documents(clusters, documents, matches, guarded, drop_remnant_below=drop_remnant_below,
                                     min_new_topic_size=min_new_topic_size)
        touched = {assigned[document_id] for cluster in clusters if cluster["label"] in guarded
                   for document_id in cluster["members"] if document_id in assigned}
        members = sorted(document_id for document_id, topic_id in assigned.items() if topic_id in touched)
        embeddings = load_embeddings(db[EMBEDDINGS], members, identity_key)
        with_text = selected_documents(db, run_id, kept_only=True, with_text=True)
        return guard_descriptions(clusters, with_text, assigned, guarded, embeddings)

    @staticmethod
    def _write(db: Database, documents: list[EligibleDocument], clusters: list[dict], matches: list[Match],
               candidates: list[CandidateTopic], identity_key: str, evaluated_at: datetime, run_id: str,
               namespace: str | None, guarded: dict[int, dict[str, str]] | None = None,
               described: dict[str, dict] | None = None, embedding_model: str = "",
               drop_remnant_below: int = 0, min_new_topic_size: int = 0) -> int:
        """Upsert topics, replace this run's assignments and point kept items at their topic (None for outliers).

        New topics record their encoder twice: `identity_key` (hash that MATCH filters on) and
        `embedding_model` (readable `model@revision`).

        A matched topic keeps its previous centroid and member run (`centroid_before`, `previous_run_id`)
        so a retry of this run sees the topic as it was before. A topic several clusters joined is written
        once, from all of them. With the merge guard, items handed back go to their own topic; topics then
        take size, sources and evidence from their final members, and every topic holding items of a
        guarded cluster takes name, keywords and centroid from them too (`described`).

        Returns:
            Topics written only because the merge guard handed items back to them.
        """

        guarded = guarded or {}
        described = described or {}

        now = datetime.now(timezone.utc)
        before = {candidate.id: candidate for candidate in candidates}
        joined: dict[str, list[dict]] = defaultdict(list)
        for cluster, match in zip(clusters, matches, strict=True):
            if match.joined:
                joined[match.topic_id].append(cluster)
        assigned = _assign_documents(clusters, documents, matches, guarded, drop_remnant_below=drop_remnant_below,
                                     min_new_topic_size=min_new_topic_size)
        final = guard_evidence(clusters, documents, assigned) if guarded else {}
        topic_ops = []
        written: set[str] = set()
        for cluster, match in zip(clusters, matches, strict=True):
            if match.joined:
                continue
            if guarded and match.topic_id not in final:
                continue
            written.add(match.topic_id)
            parts = joined.get(match.topic_id, [])
            fields = {**topic_fields(cluster, match, parts), "centroid": Binary(topic_centroid([cluster, *parts])),
                      "last_run_id": run_id, "last_seen_at": evaluated_at, "updated_at": now, "absorbed_into": None,
                      **final.get(match.topic_id, {}),
                      **described.get(match.topic_id, {})}
            if match.is_new:
                topic_ops.append(UpdateOne({"_id": match.topic_id}, {
                    "$set": {**fields, "centroid_before": None, "previous_run_id": None},
                    "$setOnInsert": {"identity_key": identity_key, "embedding_model": embedding_model or None,
                                     "created_at": evaluated_at, "created_by_run_id": run_id,
                                     "namespace": namespace, "analysis": None},
                }, upsert=True))
            else:
                topic_ops.append(UpdateOne({"_id": match.topic_id}, {
                    "$set": {**fields, "centroid_before": Binary(to_binary(before[match.topic_id].centroid)),
                             "previous_run_id": before[match.topic_id].member_run_id}}))
        kept_only = sorted(topic_id for topic_id in final if topic_id not in written and topic_id in before)
        for topic_id in kept_only:
            topic_ops.append(UpdateOne({"_id": topic_id}, {"$set": {
                **final[topic_id], **described.get(topic_id, {}), "last_similarity": None, "joined_clusters": 0,
                "last_run_id": run_id, "last_seen_at": evaluated_at, "updated_at": now, "absorbed_into": None,
                "centroid_before": Binary(to_binary(before[topic_id].centroid)), "previous_run_id": before[topic_id].member_run_id,
            }}))
        if topic_ops:
            db[TOPICS].bulk_write(topic_ops, ordered=False)
        for status, seen in status_filters(evaluated_at).items():
            # An absorbed topic is not shown as ACTIVE again until a cluster continues it (`mark_absorbed`).
            absorbed_filter = {"absorbed_into": None} if status == ACTIVE else {}
            db[TOPICS].update_many({"namespace": namespace, "last_seen_at": seen, "lifecycle_status": {"$ne": status}, **absorbed_filter},
                                   {"$set": {"lifecycle_status": status}})
        db[ASSIGNMENTS].delete_many({"run_id": run_id})
        rows = [InsertOne({"_id": f"{run_id}:{document.id}", "run_id": run_id, "topic_id": assigned[document.id],
                           "document_id": document.id, "content_item_id": document.content_item_id,
                           "source": document.source, "published_at": document.published_at, "evaluated_at": evaluated_at})
                for document in documents if document.id in assigned]
        for chunk in chunked(rows, 1000):
            db[ASSIGNMENTS].bulk_write(chunk, ordered=False)
        membership = [UpdateOne({"_id": document.content_item_id}, {"$set": {"topic_membership": {
            "topic_id": assigned.get(document.id), "run_id": run_id, "evaluated_at": evaluated_at}}}) for document in documents]
        for chunk in chunked(membership, 1000):
            db[ITEMS].bulk_write(chunk, ordered=False)
        return len(kept_only)
