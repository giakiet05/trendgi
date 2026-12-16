"""ANALYZE_TRENDS: synthesize Vietnamese briefings, sentiment and risk for open trends with an LLM."""

from __future__ import annotations

import logging
from collections.abc import Callable
from datetime import datetime, timezone

from pymongo.database import Database

from trend_processor.config import LLMSettings, Settings
from trend_processor.processing.lifecycle import OPEN_TREND_STATUSES
from trend_processor.processing.llm_cache import (
    TREND_KIND,
    AnalysisCache,
    decode_trend,
    encode_trend,
)
from trend_processor.processing.manual import (
    USER,
    clear_reanalysis,
    manual_gate,
    reanalysis_requested,
)
from trend_processor.processing.parallel import ordered_map
from trend_processor.processing.topic_analysis import AnalyzerIdentity
from trend_processor.processing.trend_analysis import (
    MAX_PROMPT_COMMENTS,
    OFF_STORY_LEVELS,
    ON_STORY_DRIFT_MIN,
    ON_STORY_END_MIN,
    ON_STORY_END_STREAK,
    TrendAnalyzer,
    TrendAnalyzerResult,
    TrendComment,
    TrendEvidencePost,
    TrendInput,
    build_trend_analyzer,
    off_story_probability,
    render_trend_evidence,
    resolve_on_story,
    trend_identity_of,
)
from trend_processor.steps.analyze_topics import needs_analysis
from trend_processor.steps.base import StepContext, StepResult
from trend_processor.steps.evaluate_trends import observation_id, off_story_streak
from trend_processor.storage.comments import comments_for_items
from trend_processor.storage.mongo import COMMENTS, DOCUMENTS, connect
from trend_processor.storage.processing import (
    ASSIGNMENTS,
    LLM_ANALYSIS_CACHE,
    TOPICS,
    TREND_ANALYSES,
    TREND_OBSERVATIONS,
    TRENDS,
)
from trend_processor.worker.schemas import JobInput

logger = logging.getLogger("trend_processor.steps.analyze_trends")


def trend_analysis_document(result: TrendAnalyzerResult, identity: AnalyzerIdentity, *, run_id: str,
                            drift_min: float = ON_STORY_DRIFT_MIN) -> dict:
    """Build the stored `trends.analysis` document.

    Args:
        result: Trend analyzer outcome.
        identity: Analyzer identity.
        run_id: Run that produced the analysis.
        drift_min: Minimum combined P(DRIFTED) + P(ABSORBED) to label `on_story` as off-story.

    Returns:
        Document stored on `trends.analysis`; refused sentiment or risk stays None, and `on_story` is None when the
        trend had no locked story (the question is only asked then) or the answer was refused.
    """

    sentiment_j, risk_j, on_story_j = result.sentiment, result.risk, result.on_story
    marketing_j, social_j = result.marketing_stance, result.social_management_stance
    sentiment = None
    if sentiment_j.status == "OK":
        sentiment = {
            "positive": sentiment_j.probabilities.get("POSITIVE", 0.0),
            "neutral": sentiment_j.probabilities.get("NEUTRAL", 0.0),
            "negative": sentiment_j.probabilities.get("NEGATIVE", 0.0),
        }
    return {
        # Filled by the step with the trend's name, which is its topic's name (plan v0.9.1 3.17).
        "title": None,
        "development": result.development,
        "summary": result.summary,
        "key_events": list(result.key_events),
        "new_events": list(result.new_events),
        "selected_evidence": list(result.selected_evidence),
        "entities": list(result.entities),
        "recommendations": list(result.recommendations),
        "guidance": {
            "marketing": {
                "stance": marketing_j.choice if marketing_j else None,
                "probabilities": marketing_j.probabilities if marketing_j else {},
                "rationale": result.marketing_rationale,
                "actions": list(result.marketing_actions),
            },
            "social_management": {
                "stance": social_j.choice if social_j else None,
                "probabilities": social_j.probabilities if social_j else {},
                "rationale": result.social_management_rationale,
                "actions": list(result.social_management_actions),
            },
        },
        "description_status": result.description_status,
        "incomplete_reason": result.incomplete_reason,
        "sentiment": sentiment,
        "sentiment_choice": sentiment_j.choice,
        "risk": risk_j.choice,
        "risk_probabilities": risk_j.probabilities,
        "on_story": resolve_on_story(on_story_j, drift_min=drift_min),
        "on_story_probabilities": on_story_j.probabilities if on_story_j else {},
        "judgement_status": {
            "sentiment": sentiment_j.status,
            "risk": risk_j.status,
            **({"marketing_stance": marketing_j.status} if marketing_j else {}),
            **({"social_management_stance": social_j.status} if social_j else {}),
            **({"on_story": on_story_j.status} if on_story_j else {}),
        },
        "identity_key": identity.key,
        "model": identity.model,
        "reasoning_effort": identity.reasoning_effort,
        "prompt_version": identity.prompt_version,
        "schema_version": identity.schema_version,
        "analyzed_run_id": run_id,
        "generated_at": datetime.now(timezone.utc),
        "usage": result.usage,
    }


def topic_display_name(topic: dict) -> str | None:
    """Return the name a topic is shown under: a user's rename, else the LLM name, else its keyword name.

    Args:
        topic: Topic document with `name_override`, `analysis` and `name` when present.

    Returns:
        Stripped name, or None when the topic has no name at all.
    """

    for name in (topic.get("name_override"), (topic.get("analysis") or {}).get("name"), topic.get("name")):
        if isinstance(name, str) and name.strip():
            return name.strip()
    return None


def locked_identity(stored: dict, topic_name: str | None, *, run_id: str, evaluated_at: datetime) -> dict | None:
    """Return the story a trend keeps from its first complete analysis (ADR-0027).

    The story is named by the topic name at that moment (plan v0.9.1 3.17) and summarized by that analysis.

    Args:
        stored: The `trends.analysis` document just built.
        topic_name: Display name of the trend's topic now.
        run_id: Run that produced the analysis.
        evaluated_at: Evaluation time T of that run.

    Returns:
        `trends.identity` (`title`, `summary`, `run_id`, `locked_at`), or None when the analysis is refused or
        incomplete or the topic has no name, so a later analysis locks the story instead.
    """

    if stored.get("description_status") != "OK" or not topic_name:
        return None
    return {"title": topic_name, "summary": stored.get("summary"), "run_id": run_id, "locked_at": evaluated_at}


def trend_name(trend: dict, stored: dict, topic: dict) -> tuple[str, bool, bool]:
    """Return the trend's name after this analysis, which is always its topic's name (plan v0.9.1 3.17, 3.18).

    The topic's name is locked when the trend is first named (`topics.name_lock`), so the trend and its topic keep
    one name for the whole story; later developments go into `development` and `story_events`. A user's rename of
    the topic always wins. A trend named before topics were locked (`name_locked_run_id` set, no `name_lock`) locks
    its topic under the trend's current name, so the two names meet again. An off-story verdict never names a
    trend, so another event's name cannot replace its own.

    Args:
        trend: Trend document as read by the step (`title`, `identity`, `name_locked_run_id`).
        stored: The `trends.analysis` document just built.
        topic: The trend's topic document (`name_override`, `name_lock`, `analysis`, `name`).

    Returns:
        `(name, named_now, lock_topic)`: `named_now` is True when this analysis named the trend for the first
        time; `lock_topic` is True when the topic must be locked under `name` now.
    """

    override = topic.get("name_override")
    if isinstance(override, str) and override.strip():
        return override.strip(), False, False
    locked = (topic.get("name_lock") or {}).get("name")
    if isinstance(locked, str) and locked.strip():
        return locked.strip(), False, False
    current = trend.get("title") or (trend.get("identity") or {}).get("title") or trend["_id"]
    if trend.get("name_locked_run_id"):
        return current, False, True
    if stored.get("on_story") in OFF_STORY_LEVELS:
        return current, False, False
    name = topic_display_name(topic)
    return (name, True, True) if name else (current, False, False)


# Story events kept per trend; the oldest are dropped first.
MAX_STORY_EVENTS = 40


def merge_story_events(existing: list[dict] | None, stored: dict, *, run_id: str, evaluated_at: datetime) -> list[dict] | None:
    """Append this analysis's new events to the trend's story events (plan v0.9.1 3.18).

    The model is shown the events recorded before this run and returns only new ones, so events are appended,
    never rewritten. Events of this same run are replaced first, so a retried run does not add them twice. An
    off-story or incomplete analysis adds nothing: its events belong to another story or are missing.

    Args:
        existing: The trend's current `story_events`, oldest first, or None.
        stored: The `trends.analysis` document just built (`new_events`, `on_story`, `description_status`).
        run_id: Run that produced the analysis.
        evaluated_at: Evaluation time T of that run.

    Returns:
        The new list, oldest first, at most `MAX_STORY_EVENTS` long, or None when nothing changes.
    """

    if stored.get("description_status") != "OK" or stored.get("on_story") in OFF_STORY_LEVELS:
        return None
    kept = [event for event in existing or [] if event.get("first_seen_run_id") != run_id]
    known = {str(event.get("text", "")).casefold() for event in kept}
    added = [{"date": event.get("date"), "text": event["text"], "major": bool(event.get("major", False)),
              "first_seen_run_id": run_id, "first_seen_at": evaluated_at}
             for event in stored.get("new_events") or [] if str(event.get("text", "")).casefold() not in known]
    merged = (kept + added)[-MAX_STORY_EVENTS:]
    return merged if merged != (existing or []) else None


def trend_history_record(trend: dict, stored: dict, *, run_id: str, evaluated_at: datetime,
                         namespace: str | None, reason: str) -> dict:
    """Build the `trend_analyses` record of one analysis, kept after `trends.analysis` is overwritten.

    Args:
        trend: Trend document as read by the step.
        stored: The `trends.analysis` document just written; `title` is the trend's name at this analysis.
        run_id: Run that analyzed the trend.
        evaluated_at: Evaluation time T of that run.
        namespace: Topic namespace of the run (backtest series); None for live data.
        reason: Why the trend was analyzed: `new or changed` or `requested`.

    Returns:
        The record, without `_id`.
    """

    # Statuses and the incomplete reason feed the structured-output compliance rate (plan v0.9 P2).
    keep = ("title", "development", "summary", "key_events", "new_events", "selected_evidence", "entities", "description_status", "incomplete_reason", "judgement_status",
            "sentiment_choice", "risk", "on_story", "on_story_probabilities", "identity_key", "model", "prompt_version",
            "identity_locked_run_id", "generated_at", "usage")
    return {"trend_id": trend["_id"], "topic_id": trend.get("topic_id"), "run_id": run_id, "evaluated_at": evaluated_at,
            "namespace": namespace, "reason": reason, "status": trend.get("status"),
            **{key: stored.get(key) for key in keep}}


# Displayed content of a trend analysis; an off-story analysis must not publish another event's content under the trend.
STORY_CONTENT_KEYS = ("title", "development", "summary", "key_events", "new_events", "selected_evidence", "entities", "recommendations", "guidance", "description_status",
                      "incomplete_reason", "sentiment", "sentiment_choice", "risk", "risk_probabilities")
# Model output of an off-story analysis kept on the trend for diagnosis (the full record stays in `trend_analyses`).
OFF_STORY_DIAGNOSTIC_KEYS = ("development", "summary", "key_events", "new_events", "entities")


def keep_story_content(stored: dict, previous: dict | None, *, run_id: str) -> dict:
    """Return the `trends.analysis` to publish, keeping the last on-story content when the new analysis drifted.

    A `DRIFTED`/`ABSORBED` analysis describes evidence that left the trend's locked story (v0.9.1 plan 3.9): its
    on-story verdict and probabilities are kept so lifecycle can act on them, but the displayed content (summary,
    events, entities, guidance, sentiment, risk) stays the latest valid one. The drifted model output is kept under
    `off_story_content` for diagnosis.

    Args:
        stored: The analysis document just built for this run.
        previous: The trend's current `trends.analysis`, or None.
        run_id: Run that produced `stored`.

    Returns:
        The document to store on `trends.analysis`; it carries `content_run_id`, the run whose content it shows.
    """

    if stored.get("on_story") not in OFF_STORY_LEVELS or not previous or not previous.get("summary"):
        return {**stored, "content_run_id": run_id, "off_story_content": None}
    kept = {key: previous.get(key) for key in STORY_CONTENT_KEYS}
    judgements = {key: value for key, value in (previous.get("judgement_status") or {}).items() if key != "on_story"}
    if "on_story" in (stored.get("judgement_status") or {}):
        judgements["on_story"] = stored["judgement_status"]["on_story"]
    diagnostic = {key: stored.get(key) for key in OFF_STORY_DIAGNOSTIC_KEYS}
    return {**stored, **kept, "judgement_status": judgements,
            "content_run_id": previous.get("content_run_id") or previous.get("analyzed_run_id"),
            "off_story_content": diagnostic}


def story_drift_ends(analysis: dict, streak: int) -> bool:
    """Decide whether an open trend ends as `STORY_DRIFTED` from its analysis of this run.

    Same rule EVALUATE_TRENDS applies one run later (plan v0.9 3.10): a high-confidence off-story verdict, or
    `ON_STORY_END_STREAK` off-story analyses in a row, the current one included.

    Args:
        analysis: The trend's `trends.analysis` written by this run.
        streak: Consecutive off-story analyses up to and including this run.

    Returns:
        True when the trend ends now.
    """

    if analysis.get("on_story") not in OFF_STORY_LEVELS:
        return False
    return off_story_probability(analysis.get("on_story_probabilities")) >= ON_STORY_END_MIN or streak >= ON_STORY_END_STREAK


def end_drifted_trends(db: Database, *, run_id: str, evaluated_at: datetime) -> list[str]:
    """End, within this run, open trends whose analysis of this run drifted off their locked story.

    EVALUATE_TRENDS runs before ANALYZE_TRENDS, so without this pass a drifted trend stayed open (and could sit
    next to a second trend of the same story) until the next run. The pass reads stored state only, so a retried
    step ends the same trends; a trend a user dismissed is never touched.

    Args:
        db: Processor database.
        run_id: Current run.
        evaluated_at: Evaluation time T of the run.

    Returns:
        IDs of the trends ended, in ID order.
    """

    candidates = list(db[TRENDS].find(
        {"last_run_id": run_id, "status": {"$in": sorted(OPEN_TREND_STATUSES)}, "dismissed_by": {"$ne": USER},
         "analysis.analyzed_run_id": run_id, "analysis.on_story": {"$in": sorted(OFF_STORY_LEVELS)}},
        projection={"analysis": 1, "topic_id": 1}).sort("_id", 1))
    if not candidates:
        return []
    streaks = off_story_streaks_through(db, [trend["_id"] for trend in candidates], evaluated_at, ON_STORY_END_STREAK)
    ended = []
    for trend in candidates:
        if not story_drift_ends(trend["analysis"], streaks.get(trend["_id"], 0)):
            continue
        db[TRENDS].update_one({"_id": trend["_id"], "status": {"$in": sorted(OPEN_TREND_STATUSES)}, "dismissed_by": {"$ne": USER}},
                              {"$set": {"status": "ENDED", "ended_at": evaluated_at, "dip_share": None,
                                        "ended_by": {"reason": "STORY_DRIFTED", "run_id": run_id, "step": "ANALYZE_TRENDS"}}})
        db[TREND_OBSERVATIONS].update_one({"_id": observation_id(run_id, trend["_id"])},
                                          {"$set": {"status": "ENDED"}, "$addToSet": {"reasons": "STORY_DRIFTED"}})
        if trend.get("topic_id"):
            # Unlock the stale topic name and request re-analysis so the topic reflects the new story (plan v0.9.18).
            db[TOPICS].update_one({"_id": trend["topic_id"]},
                                  {"$unset": {"name_lock": ""}, "$set": {"reanalyze_requested_at": datetime.now(timezone.utc)}})
        logger.info("trend ended on story drift", extra={"run_id": run_id, "step": "ANALYZE_TRENDS", "trend_id": trend["_id"],
                                                         "topic_id": trend.get("topic_id"), "on_story": trend["analysis"].get("on_story"),
                                                         "streak": streaks.get(trend["_id"], 0)})
        ended.append(trend["_id"])
    return ended


def off_story_streaks_through(db: Database, trend_ids: list[str], evaluated_at: datetime, limit: int) -> dict[str, int]:
    """Return consecutive off-story analyses per trend up to and including evaluation time T, at most `limit`.

    Args:
        db: Processor database.
        trend_ids: Trends to read.
        evaluated_at: Evaluation time T of the current run.
        limit: Maximum analyses read per trend.

    Returns:
        Consecutive off-story count per trend ID.
    """

    pipeline = [
        {"$match": {"trend_id": {"$in": trend_ids}, "evaluated_at": {"$lte": evaluated_at}}},
        {"$sort": {"evaluated_at": -1}},
        {"$group": {"_id": "$trend_id", "labels": {"$push": "$on_story"}}},
        {"$project": {"labels": {"$slice": ["$labels", limit]}}},
    ]
    return {row["_id"]: off_story_streak(row["labels"]) for row in db[TREND_ANALYSES].aggregate(pipeline)}


def _aware(value: datetime | None) -> datetime | None:
    """Normalize stored naive timestamps to UTC."""

    if value is None:
        return None
    return value if value.tzinfo else value.replace(tzinfo=timezone.utc)


class AnalyzeTrendsStep:
    """Analyze open trends touched by this run, several LLM requests at once, writing each result in trend order so retries only cover what is left."""

    def __init__(self, settings: Settings,
                 analyzer_factory: Callable[[LLMSettings], TrendAnalyzer] = build_trend_analyzer) -> None:
        """Wire dependencies.

        Args:
            settings: Processor settings.
            analyzer_factory: Builds the trend analyzer; tests inject a fake.
        """

        self._settings = settings
        self._factory = analyzer_factory
        self._analyzer: TrendAnalyzer | None = None

    def __call__(self, job_input: JobInput, context: StepContext) -> StepResult:
        """Analyze open trends updated by EVALUATE_TRENDS in this run.

        Args:
            job_input: Evaluation time and parameters.
            context: Job context.

        Returns:
            Counters of analyzed, newly named (`trends_identity_locked`), reused, refused, incomplete trends, risk levels, token usage and cache hits;
            output `skipped_reason: LLM_NOT_CONFIGURED` when no LLM is configured.
        """

        counts = {"trends_analyzed": 0, "trends_identity_locked": 0, "trends_reused": 0, "trends_reanalysis_requested": 0, "trends_skipped_manual": 0, "trends_refused": 0, "trends_incomplete": 0,
                  "trends_content_kept_off_story": 0, "trends_ended_story_drifted": 0, "topics_name_locked": 0,
                  "llm_input_tokens": 0, "llm_output_tokens": 0, "llm_cache_hits": 0}
        if job_input.parameters.analysis_mode != "full":
            return StepResult(counts, {"skipped_reason": "ANALYSIS_MODE_" + job_input.parameters.analysis_mode.upper()})
        llm = self._settings.llm
        if llm is None:
            return StepResult(counts, {"skipped_reason": "LLM_NOT_CONFIGURED"})
        identity, run_id = trend_identity_of(llm), context.run_id
        target = self._settings.mongo
        with connect(target) as client:
            db = client[target.database]
            trends = list(db[TRENDS].find(
                {"last_run_id": run_id, "status": {"$in": sorted(OPEN_TREND_STATUSES)}},
                projection={"topic_id": 1, "title": 1, "name_locked_run_id": 1, "status": 1, "created_at": 1, "evidence_document_ids": 1, "analysis": 1,
                            "wave": 1, "waves": 1, "dynamics": 1, "reanalyze_requested_at": 1, "identity": 1, "story_events": 1},
            ).sort("_id", 1))
            topic_ids = sorted({trend["topic_id"] for trend in trends})
            topics = {row["_id"]: row for row in db[TOPICS].find(
                {"_id": {"$in": topic_ids}}, projection={"name": 1, "name_override": 1, "name_lock": 1, "keywords": 1, "analysis": 1,
                                         "hidden": 1, "category_override": 1})}
            obs_ids = [observation_id(run_id, trend["_id"]) for trend in trends]
            observations = {row["trend_id"]: row for row in db[TREND_OBSERVATIONS].find(
                {"_id": {"$in": obs_ids}}, projection={"trend_id": 1, "detection": 1, "sources": 1})}

            def members(topic_id: str) -> Callable[[str], set[str]]:
                return lambda run: {row["document_id"] for row in db[ASSIGNMENTS].find(
                    {"run_id": run, "topic_id": topic_id}, projection={"document_id": 1})}

            analyzer = self._get_analyzer(llm)
            # Decide on the caller's thread which trends need the LLM; only the requests run in parallel.
            work: list[tuple[dict, str]] = []
            for trend in trends:
                context.checkpoint()
                if manual_gate(topics.get(trend["topic_id"]), datetime.now(timezone.utc)).suppressed:
                    counts["trends_skipped_manual"] += 1
                    continue
                analysis = trend.get("analysis")
                requested = reanalysis_requested(trend)
                counts["trends_reanalysis_requested"] += requested
                if not requested and not needs_analysis(analysis, identity, run_id, members(trend["topic_id"]), llm.reanalyze_jaccard):
                    counts["trends_reused"] += 1
                    self._count(counts, analysis)
                    continue
                work.append((trend, "requested" if requested else "new or changed"))

            cache = AnalysisCache(db[LLM_ANALYSIS_CACHE], enabled=llm.cache)

            def analyze(entry: tuple[dict, str]) -> tuple[TrendAnalyzerResult, bool]:
                trend = entry[0]
                trend_input = self._input(db, trend, topics.get(trend["topic_id"], {}), observations.get(trend["_id"], {}), run_id)
                return cache.analyze(TREND_KIND, identity.key, render_trend_evidence(trend_input), lambda: analyzer.analyze(trend_input),
                                     encode_trend, decode_trend, fresh=entry[1] == "requested")

            # Results arrive in trend order, so every write happens in the same order as a sequential run.
            for (trend, reason), (result, cache_hit) in ordered_map(work, analyze, concurrency=llm.concurrency, before_submit=context.checkpoint):
                stored = trend_analysis_document(result, identity, run_id=run_id)
                topic = topics.get(trend["topic_id"], {})
                topic_name = topic_display_name(topic)
                # A trend is named by its topic (plan v0.9.1 3.17); `trends.identity` stays anchored at the opening story.
                stored["title"], named_now, lock_topic = trend_name(trend, stored, topic)
                story, trend_set = trend.get("identity"), {"analysis": stored, "title": stored["title"]}
                if named_now:
                    trend_set["name_locked_run_id"] = run_id
                if lock_topic and topic:
                    self._lock_topic_name(db, topic, stored["title"], trend_id=trend["_id"], run_id=run_id)
                    counts["topics_name_locked"] += 1
                events = merge_story_events(trend.get("story_events"), stored, run_id=run_id, evaluated_at=job_input.evaluated_at)
                if events is not None:
                    trend_set["story_events"] = events
                if not story:
                    story = locked_identity(stored, topic_name, run_id=run_id, evaluated_at=job_input.evaluated_at)
                    if story:
                        trend_set["identity"] = story
                        counts["trends_identity_locked"] += 1
                stored["identity_locked_run_id"] = story["run_id"] if story else None
                # Kept off-story content must not bring back an older name than the one chosen above.
                published = keep_story_content(stored, trend.get("analysis"), run_id=run_id) | {"title": stored["title"]}
                trend_set["analysis"] = published
                counts["trends_content_kept_off_story"] += published["off_story_content"] is not None
                db[TRENDS].update_one({"_id": trend["_id"]}, {"$set": trend_set})
                db[TREND_ANALYSES].replace_one({"_id": f"{trend['_id']}:{run_id}"}, trend_history_record(
                    trend, stored, run_id=run_id, evaluated_at=job_input.evaluated_at,
                    namespace=job_input.parameters.topic_namespace, reason=reason), upsert=True)
                clear_reanalysis(db[TRENDS], trend)
                counts["trends_analyzed"] += 1
                logger.info("trend analyzed", extra={"run_id": run_id, "step": "ANALYZE_TRENDS", "trend_id": trend["_id"], "title": stored.get("title"),
                                                     "risk": stored.get("risk"), "reason": reason, "cache_hit": cache_hit,
                                                     "input_tokens": result.usage["input_tokens"], "output_tokens": result.usage["output_tokens"]})
                counts["llm_input_tokens"] += result.usage["input_tokens"]
                counts["llm_output_tokens"] += result.usage["output_tokens"]
                counts["llm_cache_hits"] += cache_hit
                self._count(counts, stored)
                context.report_progress(counts)
            context.checkpoint()
            counts["trends_ended_story_drifted"] = len(end_drifted_trends(db, run_id=run_id, evaluated_at=job_input.evaluated_at))
        logger.info("trends analyzed", extra={"run_id": run_id, "step": "ANALYZE_TRENDS", "counts": counts})
        return StepResult(counts, {"identity_key": identity.key, "model": identity.model})

    @staticmethod
    def _lock_topic_name(db: Database, topic: dict, name: str, *, trend_id: str, run_id: str) -> None:
        """Lock a topic under the name its trend took, so the LLM no longer renames it (plan v0.9.1 3.18).

        The analysis name is set too, so the topic shows the locked name at once, before it is analyzed again.

        Args:
            db: Processor database.
            topic: Topic document as read by the step.
            name: Name to lock.
            trend_id: Trend that took the name.
            run_id: Run that locked it.
        """

        update = {"name_lock": {"name": name, "run_id": run_id, "trend_id": trend_id}}
        if topic.get("analysis"):
            update["analysis.name"] = name
        db[TOPICS].update_one({"_id": topic["_id"]}, {"$set": update})
        topic["name_lock"] = update["name_lock"]
        logger.info("topic name locked", extra={"run_id": run_id, "step": "ANALYZE_TRENDS", "topic_id": topic["_id"],
                                                "trend_id": trend_id, "topic_name": name})

    @staticmethod
    def _count(counts: dict[str, int], analysis: dict) -> None:
        """Add one stored trend analysis to the outcome counters."""

        statuses = [analysis.get("description_status"), *analysis.get("judgement_status", {}).values()]
        if "REFUSED" in statuses:
            counts["trends_refused"] += 1
        if analysis.get("description_status") == "INCOMPLETE":
            counts["trends_incomplete"] += 1
        if analysis.get("risk"):
            key = f"trends_risk_{analysis['risk'].lower()}"
            counts[key] = counts.get(key, 0) + 1

    @staticmethod
    def _input(db: Database, trend: dict, topic: dict, observation: dict, run_id: str) -> TrendInput:
        """Assemble topic context, detection snapshot, locked story and chronological evidence posts for one trend.

        The story locked by this same run is left out, so retrying the run that named the trend sends the same
        evidence as the first attempt (and hits the analysis cache).
        """

        story = trend.get("identity")
        if story and story.get("run_id") == run_id:
            story = None

        topic_analysis = topic.get("analysis") or {}
        topic_name = topic_display_name(topic) or trend.get("title") or trend["_id"]
        ids = list(dict.fromkeys(trend.get("evidence_document_ids", [])))
        rows = list(db[DOCUMENTS].find({"_id": {"$in": ids}}, projection={"content_item_id": 1, "analysis_text": 1, "published_at": 1, "source": 1}))
        order = {doc_id: idx for idx, doc_id in enumerate(ids)}
        # Sort chronologically when dated so the model derives accurate key events; undated posts follow in original order.
        rows.sort(key=lambda row: (row.get("published_at") is None, _aware(row.get("published_at")) or datetime.max.replace(tzinfo=timezone.utc),
                                   order.get(row["_id"], 0)))
        posts = [TrendEvidencePost(_aware(row.get("published_at")), str(row.get("source") or "unknown"),
                                   row.get("analysis_text") or "", document_id=str(row["_id"]))
                 for row in rows if row.get("analysis_text")]
        item_ids = [row["content_item_id"] for row in rows if isinstance(row.get("content_item_id"), str)]
        raw_comments = [
            entry
            for item_comments in comments_for_items(db[COMMENTS], item_ids).values()
            for entry in item_comments
        ]
        raw_comments.sort(key=lambda c: (-(c.get("likes") or 0), str(c.get("external_id") or "")))
        prompt_comments = [
            TrendComment(source=str(c.get("source") or "unknown"), text=str(c.get("text") or ""), likes=c.get("likes"))
            for c in raw_comments[:MAX_PROMPT_COMMENTS]
        ]
        keywords = [(entry["term"], entry["weight"]) for entry in topic.get("keywords", [])]
        return TrendInput(
            trend_id=trend["_id"],
            topic_name=topic_name,
            topic_summary=topic_analysis.get("summary"),
            topic_scope=topic_analysis.get("scope"),
            keywords=keywords,
            status=trend.get("status", "CANDIDATE"),
            created_at=_aware(trend.get("created_at")),
            detection=observation.get("detection"),
            sources=observation.get("sources") or {},
            posts=posts,
            wave=trend.get("wave"),
            waves=trend.get("waves") or (),
            dynamics=trend.get("dynamics"),
            identity={"title": story.get("title"), "summary": story.get("summary")} if story else None,
            # Events this run added are left out, so a retried run sends the same input and hits the cache.
            story_events=[{"date": event.get("date"), "text": event.get("text")} for event in trend.get("story_events") or []
                          if event.get("first_seen_run_id") != run_id],
            comments=prompt_comments,
        )

    def _get_analyzer(self, settings: LLMSettings) -> TrendAnalyzer:
        """Build the trend analyzer on first use."""

        if self._analyzer is None:
            self._analyzer = self._factory(settings)
        return self._analyzer
