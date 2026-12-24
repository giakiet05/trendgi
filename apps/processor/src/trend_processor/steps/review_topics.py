"""REVIEW_TOPICS: take down topics that left their own matter and merge topics that are one story."""

from __future__ import annotations

import logging
from collections import Counter
from collections.abc import Callable
from datetime import datetime, timedelta

import numpy as np
from pymongo.database import Database

from trend_processor.config import LLMSettings, Settings
from trend_processor.processing.centering import center
from trend_processor.processing.embedding import from_binary, identity_of
from trend_processor.processing.llm_cache import (
    PAIR_KIND,
    ZERO_USAGE,
    AnalysisCache,
    decode_inspection,
    encode_inspection,
)
from trend_processor.processing.manual import edited_by_user
from trend_processor.processing.matching import NOT_ONE_STORY
from trend_processor.processing.parallel import ordered_map
from trend_processor.processing.review_rules import (
    DUPLICATE,
    FAILED,
    MERGED,
    PAIR,
    RETURNED,
    WATCH,
    Pair,
    find_pairs,
    judge_pair,
    reasons_to_check,
)
from trend_processor.processing.topic_inspector import (
    PAIR_POSTS,
    SAME,
    Inspection,
    LLMTopicInspector,
    TopicInspector,
    TopicView,
    render_pair,
)
from trend_processor.steps.base import StepContext, StepResult
from trend_processor.steps.embed_documents import load_matrix, require_embedding
from trend_processor.steps.matter_check import (
    CHECK_COUNTERS,
    add_usage,
    check_matters,
    in_doubt,
    load_texts,
)
from trend_processor.storage.mongo import connect
from trend_processor.storage.processing import (
    LLM_ANALYSIS_CACHE,
    TOPICS,
    selected_documents,
    vector_key,
)
from trend_processor.storage.topic_checks import (
    check_id,
    different_pairs,
    documents_held,
    merge_topics,
    record_pair,
    restore_checks,
    runs_seen,
)
from trend_processor.worker.schemas import JobInput, ProcessingParameters

logger = logging.getLogger("trend_processor.steps.review_topics")


class ReviewTopicsStep:
    """Check doubtful topics first, then doubtful pairs, so nothing is merged into a topic that is about to go."""

    def __init__(self, settings: Settings, inspector_factory: Callable[[LLMSettings], TopicInspector] = LLMTopicInspector) -> None:
        """Wire dependencies.

        Args:
            settings: Processor settings.
            inspector_factory: Builds the inspector; tests inject a fake.
        """

        self._settings = settings
        self._factory = inspector_factory
        self._inspector: TopicInspector | None = None

    def __call__(self, job_input: JobInput, context: StepContext) -> StepResult:
        """Review the topics matching left behind.

        A failed call changes nothing and is repeated by the next run; it never fails the run.

        Args:
            job_input: Evaluation time and parameters.
            context: Job context.

        Returns:
            Counters of topics checked by outcome, pairs compared by outcome, token usage and cache hits; output
            `skipped_reason` when analysis is off or no LLM is configured.
        """

        params, evaluated_at, run_id = job_input.parameters, job_input.evaluated_at, context.run_id
        counts: Counter[str] = Counter(dict.fromkeys((
            *CHECK_COUNTERS, "pairs_compared", "pairs_merged",
            "pairs_different", "pairs_unsure", "pairs_failed", "llm_input_tokens", "llm_output_tokens", "llm_cache_hits"), 0))
        llm, target = self._settings.llm, self._settings.mongo
        with connect(target) as client:
            db = client[target.database]
            restore_checks(db, run_id)
            if params.analysis_mode == "none" or llm is None:
                return StepResult(dict(counts), {"skipped_reason": "ANALYSIS_MODE_NONE" if params.analysis_mode == "none" else "LLM_NOT_CONFIGURED"})
            self._inspector = self._inspector or self._factory(llm)
            cache = AnalysisCache(db[LLM_ANALYSIS_CACHE], enabled=llm.cache)
            topics = self._topics(db, evaluated_at, run_id, params)
            context.checkpoint()
            doubtful: set[str] = set()
            if params.review.check_matter == "on":
                doubtful = in_doubt(check_matters(db, self._to_check(db, topics, evaluated_at, run_id, params), params, evaluated_at, llm,
                                                  self._inspector, cache, context, counts, step="REVIEW_TOPICS"))
            context.checkpoint()
            if params.review.merge_duplicates == "on":
                sound = [topic for topic in topics if topic["_id"] not in doubtful and (topic.get("check") or {}).get("outcome") != WATCH]
                self._merge(db, sound, params, evaluated_at, llm, cache, context, counts)
        logger.info("topics reviewed", extra={"run_id": run_id, "step": "REVIEW_TOPICS", "counts": dict(counts)})
        return StepResult(dict(counts), {"model": self._inspector.identity.model})

    @staticmethod
    def _topics(db: Database, evaluated_at: datetime, run_id: str, params: ProcessingParameters) -> list[dict]:
        """Load the topics that may be reviewed, oldest first.

        Topics of this run have no identity yet and are checked by ANALYZE_TOPICS, a topic nobody edited is the only
        kind a machine may change, and a topic without a cluster for a whole window has no recent posts to judge.
        """

        rows = db[TOPICS].find({"namespace": params.topic_namespace, "archived_model": {"$ne": True}, "matter": {"$ne": None}, "removed": None,
                                "created_by_run_id": {"$ne": run_id}, "created_at": {"$lte": evaluated_at},
                                "last_seen_at": {"$gte": evaluated_at - timedelta(hours=params.cluster_window_hours)}},
                               projection={"before": 0, "analysis": 0}).sort([("created_at", 1), ("_id", 1)])
        return [row for row in rows if not edited_by_user(row)]

    def _inspect(self, cache: AnalysisCache, kind: str, evidence: str, call: Callable[[], Inspection], extra: dict) -> tuple[Inspection, bool]:
        """Ask one question through the cache; a failed call returns an empty answer so the other questions still finish."""

        try:
            return cache.analyze(kind, self._inspector.identity.key, evidence, call, encode_inspection, decode_inspection)
        except Exception as error:
            logger.warning("topic review call failed", exc_info=error, extra={"step": "REVIEW_TOPICS", "kind": kind, **extra})
            return Inspection({}, dict(ZERO_USAGE)), False

    @staticmethod
    def _to_check(db: Database, topics: list[dict], evaluated_at: datetime, run_id: str, params: ProcessingParameters) -> list[tuple[dict, list[str]]]:
        """Return the topics to ask about in this run with the reasons."""

        seen, chosen = runs_seen(db, [topic["_id"] for topic in topics], evaluated_at), []
        for topic in topics:
            dropped = topic.get("dropped_cluster") or {}
            reasons = [RETURNED] if topic.get("returned_run_id") == run_id else reasons_to_check(
                runs_before=seen.get(topic["_id"], 0), dropped_streak=dropped.get("streak") or 0,
                dropped_now=dropped.get("run_id") == run_id and dropped.get("reason") == NOT_ONE_STORY,
                last_outcome=(topic.get("check") or {}).get("outcome"), params=params.review)
            if reasons:
                chosen.append((topic, reasons))
        return chosen

    def _merge(self, db: Database, topics: list[dict], params: ProcessingParameters, evaluated_at: datetime, llm: LLMSettings,
               cache: AnalysisCache, context: StepContext, counts: Counter[str]) -> None:
        """Ask which pairs of topics are one story and merge them, at most one merge per topic and run."""

        if len(topics) < 2:
            return
        rules, run_id, by_id = params.review, context.run_id, {topic["_id"]: topic for topic in topics}
        encoder = identity_of(require_embedding(self._settings, params))
        comparable = [topic for topic in topics if topic["identity_key"] == encoder.key]
        documents = selected_documents(db, run_id, kept_only=True)
        if len(comparable) < 2 or not documents:
            return
        mean = load_matrix(db, documents, vector_key(encoder.key, params.compose_recipe)).mean(axis=0)
        centered, _ = center(np.stack([from_binary(bytes(topic["centroid"])) for topic in comparable]), mean)
        ids = [topic["_id"] for topic in comparable]
        held = documents_held(db, ids, run_id, evaluated_at - timedelta(hours=params.cluster_window_hours), evaluated_at)
        pairs = find_pairs(ids, centered, held, different_pairs(db, params.topic_namespace, evaluated_at), rules)
        shown = {topic_id: ((by_id[topic_id].get("sample_document_ids") or [])[:PAIR_POSTS], by_id[topic_id].get("anchor_document_ids") or [])
                 for pair in pairs for topic_id in (pair.keep, pair.drop)}
        texts = load_texts(db, [document_id for sample, anchors in shown.values() for document_id in (*sample, *anchors)])

        def view(topic_id: str) -> TopicView:
            """Collect what the model reads about one topic."""

            sample, anchors = shown[topic_id]
            return TopicView(by_id[topic_id]["subject"], by_id[topic_id]["matter"], [texts.get(entry, "") for entry in sample],
                             [texts[entry] for entry in anchors if entry in texts])

        def compare(pair: Pair) -> tuple[Inspection, bool]:
            """Compare one pair."""

            first, second = view(pair.keep), view(pair.drop)
            return self._inspect(cache, PAIR_KIND, render_pair(first, second), lambda: self._inspector.pair(first, second),
                                 {"run_id": run_id, "topic_id": pair.keep, "other_topic_id": pair.drop})

        changed: set[str] = set()
        answers = list(ordered_map(pairs, compare, concurrency=llm.concurrency, before_submit=context.checkpoint))
        for order, (pair, (result, hit)) in enumerate(answers, start=len(topics)):
            add_usage(counts, result.usage, hit)
            found = result.probabilities
            outcome = judge_pair(found[SAME], rules.llm_min_probability) if found else FAILED
            if outcome == MERGED and changed & {pair.keep, pair.drop}:
                # One of them just changed; the next run compares what is left with fresh evidence.
                continue
            row = {"_id": check_id(run_id, PAIR, pair.keep, pair.drop), "kind": PAIR, "run_id": run_id, "order": order,
                   "namespace": params.topic_namespace, "evaluated_at": evaluated_at, "topic_id": pair.keep, "other_topic_id": pair.drop,
                   "signals": [], "outcome": outcome, "reason": DUPLICATE if outcome == MERGED else None, "probabilities": found, "sampled": None,
                   "posts": None, "similarity": round(pair.similarity, 4), "shared": round(pair.shared, 4),
                   "model": self._inspector.identity.model, "undone_at": None}
            if outcome == MERGED:
                merge_topics(db, by_id[pair.keep], by_id[pair.drop], row)
                changed |= {pair.keep, pair.drop}
            else:
                record_pair(db, row)
            counts["pairs_compared"] += 1
            counts[f"pairs_{outcome.lower()}"] += 1
            logger.info("pair compared", extra={"run_id": run_id, "step": "REVIEW_TOPICS", "topic_id": pair.keep, "other_topic_id": pair.drop,
                                                "outcome": outcome})

