"""Ask whether topics still are about their own matter; REVIEW_TOPICS does it for known topics, ANALYZE_TOPICS for new ones."""

from __future__ import annotations

import logging
from collections import Counter, defaultdict
from collections.abc import Mapping, Sequence
from datetime import datetime

from pymongo.database import Database

from trend_processor.config import LLMSettings
from trend_processor.processing.llm_cache import (
    MATTER_KIND,
    ZERO_USAGE,
    AnalysisCache,
    decode_inspection,
    encode_inspection,
)
from trend_processor.processing.parallel import ordered_map
from trend_processor.processing.review_rules import (
    FAILED,
    MATTER,
    MIN_POSTS,
    OFF_MATTER,
    REMOVED,
    judge_matter,
    settle_matter,
)
from trend_processor.processing.sampling import pick
from trend_processor.processing.topic_inspector import (
    ON_MATTER,
    Inspection,
    TopicInspector,
    TopicView,
    render_matter,
)
from trend_processor.steps.base import StepContext
from trend_processor.storage.mongo import DOCUMENTS
from trend_processor.storage.processing import RUN_DOCUMENTS
from trend_processor.storage.topic_checks import check_id, record_matter
from trend_processor.worker.schemas import ProcessingParameters

logger = logging.getLogger("trend_processor.steps.matter_check")
CHECK_COUNTERS = ("topics_checked", "topics_kept", "topics_removed", "topics_watch", "topics_check_failed")


def add_usage(counts: Counter[str], usage: Mapping[str, int], hit: bool, *, expect_no_reasoning: bool = False) -> None:
    """Add the tokens of one answer to the step counters.

    Args:
        counts: Step counters updated in place.
        usage: Token usage dictionary for one LLM call.
        hit: True when the answer was served from cache rather than a live call.
        expect_no_reasoning: When True, increment `llm_unexpected_reasoning_calls` for live calls with `reasoning_tokens > 0`.
    """

    counts["llm_input_tokens"] += usage["input_tokens"]
    counts["llm_output_tokens"] += usage["output_tokens"]
    counts["llm_cache_hits"] += hit
    if expect_no_reasoning and not hit and int(usage.get("reasoning_tokens", 0) or 0) > 0:
        counts["llm_unexpected_reasoning_calls"] += 1


def load_texts(db: Database, document_ids: Sequence[str]) -> dict[str, str]:
    """Return the text of each document that has one."""

    return {row["_id"]: row.get("analysis_text") or "" for row in db[DOCUMENTS].find(
        {"_id": {"$in": sorted(set(document_ids))}}, projection={"analysis_text": 1})}


def posts_of(db: Database, topic_ids: Sequence[str], run_id: str) -> dict[str, list[str]]:
    """Return the documents each topic holds in a run, ordered by ID."""

    posts: dict[str, list[str]] = defaultdict(list)
    for row in db[RUN_DOCUMENTS].find({"run_id": run_id, "topic_id": {"$in": list(topic_ids)}},
                                      projection={"_id": 0, "topic_id": 1, "document_id": 1}).sort("document_id", 1):
        posts[row["topic_id"]].append(row["document_id"])
    return posts


def sample_seed(topic: Mapping, seed: int, run_id: str) -> int:
    """Return the seed of a topic's sample: the same in every run, except right after an answer against the topic.

    The answer that would take a sound topic down must come from other posts than the first one, otherwise the second
    look only repeats the first.
    """

    return seed if topic.get("returned_run_id") == run_id else seed + int((topic.get("check") or {}).get("low_runs") or 0)


def check_matters(db: Database, asked: Sequence[tuple[dict, list[str]]], params: ProcessingParameters, evaluated_at: datetime,
                  llm: LLMSettings, inspector: TopicInspector, cache: AnalysisCache, context: StepContext, counts: Counter[str], *,
                  step: str) -> dict[str, str]:
    """Ask how many posts of each topic are about its matter and carry out the answer.

    Topics with fewer than `MIN_POSTS` posts are skipped. A failed call changes nothing about a topic that was already
    on its list; the next run asks again.

    Args:
        db: Processor database.
        asked: Topics with the reasons they are asked about; topics need `subject` and `matter`.
        params: Run parameters.
        evaluated_at: Evaluation time T.
        llm: Language model settings.
        inspector: Answers the question.
        cache: Answer cache.
        context: Job context.
        counts: Step counters, updated in place.
        step: Pipeline step, for the logs.

    Returns:
        Outcome per topic that was checked.
    """

    rules, run_id = params.review, context.run_id
    posts = posts_of(db, [topic["_id"] for topic, _reasons in asked], run_id)
    work = [(topic, reasons, pick(posts[topic["_id"]], rules.llm_sample_posts, sample_seed(topic, params.seed, run_id)))
            for topic, reasons in asked if len(posts.get(topic["_id"], ())) >= MIN_POSTS]
    texts = load_texts(db, [document_id for _topic, _reasons, sample in work for document_id in sample])

    def ask(entry: tuple[dict, list[str], list[str]]) -> tuple[Inspection, bool]:
        """Check one topic; a failed call returns an empty answer so the other questions still finish."""

        topic, _reasons, sample = entry
        view = TopicView(topic["subject"], topic["matter"], [texts.get(document_id, "") for document_id in sample])
        try:
            return cache.analyze(MATTER_KIND, inspector.identity.key, render_matter(view), lambda: inspector.matter(view),
                                 encode_inspection, decode_inspection)
        except Exception as error:
            logger.warning("topic check failed", exc_info=error, extra={"run_id": run_id, "step": step, "topic_id": topic["_id"]})
            return Inspection({}, dict(ZERO_USAGE)), False

    outcomes = {}
    answers = ordered_map(work, ask, concurrency=llm.concurrency, before_submit=context.checkpoint)
    for order, ((topic, reasons, sample), (result, hit)) in enumerate(answers):
        add_usage(counts, result.usage, hit)
        found = result.probabilities
        answer = judge_matter(found[ON_MATTER]) if found else FAILED
        verdict = settle_matter(answer, topic.get("check"), returned=topic.get("returned_run_id") == run_id)
        record_matter(db, topic, {
            "_id": check_id(run_id, MATTER, topic["_id"]), "kind": MATTER, "run_id": run_id, "order": order, "namespace": params.topic_namespace,
            "evaluated_at": evaluated_at, "topic_id": topic["_id"], "other_topic_id": None, "signals": reasons, "outcome": verdict.outcome,
            "reason": OFF_MATTER if verdict.outcome == REMOVED else None, "probabilities": found, "sampled": len(sample),
            "posts": len(posts[topic["_id"]]), "similarity": None, "shared": None, "model": inspector.identity.model, "undone_at": None},
            passed=verdict.passed, low_runs=verdict.low_runs)
        counts["topics_checked"] += 1
        counts["topics_check_failed" if verdict.outcome == FAILED else f"topics_{verdict.outcome.lower()}"] += 1
        outcomes[topic["_id"]] = verdict.outcome
        logger.info("topic checked", extra={"run_id": run_id, "step": step, "topic_id": topic["_id"], "outcome": verdict.outcome,
                                            "signals": reasons, "low_runs": verdict.low_runs})
    return outcomes


def taken_down(outcomes: Mapping[str, str]) -> set[str]:
    """Return the topics this check took down."""

    return {topic_id for topic_id, outcome in outcomes.items() if outcome == REMOVED}
