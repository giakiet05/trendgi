"""ANALYZE_TOPICS: score and describe the topics of a run with an LLM."""

from __future__ import annotations

import logging
from collections import Counter
from collections.abc import Callable
from datetime import datetime, timedelta, timezone

from pymongo.database import Database

from trend_processor.config import LLMSettings, Settings
from trend_processor.processing.keyword_review import (
    KeywordReviewer,
    PastKeyword,
    ReviewInput,
    build_reviewer,
    render_review_input,
    review_document,
)
from trend_processor.processing.keyword_review import identity_of as reviewer_identity
from trend_processor.processing.llm_cache import (
    KEYWORD_KIND,
    TOPIC_KIND,
    AnalysisCache,
    decode_review,
    decode_topic,
    encode_review,
    encode_topic,
)
from trend_processor.processing.manual import (
    clear_reanalysis,
    manual_gate,
    reanalysis_requested,
)
from trend_processor.processing.parallel import ordered_map
from trend_processor.processing.topic_analysis import (
    NAMING_COMPATIBLE_VERSIONS,
    AnalyzerIdentity,
    AnalyzerResult,
    TopicAnalyzer,
    TopicEvidencePost,
    TopicInput,
    build_analyzer,
    identity_of,
    is_non_vietnamese_cluster,
    render_describe_input,
    render_evidence,
)
from trend_processor.steps.base import StepContext, StepResult
from trend_processor.storage.mongo import DOCUMENTS, connect
from trend_processor.storage.processing import (
    ASSIGNMENTS,
    KEYWORD_PROPOSALS,
    LLM_ANALYSIS_CACHE,
    SCRAPER_KEYWORDS,
    TOPIC_ANALYSES,
    TOPICS,
    TRENDS,
    count_natural_items,
    item_channels,
    propose_keywords,
    renewal_min_natural_items,
)
from trend_processor.worker.schemas import JobInput

logger = logging.getLogger("trend_processor.steps.analyze_topics")

# NOISE since topic-analysis-v5; COMMERCIAL and CHITCHAT are the v4-and-earlier labels of the same thing.
NOISE_SCOPES = frozenset({"NOISE", "COMMERCIAL", "CHITCHAT"})
DISPLAY_TZ = timezone(timedelta(hours=7))
MAX_EVIDENCE_POSTS = 18
# Reserve balanced evidence quotas so uniform random samples always reach the LLM (plan v0.9.18).
MAX_REP_POSTS = 5
MAX_RECENT_POSTS = 5
RECENT_PER_SOURCE = 1
MIN_SUBSTANTIVE_CHARS = 60


def jaccard(left: set[str], right: set[str]) -> float:
    """Return the Jaccard similarity of two sets (1.0 when both are empty).

    Args:
        left: First set.
        right: Second set.

    Returns:
        Similarity in `[0, 1]`.
    """

    union = left | right
    return len(left & right) / len(union) if union else 1.0


def needs_analysis(analysis: dict | None, identity: AnalyzerIdentity, run_id: str,
                   members: Callable[[str], set[str]], threshold: float) -> bool:
    """Decide whether a topic is analyzed again in this run.

    Args:
        analysis: Stored `topics.analysis`, or None.
        identity: Current analyzer identity.
        run_id: Current run.
        members: Member document IDs of the topic in a given run.
        threshold: Minimum Jaccard similarity to keep the stored analysis.

    Returns:
        True for a new topic, a changed identity, or members that drifted below the threshold;
        False when this run already analyzed it (retry) or the members barely changed.
    """

    if analysis is None or analysis.get("identity_key") != identity.key:
        return True
    analyzed_run = analysis.get("analyzed_run_id")
    if analyzed_run == run_id:
        return False
    return jaccard(members(analyzed_run), members(run_id)) < threshold


def name_to_keep(analysis: dict | None) -> str | None:
    """Return the stored topic name the model is asked to keep, if it was written under the current naming rules.

    A name from an older prompt version follows older rules (v7 names were long umbrella names), so sending it as
    `previous_name` would keep it forever; the model then names the topic afresh once under the new rules. Versions
    that only changed the Decisions questions (v9 added `domain`) keep the v8 naming rules, so their names are kept.

    Args:
        analysis: Stored `topics.analysis`, or None.

    Returns:
        The stored name when it came from a naming-compatible prompt version, otherwise None.
    """

    if not analysis or analysis.get("prompt_version") not in NAMING_COMPATIBLE_VERSIONS:
        return None
    return analysis.get("name")


NON_VI_SAMPLE_LIMIT = 100


def non_vietnamese_analysis_document(identity: AnalyzerIdentity, *, run_id: str, vi_ratio: float) -> dict:
    """Build a deterministic flagged NOISE analysis for a non-Vietnamese cluster (0 LLM tokens, plan v0.9 3.18).

    Args:
        identity: Current analyzer identity (stored so normal re-analysis policy applies when members change).
        run_id: Run that evaluated the cluster.
        vi_ratio: Observed fraction of cluster posts containing Vietnamese-distinctive characters.

    Returns:
        Stored `topics.analysis` document with `flagged=True`, `scope='NOISE'`, and `non_vietnamese=True`.
    """

    return {
        "name": None,
        "summary": None,
        "key_points": [],
        "description_status": "SKIPPED_NON_VIETNAMESE",
        "incomplete_reason": None,
        "coherence": None,
        "coherence_probabilities": {},
        "coherence_confidence": None,
        "scope": "NOISE",
        "scope_probabilities": {},
        "domain": None,
        "domain_probabilities": {},
        "judgement_status": {},
        "flagged": True,
        "non_vietnamese": True,
        "vietnamese_char_ratio": round(vi_ratio, 4),
        "identity_key": identity.key,
        "model": identity.model,
        "reasoning_effort": identity.reasoning_effort,
        "prompt_version": identity.prompt_version,
        "analyzed_run_id": run_id,
        "analyzed_at": datetime.now(timezone.utc),
        "usage": {"input_tokens": 0, "cached_tokens": 0, "output_tokens": 0, "reasoning_tokens": 0},
        "search_queries": [],
    }


def analysis_document(result: AnalyzerResult, identity: AnalyzerIdentity, *, run_id: str, flag_min: float) -> dict:
    """Build the stored `topics.analysis` record.

    Args:
        result: Analyzer outcome.
        identity: Analyzer identity.
        run_id: Run that produced the analysis.
        flag_min: P(INCOHERENT) from which a topic is flagged.

    Returns:
        Analysis record; `flagged` is True when the cluster is likely incoherent or has a noise scope
        (`NOISE`, or `COMMERCIAL`/`CHITCHAT` before v5), and None when coherence was refused and scope is not noise.
        `domain` keeps the model's raw answer even for NOISE topics, so a human category override to EVENT or
        GENERAL shows a domain at once; readers drop the domain while the effective category is NOISE (ADR-0047).
        A flagged topic keeps no `key_points` or `search_queries` (ADR-0039: the Decisions answers judge, the
        description only writes).
    """

    coherence, scope, domain = result.coherence, result.scope, result.domain
    incoherent = coherence.probabilities.get("INCOHERENT", 0.0) >= flag_min if coherence.status == "OK" else None
    noise_scope = scope.status == "OK" and scope.choice in NOISE_SCOPES
    flagged = True if noise_scope else incoherent
    keep_lists = flagged is not True
    return {
        "name": result.name, "summary": result.summary, "key_points": list(result.key_points) if keep_lists else [],
        "description_status": result.description_status, "incomplete_reason": result.incomplete_reason,
        "coherence": coherence.choice, "coherence_probabilities": coherence.probabilities,
        "coherence_confidence": coherence.confidence, "scope": scope.choice, "scope_probabilities": scope.probabilities,
        "domain": domain.choice, "domain_probabilities": domain.probabilities,
        "judgement_status": {"coherence": coherence.status, "scope": scope.status, "domain": domain.status},
        "flagged": flagged,
        "identity_key": identity.key, "model": identity.model, "reasoning_effort": identity.reasoning_effort,
        "prompt_version": identity.prompt_version, "analyzed_run_id": run_id,
        "analyzed_at": datetime.now(timezone.utc), "usage": result.usage,
        "search_queries": list(result.search_queries) if keep_lists else [],
    }


def apply_name_lock(stored: dict, topic: dict) -> dict:
    """Keep a locked topic name over the name the model just wrote (plan v0.9.1 3.18).

    A topic is locked when a trend opened on it: the trend is named by the topic, and topic names carry no
    development (3.17), so a later rename would only swap the story's name for one of its developments. The
    model's proposal is kept as `model_name` for comparison.

    Args:
        stored: The `topics.analysis` record just built.
        topic: Topic document as read by the step (`name_lock` when locked).

    Returns:
        `stored` itself, with `name` set to the locked name and `model_name` added when the topic is locked.
    """

    locked = (topic.get("name_lock") or {}).get("name")
    if isinstance(locked, str) and locked.strip():
        stored["model_name"] = stored.get("name")
        stored["name"] = locked.strip()
    return stored


def history_record(topic: dict, stored: dict, *, run_id: str, evaluated_at: datetime, namespace: str | None, reason: str) -> dict:
    """Build the `topic_analyses` record of one analysis, kept after `topics.analysis` is overwritten.

    The history shows how a topic's name and scope change while its members change (topic drift, plan
    v0.7 T4), which the latest analysis alone cannot.

    Args:
        topic: Topic document as read by the step (`size` is its member count in this run).
        stored: The `topics.analysis` record just written.
        run_id: Run that analyzed the topic.
        evaluated_at: Evaluation time T of that run.
        namespace: Topic namespace of the run (backtest series); None for live data.
        reason: Why the topic was analyzed: `new`, `members changed` or `requested`.

    Returns:
        The record, without `_id`.
    """

    # Statuses and the incomplete reason feed the structured-output compliance rate (plan v0.9 P2).
    keep = ("name", "model_name", "summary", "scope", "scope_probabilities", "domain", "domain_probabilities", "coherence", "coherence_probabilities", "flagged",
            "description_status", "incomplete_reason", "judgement_status", "identity_key", "model", "prompt_version",
            "analyzed_at", "usage")
    return {"topic_id": topic["_id"], "run_id": run_id, "evaluated_at": evaluated_at, "namespace": namespace,
            "reason": reason, "member_count": int(topic.get("size", 0)), **{key: stored.get(key) for key in keep}}


def proposes_keywords(analysis: dict) -> bool:
    """Decide whether an analysis may turn its search queries into keyword proposals.

    Args:
        analysis: Stored `topics.analysis`.

    Returns:
        True only for a coherent, unflagged topic about a specific event that has queries.
    """

    return (analysis.get("coherence") == "COHERENT" and analysis.get("flagged") is False and analysis.get("scope") == "EVENT"
            and bool(analysis.get("search_queries")))


class AnalyzeTopicsStep:
    """Analyze new or changed topics of this run, several LLM requests at once, writing each result in topic order so a retry only analyzes what is left."""

    def __init__(self, settings: Settings, analyzer_factory: Callable[[LLMSettings], TopicAnalyzer] = build_analyzer,
                 reviewer_factory: Callable[[LLMSettings], KeywordReviewer] = build_reviewer) -> None:
        """Wire dependencies.

        Args:
            settings: Processor settings.
            analyzer_factory: Builds the analyzer; tests inject a fake.
            reviewer_factory: Builds the keyword proposal reviewer (LLM_ASSISTED mode); tests inject a fake.
        """

        self._settings = settings
        self._factory = analyzer_factory
        self._analyzer: TopicAnalyzer | None = None
        self._reviewer_factory = reviewer_factory
        self._reviewer: KeywordReviewer | None = None

    def __call__(self, job_input: JobInput, context: StepContext) -> StepResult:
        """Analyze the topics MATCH_TOPICS touched in this run.

        Args:
            job_input: Evaluation time and parameters.
            context: Job context.

        Returns:
            Counters of analyzed, reused, flagged, refused and incomplete topics, coherence levels, keyword
            proposals created, token usage and cache hits; output `skipped_reason: LLM_NOT_CONFIGURED` without an LLM.

        Raises:
            openai.APIError: The provider failed after the SDK's own retries; the job fails and a retry
                resumes with the topics not analyzed yet.
        """

        counts = {"topics_analyzed": 0, "topics_reused": 0, "topics_reanalysis_requested": 0, "topics_skipped_manual": 0,
                  "topics_skipped_non_vietnamese": 0, "topics_flagged": 0, "topics_refused": 0, "topics_incomplete": 0,
                  "keyword_proposals_created": 0, "keyword_proposals_reviewed": 0, "keyword_reviews_failed": 0,
                  "llm_input_tokens": 0, "llm_output_tokens": 0, "llm_cache_hits": 0}
        if job_input.parameters.analysis_mode == "none":
            return StepResult(counts, {"skipped_reason": "ANALYSIS_MODE_NONE"})
        llm = self._settings.llm
        if llm is None:
            return StepResult(counts, {"skipped_reason": "LLM_NOT_CONFIGURED"})
        identity, run_id = identity_of(llm), context.run_id
        target = self._settings.mongo
        with connect(target) as client:
            db = client[target.database]
            topics = list(db[TOPICS].find({"last_run_id": run_id}, projection={
                "keywords": 1, "size": 1, "sources": 1, "representative_document_ids": 1, "sample_document_ids": 1, "analysis": 1,
                "hidden": 1, "category_override": 1, "reanalyze_requested_at": 1, "name_lock": 1,
            }).sort("_id", 1))

            def members(topic_id: str) -> Callable[[str], set[str]]:
                return lambda run: {row["document_id"] for row in db[ASSIGNMENTS].find(
                    {"run_id": run, "topic_id": topic_id}, projection={"document_id": 1})}

            analyzer = self._get_analyzer(llm)
            # Decide on the caller's thread which topics need the LLM; only the requests run in parallel.
            work: list[tuple[dict, str]] = []
            for topic in topics:
                context.checkpoint()
                if manual_gate(topic, datetime.now(timezone.utc)).suppressed:
                    # A user hid the topic or set it to NOISE: no more LLM spending on it.
                    counts["topics_skipped_manual"] += 1
                    continue
                analysis = topic.get("analysis")
                requested = reanalysis_requested(topic)
                counts["topics_reanalysis_requested"] += requested
                if not requested and not needs_analysis(analysis, identity, run_id, members(topic["_id"]), llm.reanalyze_jaccard):
                    counts["topics_reused"] += 1
                    self._count(counts, analysis)
                    if analysis.get("analyzed_run_id") == run_id or job_input.parameters.topic_namespace is None:
                        # Retry after a crash, or check whether an expired live keyword is eligible for renewal (plan v0.9 3.13).
                        counts["keyword_proposals_created"] += self._propose(db, topic["_id"], analysis, run_id, job_input.parameters.topic_namespace)
                    continue
                reason = "requested" if requested else "new" if not analysis else "members changed"
                non_vi, vi_ratio = self._check_non_vietnamese(db, topic["_id"], run_id)
                if non_vi:
                    stored = non_vietnamese_analysis_document(identity, run_id=run_id, vi_ratio=vi_ratio)
                    db[TOPICS].update_one({"_id": topic["_id"]}, {"$set": {"analysis": stored}})
                    db[TOPIC_ANALYSES].replace_one({"_id": f"{topic['_id']}:{run_id}"}, history_record(
                        topic, stored, run_id=run_id, evaluated_at=job_input.evaluated_at,
                        namespace=job_input.parameters.topic_namespace, reason=reason), upsert=True)
                    clear_reanalysis(db[TOPICS], topic)
                    counts["topics_skipped_non_vietnamese"] += 1
                    counts["topics_flagged"] += 1
                    logger.info("topic skipped as non-vietnamese", extra={"run_id": run_id, "step": "ANALYZE_TOPICS",
                                                                          "topic_id": topic["_id"], "vi_ratio": round(vi_ratio, 4)})
                    continue
                work.append((topic, reason))

            cache = AnalysisCache(db[LLM_ANALYSIS_CACHE], enabled=llm.cache)

            def analyze(entry: tuple[dict, str]) -> tuple[AnalyzerResult, bool]:
                topic_input = self._input(db, entry[0], run_id)
                return cache.analyze(TOPIC_KIND, identity.key, render_describe_input(topic_input), lambda: analyzer.analyze(topic_input),
                                     encode_topic, decode_topic, fresh=entry[1] == "requested")

            results = ordered_map(work, analyze, concurrency=llm.concurrency, before_submit=context.checkpoint)
            # Results arrive in topic order, so every write happens in the same order as a sequential run.
            for (topic, reason), (result, cache_hit) in results:
                stored = apply_name_lock(analysis_document(result, identity, run_id=run_id, flag_min=llm.incoherent_flag_min), topic)
                db[TOPICS].update_one({"_id": topic["_id"]}, {"$set": {"analysis": stored}})
                db[TOPIC_ANALYSES].replace_one({"_id": f"{topic['_id']}:{run_id}"}, history_record(
                    topic, stored, run_id=run_id, evaluated_at=job_input.evaluated_at,
                    namespace=job_input.parameters.topic_namespace, reason=reason), upsert=True)
                clear_reanalysis(db[TOPICS], topic)
                counts["keyword_proposals_created"] += self._propose(db, topic["_id"], stored, run_id, job_input.parameters.topic_namespace)
                counts["topics_analyzed"] += 1
                logger.info("topic analyzed", extra={"run_id": run_id, "step": "ANALYZE_TOPICS", "topic_id": topic["_id"],
                                                     "topic_name": stored.get("name"), "scope": stored.get("scope"), "domain": stored.get("domain"), "reason": reason, "cache_hit": cache_hit,
                                                     "input_tokens": result.usage["input_tokens"], "output_tokens": result.usage["output_tokens"]})
                if stored.get("description_status") == "REFUSED" or "REFUSED" in (stored.get("judgement_status") or {}).values():
                    logger.warning("model refused part of a topic analysis", extra={"run_id": run_id, "step": "ANALYZE_TOPICS", "topic_id": topic["_id"]})
                counts["llm_input_tokens"] += result.usage["input_tokens"]
                counts["llm_output_tokens"] += result.usage["output_tokens"]
                counts["llm_cache_hits"] += cache_hit
                self._count(counts, stored)
                context.report_progress(counts)
            if job_input.parameters.keyword_review_mode == "LLM_ASSISTED" and job_input.parameters.topic_namespace is None:
                self._review(db, topics, run_id, llm, cache, context, counts)
        logger.info("topics analyzed", extra={"run_id": run_id, "step": "ANALYZE_TOPICS", "counts": counts})
        return StepResult(counts, {"identity_key": identity.key, "model": identity.model})

    def _review(self, db: Database, topics: list[dict], run_id: str, llm: LLMSettings, cache: AnalysisCache,
                context: StepContext, counts: dict[str, int]) -> None:
        """Score the unreviewed PENDING proposals of this run's topics (LLM_ASSISTED mode, ADR-0034).

        Only `review` is written, and only while the proposal is still PENDING: the server stays the only
        writer of decisions. Backtest series never review, so they spend no tokens on proposals.

        Args:
            db: Processor database.
            topics: Topics MATCH_TOPICS touched in this run.
            run_id: Run.
            llm: LLM settings.
            cache: LLM answer cache shared with topic analysis.
            context: Job context (checkpoints).
            counts: Step counters, updated in place.

        Raises:
            openai.APIError: The provider failed after the SDK's own retries.
        """

        by_id = {topic["_id"]: topic for topic in topics}
        pending = list(db[KEYWORD_PROPOSALS].find({"status": "PENDING", "namespace": None, "review": {"$exists": False}, "topic_id": {"$in": sorted(by_id)}},
                                                  projection={"topic_id": 1, "query": 1}).sort("_id", 1))
        if not pending:
            return
        reviewer = self._get_reviewer(llm)
        identity = reviewer_identity(llm)
        keywords = list(db[SCRAPER_KEYWORDS].find({}, projection={"query": 1, "is_active": 1, "origin": 1, "items_into_topic": 1,
                                                                   "empty_crawls": 1, "disabled_reason": 1}))
        active = sorted({keyword["query"] for keyword in keywords if keyword.get("is_active")})
        evidence: dict[str, str] = {}
        work: list[tuple[dict, ReviewInput]] = []
        for proposal in pending:
            context.checkpoint()
            topic_id = proposal["topic_id"]
            topic = db[TOPICS].find_one({"_id": topic_id}) or by_id[topic_id]
            if topic_id not in evidence:
                evidence[topic_id] = render_evidence(self._input(db, topic, run_id))
            analysis = topic.get("analysis") or {}
            trend = db[TRENDS].find_one({"topic_id": topic_id, "namespace": None}, projection={"status": 1}, sort=[("updated_at", -1)])
            own = [keyword for keyword in keywords if (keyword.get("origin") or {}).get("topic_id") == topic_id]
            past = [PastKeyword(query=keyword["query"], active=bool(keyword.get("is_active")), items_into_topic=int(keyword.get("items_into_topic") or 0),
                                empty_crawls=int(keyword.get("empty_crawls") or 0), stop_reason=keyword.get("disabled_reason")) for keyword in own]
            work.append((proposal, ReviewInput(query=proposal["query"], topic_name=analysis.get("name"), topic_summary=analysis.get("summary"),
                                               evidence=evidence[topic_id], trend_status=trend["status"] if trend else None,
                                               topic_keywords=sorted({keyword["query"] for keyword in own if keyword.get("is_active")}),
                                               active_keywords=active, past_keywords=past)))

        def review(entry: tuple[dict, ReviewInput]):
            return cache.analyze(KEYWORD_KIND, identity.key, render_review_input(entry[1]), lambda: reviewer.review(entry[1]),
                                 encode_review, decode_review)

        for (proposal, _), (result, cache_hit) in ordered_map(work, review, concurrency=llm.concurrency, before_submit=context.checkpoint):
            counts["llm_input_tokens"] += result.usage.get("input_tokens", 0)
            counts["llm_output_tokens"] += result.usage.get("output_tokens", 0)
            counts["llm_cache_hits"] += cache_hit
            if result.status != "OK":
                counts["keyword_reviews_failed"] += 1
                logger.warning("keyword proposal review failed", extra={"run_id": run_id, "step": "ANALYZE_TOPICS",
                                                                       "proposal_id": proposal["_id"], "status": result.status})
                continue
            db[KEYWORD_PROPOSALS].update_one({"_id": proposal["_id"], "status": "PENDING"}, {"$set": {
                "review": review_document(result, identity, run_id=run_id, reviewed_at=datetime.now(timezone.utc))}})
            counts["keyword_proposals_reviewed"] += 1
            logger.info("keyword proposal reviewed", extra={"run_id": run_id, "step": "ANALYZE_TOPICS", "proposal_id": proposal["_id"],
                                                            "query": proposal["query"], "decision": result.decision, "score": result.score,
                                                            "cache_hit": cache_hit})

    def _get_reviewer(self, settings: LLMSettings) -> KeywordReviewer:
        """Build the keyword reviewer on first use."""

        if self._reviewer is None:
            self._reviewer = self._reviewer_factory(settings)
        return self._reviewer

    @staticmethod
    def _propose(db: Database, topic_id: str, analysis: dict, run_id: str, namespace: str | None) -> int:
        """Write keyword proposals (or live renewals gated on organic seed items) and return how many were created."""

        if not proposes_keywords(analysis):
            return 0
        natural = count_natural_items(db, topic_id, run_id)
        min_natural = renewal_min_natural_items(db)
        created = propose_keywords(db, topic_id=topic_id, topic_name=analysis.get("name"), coherence=analysis["coherence"],
                                   queries=analysis["search_queries"], run_id=run_id, namespace=namespace,
                                   created_at=datetime.now(timezone.utc),
                                   natural_items_count=natural, min_natural_items=min_natural)
        if created:
            logger.info("keyword proposals created", extra={"run_id": run_id, "step": "ANALYZE_TOPICS", "topic_id": topic_id,
                                                           "proposals": created, "natural_items": natural})
        return created

    @staticmethod
    def _count(counts: dict[str, int], analysis: dict) -> None:
        """Add one stored analysis to the outcome counters."""

        if analysis.get("flagged"):
            counts["topics_flagged"] += 1
        statuses = [analysis.get("description_status"), *analysis.get("judgement_status", {}).values()]
        if "REFUSED" in statuses:
            counts["topics_refused"] += 1
        if analysis.get("description_status") == "INCOMPLETE":
            counts["topics_incomplete"] += 1
        if analysis.get("coherence"):
            key = f"topics_{analysis['coherence'].lower()}"
            counts[key] = counts.get(key, 0) + 1

    @staticmethod
    def _format_day(value: object) -> str | None:
        """Format a stored UTC datetime or ISO string as a compact UTC+7 `dd/mm` label."""

        if isinstance(value, datetime):
            dt = value if value.tzinfo else value.replace(tzinfo=timezone.utc)
            return dt.astimezone(DISPLAY_TZ).strftime("%d/%m")
        if isinstance(value, str) and value:
            try:
                dt = datetime.fromisoformat(value.replace("Z", "+00:00"))
            except ValueError:
                return None
            if dt.tzinfo is None:
                dt = dt.replace(tzinfo=timezone.utc)
            return dt.astimezone(DISPLAY_TZ).strftime("%d/%m")
        return None

    @classmethod
    def _input(cls, db: Database, topic: dict, run_id: str) -> TopicInput:
        """Load diverse evidence for one topic: centroid representatives, recent per-source posts, and random sample.

        Combining centroid representatives, source-stratified recent substantive posts, and the uniform random
        sample keeps `coherence` judgement unbiased while giving the summary concrete multi-platform context.
        """

        rep_ids = list(dict.fromkeys(topic.get("representative_document_ids", [])))
        sample_ids = list(dict.fromkeys(topic.get("sample_document_ids", [])))
        seen: set[str] = set()
        selected: list[tuple[str, str]] = []

        def add(doc_id: str, role: str, cap: int = MAX_EVIDENCE_POSTS) -> bool:
            if doc_id in seen or len(selected) >= cap:
                return False
            seen.add(doc_id)
            selected.append((doc_id, role))
            return True

        for doc_id in rep_ids[:MAX_REP_POSTS]:
            add(doc_id, "representative", MAX_REP_POSTS)

        # Pull up to RECENT_PER_SOURCE recent posts per platform present in this topic's latest run.
        sources = sorted(source for source, count in topic.get("sources", {}).items() if count > 0)
        recent_candidates: list[str] = []
        for source in sources:
            rows = list(db[ASSIGNMENTS].find(
                {"run_id": run_id, "topic_id": topic["_id"], "source": source},
                projection={"document_id": 1},
            ).sort("published_at", -1).limit(RECENT_PER_SOURCE * 3))
            recent_candidates.extend(row["document_id"] for row in rows if row["document_id"] not in seen)

        lookup_ids = list(dict.fromkeys([*rep_ids, *sample_ids, *recent_candidates]))
        docs = {
            row["_id"]: row
            for row in db[DOCUMENTS].find(
                {"_id": {"$in": lookup_ids}},
                projection={"analysis_text": 1, "source": 1, "published_at": 1, "collected_at": 1, "char_length": 1},
            )
        }

        per_source_added: dict[str, int] = {}
        recent_added = 0
        # Prefer substantive recent posts first, capped at MAX_RECENT_POSTS so random samples keep >= 8 slots.
        for min_len in (MIN_SUBSTANTIVE_CHARS, 1):
            for doc_id in recent_candidates:
                if recent_added >= MAX_RECENT_POSTS:
                    break
                doc = docs.get(doc_id)
                if doc is None or doc_id in seen:
                    continue
                src = doc.get("source") or "unknown"
                if per_source_added.get(src, 0) >= RECENT_PER_SOURCE:
                    continue
                text = (doc.get("analysis_text") or "").strip()
                if len(text) < min_len:
                    continue
                if add(doc_id, "recent"):
                    per_source_added[src] = per_source_added.get(src, 0) + 1
                    recent_added += 1

        # Fill remaining slots with the uniform random sample (preserving unbiased coherence/scope coverage).
        for doc_id in sample_ids:
            if doc_id in docs:
                add(doc_id, "sample")

        # Backfill any unused slots (small clusters) with remaining representatives and recent posts.
        for doc_id in rep_ids[MAX_REP_POSTS:]:
            if doc_id in docs:
                add(doc_id, "representative")
        for doc_id in recent_candidates:
            if doc_id in docs:
                add(doc_id, "recent")

        posts = [
            TopicEvidencePost(
                text=docs[doc_id]["analysis_text"],
                source=docs[doc_id].get("source"),
                published_at=cls._format_day(docs[doc_id].get("published_at") or docs[doc_id].get("collected_at")),
                role=role,
            )
            for doc_id, role in selected
            if doc_id in docs and docs[doc_id].get("analysis_text")
        ]
        channels, top_counts, per_day = cls._spread(db, topic["_id"], run_id)
        previous_name = name_to_keep(topic.get("analysis"))
        return TopicInput(
            topic["_id"],
            [(entry["term"], entry["weight"]) for entry in topic.get("keywords", [])],
            int(topic.get("size", 0)),
            topic.get("sources", {}),
            posts,
            channels=channels,
            top_channel_counts=top_counts,
            posts_per_day=per_day,
            previous_name=previous_name,
        )

    @classmethod
    def _spread(cls, db: Database, topic_id: str, run_id: str) -> tuple[int | None, list[int], list[tuple[str, int]]]:
        """Count a topic's members per channel and per UTC+7 publication day in one run.

        Args:
            db: Processor database.
            topic_id: Topic.
            run_id: Run whose assignments are counted.

        Returns:
            Distinct known channels (None when no member has a known author), member counts of the
            channels largest first, and `(dd/mm, count)` per day oldest first.
        """

        rows = list(db[ASSIGNMENTS].find({"run_id": run_id, "topic_id": topic_id}, projection={"content_item_id": 1, "published_at": 1}))
        known = item_channels(db, sorted({row["content_item_id"] for row in rows}))
        per_channel = Counter(known[row["content_item_id"]].channel for row in rows
                              if row["content_item_id"] in known and known[row["content_item_id"]].channel)
        days: Counter[datetime] = Counter()
        for row in rows:
            published = row.get("published_at")
            if isinstance(published, datetime):
                local = (published if published.tzinfo else published.replace(tzinfo=timezone.utc)).astimezone(DISPLAY_TZ)
                days[local.replace(hour=0, minute=0, second=0, microsecond=0)] += 1
        per_day = [(day.strftime("%d/%m"), count) for day, count in sorted(days.items())]
        return (len(per_channel) or None), [count for _channel, count in per_channel.most_common()], per_day

    @staticmethod
    def _check_non_vietnamese(db: Database, topic_id: str, run_id: str) -> tuple[bool, float]:
        """Sample member document texts of one topic in this run and check whether it is non-Vietnamese."""

        doc_ids = [row["document_id"] for row in db[ASSIGNMENTS].find(
            {"run_id": run_id, "topic_id": topic_id}, projection={"document_id": 1}, limit=NON_VI_SAMPLE_LIMIT)]
        if not doc_ids:
            return False, 1.0
        texts = [row.get("analysis_text") or "" for row in db[DOCUMENTS].find(
            {"_id": {"$in": doc_ids}}, projection={"analysis_text": 1})]
        return is_non_vietnamese_cluster(texts)

    def _get_analyzer(self, settings: LLMSettings) -> TopicAnalyzer:
        """Build the analyzer on first use."""

        if self._analyzer is None:
            self._analyzer = self._factory(settings)
        return self._analyzer
