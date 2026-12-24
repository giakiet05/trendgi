"""MATCH_TOPICS: decide which topic every cluster and loose post of a run belongs to."""

from __future__ import annotations

import logging
from collections import Counter
from collections.abc import Callable
from dataclasses import dataclass, replace
from datetime import datetime, timedelta, timezone

import numpy as np
from bson.binary import Binary
from pymongo import UpdateOne
from pymongo.database import Database

from trend_processor.config import LLMSettings, Settings
from trend_processor.processing.cluster_judge import (
    ANCHORS_SHOWN,
    ClusterInput,
    ClusterJudge,
    ExistingTopic,
    LLMClusterJudge,
    render_cluster,
)
from trend_processor.processing.embedding import (
    EmbedderIdentity,
    from_binary,
    identity_of,
    to_binary,
)
from trend_processor.processing.language import is_foreign
from trend_processor.processing.llm_cache import (
    CLUSTER_KIND,
    AnalysisCache,
    encode_judge,
    judge_decoder,
)
from trend_processor.processing.llm_common import clip_text
from trend_processor.processing.matching import (
    BY_CLUSTER,
    BY_POST,
    CREATED,
    DROPPED,
    JOINED,
    LLM_FAILED,
    LOOSE_REASONS,
    NOT_ONE_STORY,
    NOT_VIETNAMESE,
    SKIPPED,
    CandidateTopic,
    ClusterVerdict,
    Decision,
    Proposal,
    assign_loose_posts,
    decide_after_failure,
    decide_with_llm,
    decide_without_llm,
    holds_two_topics,
    main_clusters,
    new_topic_id,
    propose,
    propose_removed,
)
from trend_processor.processing.parallel import ordered_map
from trend_processor.processing.regroup import cluster_leftovers, worth_asking
from trend_processor.processing.review_rules import OFF_MATTER, REMOVED, WATCH
from trend_processor.processing.sampling import pick
from trend_processor.processing.topic_status import status_filters
from trend_processor.steps.base import StepContext, StepResult
from trend_processor.steps.cluster_documents import cluster_row
from trend_processor.steps.embed_documents import load_matrix, require_embedding
from trend_processor.steps.matter_check import add_usage
from trend_processor.storage.assignments import (
    RUN_FIELDS,
    Placement,
    restore_assignments,
    restore_topics,
    topic_members,
    write_assignments,
)
from trend_processor.storage.mongo import DOCUMENTS, connect
from trend_processor.storage.processing import (
    LLM_ANALYSIS_CACHE,
    RUN_CLUSTERS,
    TOPICS,
    EligibleDocument,
    add_regrouped,
    clear_regrouped,
    run_clusters,
    selected_documents,
    vector_key,
)
from trend_processor.storage.topic_checks import documents_held, restore_checks
from trend_processor.worker.schemas import JobInput, ProcessingParameters

logger = logging.getLogger("trend_processor.steps.match_topics")
NAME_MAX_CHARS = 120
# How long a topic that was taken down keeps its cluster from becoming a new topic.
REMOVED_MEMORY = timedelta(days=7)
TOPIC_FIELDS = (*RUN_FIELDS, "name", "name_override", "subject", "matter", "anchor_document_ids", "hidden", "check")
# Extra fields a returning topic changes, kept so a retry finds it taken down again.
RETURN_FIELDS = ("removed", "lifecycle_status", "returned_run_id")


@dataclass(frozen=True)
class ClusterCase:
    """One cluster on its way through matching.

    Attributes:
        row: `run_clusters` document with `members`.
        proposals: Existing topics it was compared with.
        decision: What happens to it; None until decided.
        verdict: Language model verdict, when one was given.
    """

    row: dict
    proposals: list[Proposal]
    decision: Decision | None = None
    verdict: ClusterVerdict | None = None


def topic_centroid(clusters: list[dict]) -> bytes:
    """Return the size-weighted, L2-normalized mean vector of a topic's clusters as float32 bytes."""

    if len(clusters) == 1:
        return bytes(clusters[0]["centroid"])
    vectors = np.stack([from_binary(bytes(cluster["centroid"])) for cluster in clusters])
    mean = np.average(vectors, axis=0, weights=[max(cluster["size"], 1) for cluster in clusters])
    norm = float(np.linalg.norm(mean))
    return to_binary(mean / norm if norm else mean)


def topic_fields(clusters: list[dict]) -> dict:
    """Describe a topic by the clusters it got in this run, the largest first."""

    ordered = sorted(clusters, key=lambda cluster: (-cluster["size"], cluster["label"]))
    sources: Counter[str] = Counter()
    for cluster in ordered:
        sources.update(cluster["sources"])
    return {
        "size": sum(cluster["size"] for cluster in ordered),
        "sources": dict(sorted(sources.items())),
        "representative_document_ids": [doc for cluster in ordered for doc in cluster["representative_document_ids"]],
        "sample_document_ids": [doc for cluster in ordered for doc in cluster["sample_document_ids"]],
        "centroid": Binary(topic_centroid(ordered)),
        "clusters": len(ordered),
    }


def provisional_name(document: dict | None, topic_id: str) -> str:
    """Name a topic nobody described yet: the title of its most central post, otherwise the post's first sentence.

    Args:
        document: `item_documents` row of the most central post.
        topic_id: Topic, used when the post has no text.

    Returns:
        Name of at most `NAME_MAX_CHARS` characters.
    """

    title = ((document or {}).get("parts") or {}).get("title") or ""
    text = title.strip() or (document or {}).get("analysis_text") or ""
    first = next((line.strip() for line in text.splitlines() if line.strip()), "")
    for mark in (". ", "! ", "? "):
        first = first.split(mark, 1)[0]
    return clip_text(first, NAME_MAX_CHARS) or f"topic {topic_id[:8]}"


class MatchTopicsStep:
    """Match the clusters of a run to topics, then attach loose posts, and record both."""

    def __init__(self, settings: Settings, judge_factory: Callable[[LLMSettings], ClusterJudge] = LLMClusterJudge) -> None:
        """Wire dependencies.

        Args:
            settings: Processor settings.
            judge_factory: Builds the cluster judge; tests inject a fake.
        """

        self._settings = settings
        self._factory = judge_factory
        self._judge: ClusterJudge | None = None

    def __call__(self, job_input: JobInput, context: StepContext) -> StepResult:
        """Match this run's clusters and write topics, assignments and the reason for every cluster.

        Args:
            job_input: Evaluation time and parameters.
            context: Job context.

        Returns:
            Counters of clusters joined, created, dropped and skipped by reason, topics touched, posts attached one by
            one, and token usage.

        Raises:
            StepError: `EMBEDDINGS_MISSING` when a kept document has no vector.
        """

        params, evaluated_at, run_id = job_input.parameters, job_input.evaluated_at, context.run_id
        encoder = identity_of(require_embedding(self._settings, params))
        llm = self._settings.llm if params.analysis_mode == "full" else None
        counts: Counter[str] = Counter(dict.fromkeys((
            "clusters_joined", "clusters_dropped", "clusters_skipped", "clusters_two_stories", "topics_created", "topics_matched", "topics_returned",
            "candidate_topics", "regroup_clusters", "regroup_asked", "loose_posts", "loose_posts_assigned", "llm_input_tokens",
            "llm_output_tokens", "llm_cache_hits"), 0))
        target = self._settings.mongo
        with connect(target) as client:
            db = client[target.database]
            # Newest effects first: an earlier attempt of REVIEW_TOPICS built on what matching had written.
            restore_checks(db, run_id)
            restore_assignments(db, run_id)
            restore_topics(db, run_id)
            clear_regrouped(db, run_id)
            clusters = run_clusters(db, run_id)
            documents = selected_documents(db, run_id, kept_only=True)
            stored = self._stored_topics(db, encoder.key, evaluated_at, run_id, params)
            members = topic_members(db, {topic_id: row["last_run_id"] for topic_id, row in stored.items()},
                                    evaluated_at - timedelta(hours=params.cluster_window_hours))
            candidates = [CandidateTopic(topic_id, from_binary(bytes(row["centroid"])), frozenset(members.get(topic_id, ())))
                          for topic_id, row in stored.items()]
            counts["candidate_topics"] = len(candidates)
            context.checkpoint()
            texts = {document.id: document.text for document in documents}
            cases = self._decide(db, clusters, texts, stored, candidates, params, llm, context, counts)
            if llm is not None and params.review.check_matter == "on":
                cases, returned = self._recall_removed(db, cases, texts, encoder.key, evaluated_at, params, llm, context, counts)
                stored |= returned
            if llm is not None and params.matching.regroup_leftovers == "on":
                found, returned = self._regroup(db, cases, documents, texts, stored, candidates, encoder, evaluated_at, params, llm, context, counts)
                cases, stored = [*cases, *found], stored | returned
            context.checkpoint()
            topics = self._write_topics(db, cases, stored, candidates, run_id=run_id, evaluated_at=evaluated_at,
                                        namespace=params.topic_namespace, identity_key=encoder.key, embedding_model=encoder.label)
            centroids = {**{entry.id: entry.centroid for entry in candidates}, **topics}
            placed = self._place(db, cases, documents, self._open_to_posts(centroids, stored),
                                 vector_key(encoder.key, params.compose_recipe), params, counts)
            write_assignments(db, documents, placed, run_id=run_id, evaluated_at=evaluated_at, namespace=params.topic_namespace)
            self._write_reasons(db, run_id, cases)
            # A retry may decide differently (another model answer): topics only the earlier attempt created go away.
            db[TOPICS].delete_many({"created_by_run_id": run_id, "_id": {"$nin": sorted(topics)}})
            for status, seen in status_filters(evaluated_at).items():
                db[TOPICS].update_many({"namespace": params.topic_namespace, "last_seen_at": seen, "lifecycle_status": {"$ne": status},
                                        "removed": None},
                                       {"$set": {"lifecycle_status": status}})
        for case in cases:
            decision = case.decision
            counts[{JOINED: "clusters_joined", DROPPED: "clusters_dropped", SKIPPED: "clusters_skipped"}.get(decision.action, "topics_created")] += 1
            if decision.reason:
                counts[f"clusters_{decision.reason.lower()}"] += 1
        counts["topics_matched"] = len({case.decision.topic_id for case in cases if case.decision.action == JOINED})
        counts["topics_returned"] = sum(bool(stored[topic_id].get("removed")) for topic_id in
                                        {case.decision.topic_id for case in cases if case.decision.action == JOINED})
        logger.info("topics matched", extra={"run_id": run_id, "step": "MATCH_TOPICS", "counts": dict(counts), "llm": llm is not None})
        return StepResult(dict(counts), {"llm": llm.effective_model if llm else None})

    @staticmethod
    def _stored_topics(db: Database, identity_key: str, evaluated_at: datetime, run_id: str, params: ProcessingParameters) -> dict[str, dict]:
        """Load every topic a cluster may continue, however long ago it was last seen.

        Topics that were merged are gone for good, and those taken down are only recalled by `_recall_removed`. Topics
        this run created in an earlier attempt are left out, and so are topics born after T: replaying a past T must not
        see its own future. Vectors of another encoder cannot be compared.
        """

        rows = db[TOPICS].find({"namespace": params.topic_namespace, "identity_key": identity_key, "archived_model": {"$ne": True}, "removed": None,
                                "created_at": {"$lte": evaluated_at}, "created_by_run_id": {"$ne": run_id}},
                               projection=dict.fromkeys(TOPIC_FIELDS, 1)).sort("_id", 1)
        return {row["_id"]: row for row in rows}

    def _decide(self, db: Database, clusters: list[dict], texts: dict[str, str], stored: dict[str, dict],
                candidates: list[CandidateTopic], params: ProcessingParameters, llm: LLMSettings | None, context: StepContext,
                counts: Counter[str]) -> list[ClusterCase]:
        """Decide every cluster; only the language model calls run in parallel."""

        rules, run_id = params.matching, context.run_id
        cases: dict[int, ClusterCase] = {}
        for row in clusters:
            case = ClusterCase(row, propose(from_binary(bytes(row["centroid"])), set(row["members"]), candidates, rules.candidate_topics))
            sample = pick(row["members"], rules.language_sample_posts, params.seed)
            if is_foreign([texts.get(document_id, "") for document_id in sample], rules.vietnamese_min_share):
                case = replace(case, decision=Decision(DROPPED, reason=NOT_VIETNAMESE))
            elif llm is None:
                case = replace(case, decision=decide_without_llm(case.proposals, new_topic_id(run_id, row["label"]), rules))
            cases[row["label"]] = case
        waiting = [case for case in cases.values() if case.decision is None]
        if llm is not None and waiting:
            for case, verdict in self._ask(db, waiting, texts, stored, params, llm, context, counts):
                decision = (decide_after_failure(case.proposals, rules) if verdict is None else
                            decide_with_llm(verdict, case.proposals, new_topic_id(run_id, case.row["label"]), rules))
                counts["clusters_judge_failed"] += verdict is None
                cases[case.row["label"]] = replace(case, decision=decision, verdict=verdict)
        for case in cases.values():
            decision = case.decision
            if decision.reason == NOT_ONE_STORY:
                counts["clusters_two_stories"] += holds_two_topics(set(case.row["members"]), candidates, rules.min_topic_share)
            logger.info("cluster decided", extra={
                "run_id": run_id, "step": "MATCH_TOPICS", "cluster": case.row["label"], "size": len(case.row["members"]),
                "action": decision.action, "reason": decision.reason, "topic_id": decision.topic_id})
        return list(cases.values())

    def _ask(self, db: Database, cases: list[ClusterCase], texts: dict[str, str], known: dict[str, dict], params: ProcessingParameters,
             llm: LLMSettings, context: StepContext, counts: Counter[str]) -> list[tuple[ClusterCase, ClusterVerdict | None]]:
        """Ask the language model about clusters and the topics proposed for them, in parallel.

        Args:
            db: Processor database.
            cases: Clusters with the topics to compare them with in `proposals`.
            texts: Text per document of the run.
            known: Topic documents the proposals refer to.
            params: Run parameters.
            llm: Language model settings.
            context: Job context.
            counts: Step counters, updated in place.

        Returns:
            Every cluster with its verdict, in order; None where the call failed.
        """

        judge = self._get_judge(llm)
        cache = AnalysisCache(db[LLM_ANALYSIS_CACHE], enabled=llm.cache)
        anchors = self._anchor_texts(db, known, cases)

        def ask(case: ClusterCase):
            """Judge one cluster; a failed call returns None so the other clusters still finish."""

            sample = pick(case.row["members"], params.matching.llm_sample_posts, params.seed)
            topics = [ExistingTopic(entry.topic_id, known[entry.topic_id].get("subject") or known[entry.topic_id].get("name") or "",
                                    known[entry.topic_id].get("matter"), anchors.get(entry.topic_id, ())) for entry in case.proposals]
            question = ClusterInput(len(case.row["members"]), [texts.get(document_id, "") for document_id in sample], topics)
            try:
                return cache.analyze(CLUSTER_KIND, judge.identity.key, render_cluster(question), lambda: judge.judge(question),
                                     encode_judge, judge_decoder([topic.topic_id for topic in topics]))
            except Exception as error:
                logger.warning("cluster judgement failed", exc_info=error, extra={
                    "run_id": context.run_id, "step": "MATCH_TOPICS", "cluster": case.row["label"]})
                return None

        answers = []
        for case, answer in ordered_map(cases, ask, concurrency=llm.concurrency, before_submit=context.checkpoint):
            result, hit = answer or (None, False)
            if result:
                add_usage(counts, result.usage, hit)
            answers.append((case, result.verdict if result else None))
        return answers

    def _recall_removed(self, db: Database, cases: list[ClusterCase], texts: dict[str, str], identity_key: str, evaluated_at: datetime,
                        params: ProcessingParameters, llm: LLMSettings, context: StepContext,
                        counts: Counter[str]) -> tuple[list[ClusterCase], dict[str, dict]]:
        """Compare clusters about to become a topic with the topics recently taken down that held the same posts.

        Without this memory a mixed cluster is born again under the same name in the run after its topic was taken down.
        A cluster of a topic taken down continues it, and the check of this run decides whether it stays.

        Returns:
            All cases, and the documents of the topics that got a cluster back.
        """

        born = [case for case in cases if case.decision.action == CREATED]
        if not born:
            return cases, {}
        rows = {row["_id"]: row for row in db[TOPICS].find(
            {"namespace": params.topic_namespace, "identity_key": identity_key, "removed.reason": OFF_MATTER, "matter": {"$ne": None},
             "removed.at": {"$gte": evaluated_at - REMOVED_MEMORY, "$lte": evaluated_at}, "created_by_run_id": {"$ne": context.run_id}},
            projection=dict.fromkeys((*TOPIC_FIELDS, *RETURN_FIELDS), 1)).sort("_id", 1)}
        if not rows:
            return cases, {}
        held = documents_held(db, list(rows), context.run_id, evaluated_at - timedelta(hours=params.cluster_window_hours), evaluated_at)
        gone = [CandidateTopic(topic_id, from_binary(bytes(row["centroid"])), frozenset(held.get(topic_id, ()))) for topic_id, row in rows.items()]
        asked = []
        for case in born:
            near = propose_removed(from_binary(bytes(case.row["centroid"])), set(case.row["members"]), gone,
                                   params.review.pair_min_shared, params.matching.candidate_topics)
            if near:
                asked.append(replace(case, proposals=near))
        first = {case.row["label"]: case for case in born}
        changed: dict[int, ClusterCase] = {}
        for case, verdict in self._ask(db, asked, texts, rows, params, llm, context, counts):
            label = case.row["label"]
            before = first[label]
            merged = replace(before.verdict, same={**before.verdict.same, **(verdict.same if verdict else {})})
            again = decide_with_llm(verdict, case.proposals, "", params.matching) if verdict else Decision(SKIPPED, reason=LLM_FAILED)
            counts["clusters_judge_failed"] += verdict is None
            # The first answer already said what kind of cluster it is; this one only tells whether it is a known topic.
            decision = again if again.action in (JOINED, SKIPPED) else before.decision
            changed[label] = replace(before, proposals=[*before.proposals, *case.proposals], verdict=merged, decision=decision)
            logger.info("cluster compared with removed topics", extra={
                "run_id": context.run_id, "step": "MATCH_TOPICS", "cluster": label, "action": decision.action, "topic_id": decision.topic_id})
        returned = {case.decision.topic_id for case in changed.values() if case.decision.action == JOINED}
        return [changed.get(case.row["label"], case) for case in cases], {topic_id: rows[topic_id] for topic_id in returned}

    @staticmethod
    def _open_to_posts(centroids: dict[str, np.ndarray], stored: dict[str, dict]) -> dict[str, np.ndarray]:
        """Return the topics that may collect single posts.

        A topic in doubt, or one that just came back, keeps its clusters but gets no single posts until a check clears it.
        """

        return {topic_id: centroid for topic_id, centroid in centroids.items()
                if ((stored.get(topic_id) or {}).get("check") or {}).get("outcome") not in (WATCH, REMOVED)}

    def _regroup(self, db: Database, cases: list[ClusterCase], documents: list[EligibleDocument], texts: dict[str, str], stored: dict[str, dict],
                 candidates: list[CandidateTopic], encoder: EmbedderIdentity, evaluated_at: datetime, params: ProcessingParameters,
                 llm: LLMSettings, context: StepContext, counts: Counter[str]) -> tuple[list[ClusterCase], dict[str, dict]]:
        """Look for stories in the posts no topic got, and decide the clusters found there like any other cluster.

        Topics created a moment ago take part in the comparison, so a story cannot be created twice in one run. Posts that
        a topic with a cluster would collect one by one are left to it.

        Returns:
            Cases of the clusters that were judged, and the topics taken down earlier that got a cluster back.
        """

        run_id, by_topic = context.run_id, {}
        for case in cases:
            if case.decision.topic_id:
                by_topic.setdefault(case.decision.topic_id, []).append(case)
        now = {topic_id: topic_fields([case.row for case in own]) for topic_id, own in by_topic.items()}
        centroids = {**{entry.id: entry.centroid for entry in candidates},
                     **{topic_id: from_binary(bytes(fields["centroid"])) for topic_id, fields in now.items()}}
        settled = {document_id for case in cases if case.decision.topic_id or case.decision.reason != NOT_ONE_STORY for document_id in case.row["members"]}
        left = [index for index, document in enumerate(documents) if document.id not in settled]
        if not left:
            return [], {}
        vectors = load_matrix(db, documents, vector_key(encoder.key, params.compose_recipe))
        if open_topics := self._open_to_posts(centroids, stored):
            ids = sorted(open_topics)
            claimed = assign_loose_posts(vectors[left], ids, np.stack([open_topics[topic_id] for topic_id in ids]), vectors.mean(axis=0), params.matching)
            # A known topic without a cluster in this run may find it here, so its posts stay in the pool.
            left = [index for index, topic_id in zip(left, claimed, strict=True) if topic_id not in now]
        pool = [documents[index] for index in left]
        result = cluster_leftovers(vectors[left], params)
        context.checkpoint()
        counts["regroup_clusters"] = len(result.clusters)
        born = {topic_id: own for topic_id, own in by_topic.items() if topic_id not in stored}
        known = {**stored, **{topic_id: {"name": provisional_name({"analysis_text": texts.get(now[topic_id]["representative_document_ids"][0], "")}, topic_id),
                                         "representative_document_ids": now[topic_id]["representative_document_ids"]} for topic_id in born}}
        topics = [*candidates, *(CandidateTopic(topic_id, centroids[topic_id], frozenset(doc for case in own for doc in case.row["members"]))
                                 for topic_id, own in born.items())]
        first = max((case.row["label"] for case in cases), default=-1) + 1
        rows = []
        for found in result.clusters:
            members = [pool[index] for index in found.members]
            near = propose(found.centroid, {document.id for document in members}, topics, params.matching.candidate_topics)
            if worth_asking(members, near, evaluated_at, params.matching, params.trend):
                label = first + len(rows)
                rows.append({**cluster_row(found, pool), "_id": f"{run_id}:{label}", "run_id": run_id, "label": label, "identity_key": encoder.key,
                             "embedding_model": encoder.label, "members": [document.id for document in members]})
        counts["regroup_asked"] = len(rows)
        add_regrouped(db, run_id, rows)
        decided = self._decide(db, rows, texts, known, topics, params, llm, context, counts)
        logger.info("leftover posts clustered again", extra={"run_id": run_id, "step": "MATCH_TOPICS", "documents": len(pool),
                                                             "clusters": len(result.clusters), "asked": len(rows)})
        if params.review.check_matter != "on":
            return decided, {}
        return self._recall_removed(db, decided, texts, encoder.key, evaluated_at, params, llm, context, counts)

    @staticmethod
    def _anchor_texts(db: Database, stored: dict[str, dict], cases: list[ClusterCase]) -> dict[str, list[str]]:
        """Load the anchor posts of every proposed topic; a topic without an identity shows its latest central posts."""

        wanted = {entry.topic_id: (stored[entry.topic_id].get("anchor_document_ids")
                                   or stored[entry.topic_id].get("representative_document_ids") or [])[:ANCHORS_SHOWN]
                  for case in cases for entry in case.proposals}
        ids = sorted({document_id for chosen in wanted.values() for document_id in chosen})
        texts = {row["_id"]: row["analysis_text"] for row in db[DOCUMENTS].find({"_id": {"$in": ids}}, projection={"analysis_text": 1})}
        return {topic_id: [texts[document_id] for document_id in chosen if document_id in texts] for topic_id, chosen in wanted.items()}

    @staticmethod
    def _write_topics(db: Database, cases: list[ClusterCase], stored: dict[str, dict], candidates: list[CandidateTopic], *, run_id: str, evaluated_at: datetime,
                      namespace: str | None, identity_key: str, embedding_model: str) -> dict[str, np.ndarray]:
        """Create and update the topics that got a cluster and mark those whose cluster was dropped.

        The identity fields (`subject`, `matter`, `name`, `domain`, anchors) are never touched on an existing topic.

        Returns:
            New centroid per topic that got a cluster.
        """

        now = datetime.now(timezone.utc)
        by_topic: dict[str, list[ClusterCase]] = {}
        for case in cases:
            if case.decision.topic_id:
                by_topic.setdefault(case.decision.topic_id, []).append(case)
        fields = {topic_id: topic_fields([case.row for case in own]) for topic_id, own in by_topic.items()}
        born = [topic_id for topic_id in by_topic if topic_id not in stored]
        central = {topic_id: fields[topic_id]["representative_document_ids"][:1] for topic_id in born}
        posts = {row["_id"]: row for row in db[DOCUMENTS].find({"_id": {"$in": sorted(sum(central.values(), []))}},
                                                              projection={"analysis_text": 1, "parts.title": 1})}

        def before(topic_id: str) -> dict:
            fields = (*RUN_FIELDS, *RETURN_FIELDS) if stored[topic_id].get("removed") else RUN_FIELDS
            return {key: stored[topic_id].get(key) for key in fields}

        operations = []
        for topic_id, own in by_topic.items():
            confirmed = any(case.decision.confirmed for case in own)
            update = {**fields[topic_id], "last_run_id": run_id, "last_seen_at": evaluated_at, "updated_at": now,
                      "dropped_cluster": None, "changed_by_run_id": run_id}
            if topic_id in stored:
                change: dict = {"$set": {**update, "confirmed": confirmed or bool(stored[topic_id].get("confirmed")), "before": before(topic_id)}}
                if stored[topic_id].get("removed"):
                    change["$set"]["returned_run_id"] = run_id
                    change["$unset"] = {"removed": ""}
                operations.append(UpdateOne({"_id": topic_id}, change))
            else:
                operations.append(UpdateOne({"_id": topic_id}, {
                    "$set": {**update, "confirmed": confirmed, "before": None},
                    "$setOnInsert": {"namespace": namespace, "identity_key": identity_key, "embedding_model": embedding_model or None,
                                     "created_at": evaluated_at, "created_by_run_id": run_id, "analysis": None,
                                     "name": provisional_name(posts.get(next(iter(central[topic_id]), "")), topic_id),
                                     "subject": None, "matter": None, "domain": None, "anchor_document_ids": [], "events": []}},
                                            upsert=True))
        decided = {case.row["label"]: case.decision for case in cases}
        main = main_clusters({case.row["label"]: set(case.row["members"]) for case in cases}, candidates)
        for topic_id, (label, share) in main.items():
            if topic_id in by_topic or decided[label].action not in (DROPPED, SKIPPED):
                continue
            # Readers must not take the missing cluster for the end of the story, and REVIEW_TOPICS counts these runs.
            streak = (stored[topic_id].get("dropped_cluster") or {}).get("streak") or 0
            operations.append(UpdateOne({"_id": topic_id}, {"$set": {
                "dropped_cluster": {"run_id": run_id, "label": label, "reason": decided[label].reason, "topic_share": round(share, 4),
                                    "streak": streak + (decided[label].reason == NOT_ONE_STORY), "evaluated_at": evaluated_at},
                "changed_by_run_id": run_id, "before": before(topic_id)}}))
        if operations:
            db[TOPICS].bulk_write(operations, ordered=False)
        return {topic_id: from_binary(bytes(value["centroid"])) for topic_id, value in fields.items()}

    @staticmethod
    def _place(db: Database, cases: list[ClusterCase], documents: list[EligibleDocument], centroids: dict[str, np.ndarray],
               slot: str, params: ProcessingParameters, counts: Counter[str]) -> dict[str, Placement]:
        """Place cluster members on their topic, then the posts no topic claimed one by one."""

        placed = {document_id: Placement(case.decision.topic_id, BY_CLUSTER)
                  for case in cases if case.decision.topic_id for document_id in case.row["members"]}
        ignored = {document_id for case in cases if case.decision.reason and case.decision.reason not in LOOSE_REASONS
                   for document_id in case.row["members"]}
        loose = [index for index, document in enumerate(documents) if document.id not in placed and document.id not in ignored]
        counts["loose_posts"] = len(loose)
        if not loose or not centroids:
            return placed
        vectors = load_matrix(db, documents, slot)
        ids = sorted(centroids)
        chosen = assign_loose_posts(vectors[loose], ids, np.stack([centroids[topic_id] for topic_id in ids]), vectors.mean(axis=0),
                                    params.matching)
        for index, topic_id in zip(loose, chosen, strict=True):
            if topic_id:
                placed[documents[index].id] = Placement(topic_id, BY_POST)
                counts["loose_posts_assigned"] += 1
        return placed

    @staticmethod
    def _write_reasons(db: Database, run_id: str, cases: list[ClusterCase]) -> None:
        """Store the decision on every cluster of the run, with the numbers it was based on."""

        operations = [UpdateOne({"_id": case.row["_id"]}, {"$set": {"decision": {
            "action": case.decision.action, "topic_id": case.decision.topic_id, "reason": case.decision.reason,
            "one_story": case.verdict.one_story if case.verdict else None,
            "advertising": case.verdict.advertising if case.verdict else None,
            "compared": [{"topic_id": entry.topic_id, "shared": entry.shared, "cluster_share": round(entry.cluster_share, 4),
                          "topic_share": round(entry.topic_share, 4), "similarity": round(entry.similarity, 4),
                          "same": case.verdict.same.get(entry.topic_id) if case.verdict else None} for entry in case.proposals],
        }}}) for case in cases]
        if operations:
            db[RUN_CLUSTERS].bulk_write(operations, ordered=False)

    def _get_judge(self, settings: LLMSettings) -> ClusterJudge:
        """Build the judge on first use."""

        if self._judge is None:
            self._judge = self._factory(settings)
        return self._judge
