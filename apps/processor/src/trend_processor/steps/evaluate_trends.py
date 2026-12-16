"""EVALUATE_TRENDS: observe every topic at T, detect unusual attention, then create or advance its trend episode.

Trend detection (seasonal baseline + Poisson z-score, `processing/detection.py`) alone decides whether
a new episode opens; the v0.2 topic status and lifecycle signals are still computed and stored. Episodes
that are already open move with lifecycle v1 (6-hour directions) or v2 (24-hour share against the
pre-trend share, ADR-0019), per the run's `lifecycle.mode`; a v2 trend that ended within `revive_days`
heats up again as its next wave instead of a new trend.
"""

from __future__ import annotations

import logging
import uuid
from collections import Counter, defaultdict
from dataclasses import dataclass, replace
from datetime import datetime, timedelta, timezone

from pymongo import ReplaceOne, UpdateOne
from pymongo.database import Database

from trend_processor.config import Settings
from trend_processor.processing.baseline_bertrend import classify_signals
from trend_processor.processing.detection import (
    GENERAL_SCOPE,
    TRUE,
    detect_windows,
    window_totals,
)
from trend_processor.processing.dynamics import (
    empty_trend_dynamics,
    engagement_summary,
    trend_dynamics,
)
from trend_processor.processing.lifecycle import (
    CLOSED_TREND_STATUSES,
    OPEN_TREND_STATUSES,
    LifecycleState,
    WaveRecord,
    effective_end_level,
    evaluate_topic,
    inactive_streak_after,
    max_wave_peak_share,
    next_trend_state,
    next_trend_status,
    normalize_trend_status,
    open_trend,
)
from trend_processor.processing.manual import USER, dismissed_by_user, manual_gate
from trend_processor.processing.signals import (
    Member,
    TopicSignals,
    compute_signals,
    episode_signals,
    lifecycle_shares,
    share_between,
    window_index,
)
from trend_processor.processing.topic_status import ARCHIVED, topic_status
from trend_processor.processing.trend_analysis import (
    OFF_STORY_LEVELS,
    ON_STORY_END_MIN,
    ON_STORY_END_STREAK,
    off_story_probability,
)
from trend_processor.steps.base import StepContext, StepResult
from trend_processor.storage.mongo import OBSERVATIONS, connect
from trend_processor.storage.observations import latest_metrics
from trend_processor.storage.processing import (
    ASSIGNMENTS,
    RUN_DOCUMENTS,
    TOPIC_ANALYSES,
    TOPIC_OBSERVATIONS,
    TOPICS,
    TREND_ANALYSES,
    TREND_OBSERVATIONS,
    TRENDS,
    collection_start,
    item_channels,
    population_collection_start,
)
from trend_processor.worker.schemas import (
    DetectionParameters,
    JobInput,
    ProcessingParameters,
    ScoreParameters,
)

logger = logging.getLogger("trend_processor.steps.evaluate_trends")
OBSERVATION_NAMESPACE = uuid.UUID("0f9a7d42-6c1b-4f3e-8a55-3d2c1b0e9f74")
EVIDENCE_DOCUMENTS = 10
# Topic representatives outside the episode kept as background for the trend analysis.
EVIDENCE_CONTEXT = 2
# At most this many episode posts per channel, so one prolific page does not fill the evidence.
EVIDENCE_PER_CHANNEL = 2


def observation_id(run_id: str, subject_id: str) -> str:
    """Return the deterministic ID of an observation or trend created by a run."""

    return str(uuid.uuid5(OBSERVATION_NAMESPACE, f"{run_id}:{subject_id}"))


@dataclass(frozen=True)
class TrendState:
    """A trend as it was before this run.

    Attributes:
        id: Trend ID.
        topic_id: Topic ID.
        status: Status before this run.
        inactive_streak: Inactive streak before this run.
        created_at: Evaluation time the trend was created at.
        lifecycle: Lifecycle v2 state before this run; None for a trend that never ran v2.
        scope_before_open: Topic scope analyzed before the trend opened (`GENERAL` marks a container topic,
            ADR-0027); None when the topic was new or the trend predates the field.
        container_at_open: Whether the topic counted as a container when the trend opened, under the run's
            `container_rule`; None on trends that predate the field, which fall back to `scope_before_open`.
        latest_score: Stored TrendScore fields before this run; kept when the topic has no documents in this run.
        on_story: Calibrated `on_story` label from the latest prior trend analysis, or None.
        on_story_probabilities: Raw `on_story` choice probabilities from the latest prior trend analysis, or None.
    """

    id: str
    topic_id: str
    status: str
    inactive_streak: int
    created_at: datetime | None = None
    lifecycle: LifecycleState | None = None
    scope_before_open: str | None = None
    container_at_open: bool | None = None
    latest_score: dict | None = None
    on_story: str | None = None
    on_story_probabilities: dict[str, float] | None = None

    @property
    def container(self) -> bool:
        """Whether the trend opened inside a container topic; older trends use the raw scope before opening."""

        if self.container_at_open is not None:
            return self.container_at_open
        return self.scope_before_open == GENERAL_SCOPE


def trends_before_run(db: Database, run_id: str, namespace: str | None = None
                      ) -> tuple[dict[str, TrendState], set[str], dict[str, TrendState]]:
    """Return open trends per topic, topics with closed trends and the latest ended trend per topic, as before this run.

    A retried step sees the same state: trends created by this run are ignored and trends it
    already advanced expose their `*_before` fields.

    Args:
        db: Processor database.
        run_id: Current run.
        namespace: Trend namespace (lab series); None in production, which also matches trends without one.

    Returns:
        Open trend per topic ID, topic IDs that had an ended or dismissed trend, and the most recently ended
        trend per topic (the trend lifecycle v2 may revive).
    """

    open_by_topic: dict[str, TrendState] = {}
    closed_topics: set[str] = set()
    ended_by_topic: dict[str, TrendState] = {}
    # Include legacy PEAKED status so pre-rename trends still advance seamlessly into STABLE.
    query = {"$or": [{"status": {"$in": sorted(OPEN_TREND_STATUSES | CLOSED_TREND_STATUSES | {"PEAKED"})}}, {"last_run_id": run_id}],
             "namespace": namespace}
    for row in db[TRENDS].find(query):
        if row.get("created_by_run_id") == run_id:
            continue
        if dismissed_by_user(row):
            # A user's dismissal is final for runs, even when this run advanced the trend before (retry).
            closed_topics.add(row["topic_id"])
            continue
        mine = row.get("last_run_id") == run_id
        status = normalize_trend_status(row["status_before"] if mine else row["status"])
        streak = row["inactive_streak_before"] if mine else row.get("inactive_streak", 0)
        lifecycle = LifecycleState.from_document((row.get("lifecycle_before") or {}) if mine else row)
        analysis = row.get("analysis") or {}
        state = TrendState(row["_id"], row["topic_id"], status, streak, _aware(row.get("created_at")), lifecycle,
                           row.get("scope_before_open"), row.get("container_at_open"), row.get("latest_score"),
                           analysis.get("on_story"), analysis.get("on_story_probabilities"))
        if status in OPEN_TREND_STATUSES:
            open_by_topic[row["topic_id"]] = state
        elif status in CLOSED_TREND_STATUSES:
            closed_topics.add(row["topic_id"])
            previous = ended_by_topic.get(row["topic_id"])
            if status == "ENDED" and lifecycle and lifecycle.ended_at and (
                    previous is None or previous.lifecycle.ended_at < lifecycle.ended_at):
                ended_by_topic[row["topic_id"]] = state
    return open_by_topic, closed_topics, ended_by_topic


def _aware(value: datetime | None) -> datetime | None:
    """Treat naive times from MongoDB as UTC."""

    return value.replace(tzinfo=timezone.utc) if value is not None and value.tzinfo is None else value


def previous_directions(db: Database, topic_ids: list[str], evaluated_at: datetime, limit: int) -> dict[str, list[str]]:
    """Return directions of the latest earlier observations per topic, newest first.

    Args:
        db: Processor database.
        topic_ids: Topics.
        evaluated_at: Evaluation time T; only earlier observations count.
        limit: Maximum directions per topic.

    Returns:
        Directions per topic ID.
    """

    pipeline = [
        {"$match": {"topic_id": {"$in": topic_ids}, "observed_at": {"$lt": evaluated_at}}},
        {"$sort": {"observed_at": -1}},
        {"$group": {"_id": "$topic_id", "directions": {"$push": "$direction"}}},
        {"$project": {"directions": {"$slice": ["$directions", limit]}}},
    ]
    return {row["_id"]: row["directions"] for row in db[TOPIC_OBSERVATIONS].aggregate(pipeline)} if topic_ids else {}


def general_streak(scopes: list[str | None]) -> int:
    """Count the GENERAL scopes at the start of a newest-first list of analysis scopes.

    Args:
        scopes: Scopes of a topic's latest analyses, newest first.

    Returns:
        Number of consecutive latest analyses scoped GENERAL.
    """

    streak = 0
    for scope in scopes:
        if scope != GENERAL_SCOPE:
            break
        streak += 1
    return streak


def analyses_before(db: Database, topic_id: str, evaluated_at: datetime, limit: int) -> list[dict]:
    """Return the topic's latest analyses before T, newest first, ignoring analyses written by this run.

    Args:
        db: Processor database.
        topic_id: Topic.
        evaluated_at: Evaluation time T of the run opening a trend.
        limit: Maximum analyses returned.

    Returns:
        Analyses with `scope` and `scope_probabilities`; empty when the topic had none before this run (a new topic).
    """

    return list(db[TOPIC_ANALYSES].find({"topic_id": topic_id, "evaluated_at": {"$lt": evaluated_at}},
                                        projection={"scope": 1, "scope_probabilities": 1},
                                        sort=[("evaluated_at", -1)], limit=limit))


def is_container(analyses: list[dict], *, rule: str, min_probability: float, min_streak: int) -> bool:
    """Decide whether a topic was a container (GENERAL) before its trend opened (ADR-0027, plan v0.8 V8).

    Args:
        analyses: The topic's analyses before opening, newest first (`analyses_before`).
        rule: `latest` trusts the newest analysis; `confident` also needs its GENERAL probability to reach
            `min_probability`, or the newest `min_streak` analyses to all be GENERAL.
        min_probability: GENERAL probability that makes one analysis enough under `confident`.
        min_streak: GENERAL analyses in a row that are enough under `confident`.

    Returns:
        True when the topic counts as a container; False for a new topic or one not scoped GENERAL.
    """

    if not analyses or analyses[0].get("scope") != GENERAL_SCOPE:
        return False
    if rule == "latest":
        return True
    probability = (analyses[0].get("scope_probabilities") or {}).get(GENERAL_SCOPE)
    if probability is not None and probability >= min_probability:
        return True
    newest = analyses[:min_streak]
    return len(newest) == min_streak and all(row.get("scope") == GENERAL_SCOPE for row in newest)


def container_fields(db: Database, topic_id: str, evaluated_at: datetime, detection: DetectionParameters) -> dict:
    """Return the scope before opening and the container decision stored on a new trend.

    Args:
        db: Processor database.
        topic_id: Topic the trend opens on.
        evaluated_at: Evaluation time T of the opening run.
        detection: The run's detection parameters (`container_rule` and its thresholds).

    Returns:
        `scope_before_open` (None for a new topic) and `container_at_open`.
    """

    analyses = analyses_before(db, topic_id, evaluated_at, max(detection.container_min_streak, 1))
    return {"scope_before_open": analyses[0].get("scope") if analyses else None,
            "container_at_open": is_container(analyses, rule=detection.container_rule,
                                              min_probability=detection.container_min_probability,
                                              min_streak=detection.container_min_streak)}


def is_recent_general_container(
    db: Database,
    topic_id: str,
    evaluated_at: datetime,
    analyzed_at: datetime | None,
    detection: DetectionParameters,
) -> bool:
    """Return whether a topic was recently a GENERAL container before or around the current analysis.

    Checks both the window immediately before `evaluated_at` and before `analyzed_at` (handling
    reused EVENT analyses that flipped out of a GENERAL container on an earlier run), plus whether
    at least two of the last five prior analyses were GENERAL (plan v0.9.18).
    """

    if container_fields(db, topic_id, evaluated_at, detection).get("container_at_open"):
        return True
    if analyzed_at is not None and analyzed_at < evaluated_at:
        if container_fields(db, topic_id, analyzed_at, detection).get("container_at_open"):
            return True
    recent = analyses_before(db, topic_id, evaluated_at, 5)
    return sum(1 for row in recent if row.get("scope") == GENERAL_SCOPE) >= 2


def general_streaks(db: Database, topic_ids: list[str], evaluated_at: datetime, limit: int) -> dict[str, int]:
    """Return how many of each topic's latest analyses up to T were GENERAL in a row, at most `limit`.

    Analyses come from the `topic_analyses` history (one per topic and run that analyzed it), so a topic
    whose members did not change adds no analysis and keeps its streak.

    Args:
        db: Processor database.
        topic_ids: Topics.
        evaluated_at: Evaluation time T; analyses of this run (written by ANALYZE_TOPICS) count.
        limit: Maximum analyses read per topic.

    Returns:
        GENERAL streak per topic ID; topics without analyses are absent.
    """

    if not topic_ids:
        return {}
    pipeline = [
        {"$match": {"topic_id": {"$in": topic_ids}, "evaluated_at": {"$lte": evaluated_at}}},
        {"$sort": {"evaluated_at": -1}},
        {"$group": {"_id": "$topic_id", "scopes": {"$push": "$scope"}}},
        {"$project": {"scopes": {"$slice": ["$scopes", limit]}}},
    ]
    return {row["_id"]: general_streak(row["scopes"]) for row in db[TOPIC_ANALYSES].aggregate(pipeline)}


def off_story_streak(labels: list[str | None]) -> int:
    """Count consecutive off-story (`DRIFTED`/`ABSORBED`) labels at the start of a newest-first list.

    Args:
        labels: `on_story` labels of a trend's latest analyses, newest first.

    Returns:
        Number of consecutive latest analyses marked `DRIFTED` or `ABSORBED`.
    """

    streak = 0
    for label in labels:
        if label not in OFF_STORY_LEVELS:
            break
        streak += 1
    return streak


def off_story_streaks(db: Database, trend_ids: list[str], evaluated_at: datetime, limit: int) -> dict[str, int]:
    """Return how many of each trend's latest prior analyses were `DRIFTED`/`ABSORBED` in a row, at most `limit`.

    Args:
        db: Processor database.
        trend_ids: Open trends currently marked off-story.
        evaluated_at: Evaluation time T; only earlier analyses count (ANALYZE_TRENDS runs after this step).
        limit: Maximum analyses read per trend.

    Returns:
        Consecutive off-story count per trend ID.
    """

    if not trend_ids:
        return {}
    pipeline = [
        {"$match": {"trend_id": {"$in": trend_ids}, "evaluated_at": {"$lt": evaluated_at}}},
        {"$sort": {"evaluated_at": -1}},
        {"$group": {"_id": "$trend_id", "labels": {"$push": "$on_story"}}},
        {"$project": {"labels": {"$slice": ["$labels", limit]}}},
    ]
    return {row["_id"]: off_story_streak(row["labels"]) for row in db[TREND_ANALYSES].aggregate(pipeline)}


def window_series(members: list[Member], evaluated_at: datetime, params: ProcessingParameters) -> list[int]:
    """Count members per window over the whole cluster window, oldest first (BERTrend baseline input)."""

    window = timedelta(hours=params.trend_window_hours)
    total = max(1, params.cluster_window_hours // params.trend_window_hours)
    counts = [0] * total
    for member in members:
        index = window_index(member.published_at, evaluated_at, window)
        if index is not None and index < total:
            counts[index] += 1
    return counts[::-1]


def _signals_fields(signals: TopicSignals) -> dict:
    """Map signals onto stored observation fields."""

    return {
        "direction": signals.direction, "items": signals.items, "previous_items": signals.previous_items,
        "baseline": signals.baseline, "channels": signals.channels, "outside_channels": signals.outside_channels,
        "unknown_channel_items": signals.unknown_channel_items,
        "outside_seed_ratio": signals.outside_channels / signals.channels if signals.channels else None,
        "sources": signals.sources, "platforms": len(signals.sources), "window_counts": signals.window_counts,
    }


def _score_fields(signals: TopicSignals, score_params: ScoreParameters | None = None) -> dict:
    """Return the TrendScore, its components and active weights for storage (plan v0.8 3.5, v0.9.8 3.3)."""

    def rounded(value: float | None) -> float | None:
        return None if value is None else round(value, 4)

    fields: dict = {
        "score": rounded(signals.score), "burst": rounded(signals.burst), "velocity": rounded(signals.velocity),
        "spread": rounded(signals.spread), "coverage": rounded(signals.coverage), "engagement": rounded(signals.engagement),
    }
    if score_params is not None and score_params.complete:
        fields["weights"] = {
            "burst": score_params.w_b,
            "velocity": score_params.w_v,
            "spread": score_params.w_s,
            "coverage": score_params.w_c if score_params.extended else None,
            "engagement": score_params.w_e if score_params.extended else None,
        }
    return fields


def interaction_medians(members: dict[str, list[Member]]) -> dict[str, float]:
    """Return the median interactions per source over every member of the run; zero medians are dropped."""

    values: dict[str, list[float]] = defaultdict(list)
    for topic_members in members.values():
        for member in topic_members:
            if member.interactions is not None:
                values[member.source].append(member.interactions)
    medians = {}
    for source, numbers in values.items():
        numbers.sort()
        middle = len(numbers) // 2
        median = numbers[middle] if len(numbers) % 2 else (numbers[middle - 1] + numbers[middle]) / 2
        if median > 0:
            medians[source] = median
    return medians


def episode_evidence(members: list[Member], *, episode_start: datetime, central: list[str], medians: dict[str, float],
                     limit: int = EVIDENCE_DOCUMENTS, context: int = EVIDENCE_CONTEXT,
                     per_channel: int = EVIDENCE_PER_CHANNEL) -> list[str]:
    """Pick the documents the trend analysis reads: posts of the episode first, a few topic representatives last.

    Topic representatives describe the whole cluster window, so a broad topic hides the event that made it trend
    (the ECCO closure inside a labour topic was 1 of 10 representatives). Episode posts are ranked by centrality
    (the topic's representative order) and then by interactions relative to their source's median; News, which
    reports no interactions, counts as typical. Each channel gives at most `per_channel` posts while others remain.

    Args:
        members: The topic's documents in this run, with document IDs.
        episode_start: Start of the window that opened the trend; later documents belong to the episode.
        central: The topic's representative and sample document IDs, most central first.
        medians: Median interactions per source over the run.
        limit: Evidence documents returned.
        context: Representatives outside the episode kept as background when the episode fills the rest.
        per_channel: Episode posts per channel before the channel cap is lifted.

    Returns:
        Up to `limit` distinct document IDs: episode posts, then background representatives.
    """

    rank = {doc: index for index, doc in enumerate(central)}

    def relative(member: Member) -> float:
        median = medians.get(member.source)
        return 1.0 if member.interactions is None or not median else member.interactions / median

    episode = [member for member in members if member.document_id and _aware(member.published_at) > episode_start]
    episode.sort(key=lambda member: (member.document_id not in rank, rank.get(member.document_id, 0), -relative(member),
                                     member.document_id))
    room = max(0, limit - context)
    chosen: list[str] = []
    used: Counter[str | None] = Counter()
    # Reserve up to 2 top-ranked episode posts per source so LLM evidence curation sees every active platform (plan v0.9.18).
    by_source: dict[str, list[Member]] = defaultdict(list)
    for member in episode:
        by_source[member.source].append(member)
    for round_idx in range(2):
        for src in sorted(by_source):
            if len(chosen) >= room:
                break
            for member in by_source[src]:
                if member.document_id in chosen:
                    continue
                if member.channel is not None and used[member.channel] >= per_channel:
                    continue
                used[member.channel] += 1
                chosen.append(member.document_id)
                break
            if round_idx == 0 and len(chosen) >= room:
                break
    for member in episode:
        if len(chosen) >= room:
            break
        if member.document_id in chosen:
            continue
        if member.channel is not None and used[member.channel] >= per_channel:
            continue
        used[member.channel] += 1
        chosen.append(member.document_id)
    for member in episode:
        if len(chosen) >= room:
            break
        if member.document_id not in chosen:
            chosen.append(member.document_id)
    background = [doc for doc in central if doc not in chosen]
    return list(dict.fromkeys(chosen + background))[:limit]


def topic_archived(topic: dict | None, evaluated_at: datetime) -> bool:
    """Return whether a topic is ARCHIVED at the evaluation time.

    Args:
        topic: Topic row with `last_seen_at`, or None when unknown.
        evaluated_at: Evaluation time T.

    Returns:
        True when the topic was last continued more than `ARCHIVED_AFTER` before T.
    """

    last_seen = (topic or {}).get("last_seen_at")
    return last_seen is not None and topic_status(_aware(last_seen), evaluated_at) == ARCHIVED


class EvaluateTrendsStep:
    """Write TopicObservation and TrendObservation records and advance trend lifecycles."""

    def __init__(self, settings: Settings) -> None:
        """Wire dependencies.

        Args:
            settings: Processor settings.
        """

        self._settings = settings

    def __call__(self, job_input: JobInput, context: StepContext) -> StepResult:
        """Evaluate topics clustered in this run plus topics with an open trend.

        Args:
            job_input: Evaluation time and parameters.
            context: Job context.

        Returns:
            Counters per topic status and trend status, plus created trends.
        """

        params, evaluated_at, run_id = job_input.parameters, job_input.evaluated_at, context.run_id
        target = self._settings.mongo
        with connect(target) as client:
            db = client[target.database]
            members, channels = self._members(db, run_id)
            medians = interaction_medians(members)
            active_sources = set(db[RUN_DOCUMENTS].distinct("source", {"run_id": run_id}))
            seed_channels = {channel.channel for channel in channels.values() if channel.seed and channel.channel}
            filtered = params.data_sources is not None or params.discovery_scope != "all"
            observed_start = None if params.coverage_start else (
                population_collection_start(db, sources=params.data_sources,
                                            seed_only=params.discovery_scope == "seed_only") if filtered else collection_start(db))
            coverage_start = params.coverage_start or observed_start or evaluated_at
            namespace = params.topic_namespace
            open_trends, closed_topics, ended_trends = trends_before_run(db, run_id, namespace)
            v2 = params.lifecycle.mode == "v2"
            if not v2:
                ended_trends = {}
            topic_ids = sorted(set(members) | set(open_trends))
            names = {row["_id"]: row for row in db[TOPICS].find({"_id": {"$in": topic_ids}},
                                                                projection={"name": 1, "last_seen_at": 1, "representative_document_ids": 1,
                                                                            "sample_document_ids": 1, "analysis.flagged": 1, "analysis.scope": 1,
                                                                            "analysis.coherence": 1, "analysis.analyzed_at": 1,
                                                                            "analysis.name": 1, "analysis.summary": 1, "name_lock": 1,
                                                                            "hidden": 1, "category_override": 1, "trend_blocked_until": 1})}
            if params.analysis_mode == "none":
                # A replay must not inherit LLM gates or descriptions from a previous full run.
                names = {topic_id: {**topic, "analysis": None} for topic_id, topic in names.items()}
            published = self._published(db, run_id)
            totals = {hours: window_totals(published, evaluated_at, hours, params.detection.baseline_days)
                      for hours in params.detection.windows_hours or (params.trend_window_hours,)}
            history = previous_directions(db, topic_ids, evaluated_at, params.lifecycle.stable_observations - 1)
            general_end = params.detection.general_end_analyses
            streaks = general_streaks(db, sorted(topic_id for topic_id in open_trends
                                                 if (names.get(topic_id, {}).get("analysis") or {}).get("scope") == GENERAL_SCOPE),
                                      evaluated_at, general_end) if general_end > 1 and params.analysis_mode != "none" else {}
            drift_streaks = off_story_streaks(
                db,
                sorted(trend.id for trend in open_trends.values() if trend.on_story in OFF_STORY_LEVELS),
                evaluated_at,
                ON_STORY_END_STREAK,
            ) if params.analysis_mode != "none" else {}
            context.checkpoint()
            baseline = classify_signals({topic_id: window_series(members.get(topic_id, []), evaluated_at, params)
                                         for topic_id in topic_ids})
            now = datetime.now(timezone.utc)
            topic_ops, trend_ops, trend_observation_ops, topic_updates = [], [], [], []
            counts: Counter[str] = Counter()
            for topic_id in topic_ids:
                signals = compute_signals(members.get(topic_id, []), evaluated_at=evaluated_at, params=params,
                                          coverage_start=coverage_start, seed_channels=seed_channels,
                                          active_sources=len(active_sources), engagement_medians=medians)
                evaluation = evaluate_topic(signals, params.lifecycle, history.get(topic_id, []))
                counts[f"topics_{evaluation.status.lower()}"] += 1
                analysis = names.get(topic_id, {}).get("analysis") or {}
                gate = manual_gate(names.get(topic_id), evaluated_at)
                scope = gate.scope_override or analysis.get("scope")
                # Under `block` a GENERAL topic never trends, also when it became GENERAL after its trend opened.
                scope_blocked = params.detection.general_scope == "block" and scope == GENERAL_SCOPE
                # An open trend ends once the LLM said GENERAL `general_end_analyses` times in a row (one flip is
                # often noise, plan v0.7 round 1); a user's GENERAL category ends it at once.
                scope_ends = scope_blocked and (general_end <= 1 or gate.scope_override == GENERAL_SCOPE
                                                or streaks.get(topic_id, 0) >= general_end)
                # A trend opened on an event inside a topic that was already GENERAL (a container) ends at the first
                # GENERAL again: the event left and the container is no trend (ADR-0027, lab drift-v07).
                state_before = open_trends.get(topic_id)
                drifted = scope_blocked and not scope_ends and state_before is not None and state_before.container
                # End an open trend when its own story drifted with high confidence or on consecutive off-story runs (plan v0.9 3.10).
                story_drifted = (
                    params.analysis_mode != "none"
                    and state_before is not None
                    and state_before.on_story in OFF_STORY_LEVELS
                    and (
                        off_story_probability(state_before.on_story_probabilities) >= ON_STORY_END_MIN
                        or drift_streaks.get(state_before.id, 0) >= ON_STORY_END_STREAK
                    )
                )
                detection = detect_windows(members.get(topic_id, []), evaluated_at=evaluated_at,
                                           trend_window_hours=params.trend_window_hours, params=params.detection,
                                           totals=totals, flagged=analysis.get("flagged"), scope=scope)
                counts[f"detections_{detection.decision.lower()}"] += 1
                # Human decisions win: a hidden, NOISE or recently dismissed topic opens no trend (plan v0.4 section 3.7).
                opens = detection.decision == TRUE and gate.may_open
                analyzed_at_val = _aware(analysis.get("analyzed_at")) if isinstance(analysis.get("analyzed_at"), datetime) else None
                if (opens and state_before is None and params.analysis_mode != "none"
                        and analysis.get("coherence") in ("MIXED", "INCOHERENT")
                        and is_recent_general_container(db, topic_id, evaluated_at, analyzed_at_val, params.detection)):
                    # Block a MIXED/INCOHERENT former GENERAL container from hijacking a trend slot (plan v0.9.18).
                    opens = False
                    counts["topics_blocked_mixed_container"] += 1
                if detection.decision == TRUE and not gate.may_open:
                    logger.info("detection held back by a manual decision", extra={"run_id": run_id, "step": "EVALUATE_TRENDS", "topic_id": topic_id,
                                                                                    "topic": names.get(topic_id, {}).get("name"), "suppressed": gate.suppressed})
                counts["topics_suppressed_manual"] += gate.suppressed
                state = open_trends.get(topic_id)
                streak = inactive_streak_after(state.inactive_streak if state else 0, signals)
                lifecycle: LifecycleState | None = None
                topic_share_24h: float | None = None
                revive_blocked = False
                if v2:
                    member_times = [_aware(member.published_at) for member in members.get(topic_id, [])]
                    share, pre_trend = lifecycle_shares(member_times, published, evaluated_at)
                    topic_share_24h = share
                    ended = ended_trends.get(topic_id) if state is None and topic_id in members and gate.may_open and not scope_blocked else None
                    if ended is not None and params.analysis_mode != "none" and ended.on_story in OFF_STORY_LEVELS:
                        # Do not revive or immediately spawn a duplicate trend on a topic whose prior trend drifted
                        # until the topic has been re-analyzed cleanly after the drift ended (plan v0.9.18).
                        ended_at = ended.lifecycle.ended_at if ended.lifecycle else None
                        analyzed_at = _aware(analysis.get("analyzed_at")) if isinstance(analysis.get("analyzed_at"), datetime) else None
                        has_stale_lock = bool((names.get(topic_id) or {}).get("name_lock"))
                        cooldown_elapsed = ended_at is None or (evaluated_at - ended_at >= timedelta(hours=24))
                        reanalyzed_after = ended_at is None or (analyzed_at is not None and analyzed_at > ended_at)
                        counts["trends_revive_blocked_drifted"] += 1
                        ended = None
                        if has_stale_lock or not (cooldown_elapsed and reanalyzed_after):
                            revive_blocked = True
                    previous = state or ended
                    if previous is not None:
                        before = previous.lifecycle or _from_v1(previous, member_times, published, evaluated_at, share)
                        lifecycle, reasons = next_trend_state(before, share, evaluated_at, params.lifecycle, opens=opens)
                        state = previous
                        if ended is not None and lifecycle.status == "ENDED":
                            # Still ended: keep the lowest share for a later revival, no trend observation.
                            trend_ops.append(UpdateOne({"_id": ended.id, "dismissed_by": {"$ne": USER}}, {"$set": {
                                **lifecycle.to_document(), "lifecycle_before": before.to_document(), "status_before": "ENDED",
                                "inactive_streak_before": ended.inactive_streak, "last_run_id": run_id}}))
                            lifecycle = None
                    elif opens and not revive_blocked:
                        lifecycle, reasons = open_trend(evaluated_at, share, pre_trend), ["TREND_CREATED"]
                    status = lifecycle.status if lifecycle else None
                else:
                    status, reasons = next_trend_status(state.status if state else None, evaluation, inactive_streak=streak,
                                                        params=params.lifecycle, opens=opens)
                unlock_topic_name = False
                if gate.suppressed and state is not None and status is not None and status != "ENDED":
                    # The topic was hidden or set to NOISE by a user while its trend was open.
                    status, reasons = "DISMISSED", ["MANUAL_HIDDEN"]
                    if lifecycle is not None:
                        lifecycle = replace(lifecycle, status="DISMISSED")
                elif (scope_ends or drifted) and state is not None and status in OPEN_TREND_STATUSES:
                    # The topic was re-analyzed as GENERAL while its trend was open (topic drift, plan v0.7 T3).
                    status, reasons = "ENDED", ["SCOPE_GENERAL" if scope_ends else "TOPIC_DRIFTED"]
                    counts["trends_ended_scope_general" if scope_ends else "trends_ended_topic_drifted"] += 1
                    unlock_topic_name = True
                    if lifecycle is not None:
                        lifecycle = replace(lifecycle, status="ENDED", ended_at=evaluated_at, dip_share=None)
                elif story_drifted and state is not None and status in OPEN_TREND_STATUSES:
                    # The trend's evidence drifted off its locked story even if the topic stayed EVENT (plan v0.9 3.10).
                    status, reasons = "ENDED", ["STORY_DRIFTED"]
                    counts["trends_ended_story_drifted"] += 1
                    unlock_topic_name = True
                    if lifecycle is not None:
                        lifecycle = replace(lifecycle, status="ENDED", ended_at=evaluated_at, dip_share=None)
                elif state is not None and status in OPEN_TREND_STATUSES and topic_archived(names.get(topic_id), evaluated_at):
                    # Topic lifecycle reaches its trends (plan v0.8 section 3.9, ADR-0033): an ARCHIVED topic keeps no open trend.
                    status, reasons = "ENDED", ["TOPIC_ARCHIVED"]
                    counts["trends_ended_topic_archived"] += 1
                    if lifecycle is not None:
                        lifecycle = replace(lifecycle, status="ENDED", ended_at=evaluated_at, dip_share=None)
                elif scope_blocked and state is not None and status in OPEN_TREND_STATUSES:
                    # GENERAL not confirmed yet: the trend stays open until the next analysis.
                    counts["trends_kept_scope_general"] += 1
                trend_id = None
                if status is not None:
                    created = state is None
                    # Lab series replayed over the same runs keep their own trends (production has no namespace).
                    key = f"trend:{namespace}:{topic_id}" if namespace else f"trend:{topic_id}"
                    trend_id = observation_id(run_id, key) if created else state.id
                    if created and topic_id in closed_topics:
                        reasons = [*reasons, "REVIVED"]
                    counts["trends_created"] += created
                    counts[f"trends_{status.lower()}"] += 1
                    before_status = None if created else state.status
                    if created or before_status != status:
                        logger.info("trend opened" if created else "trend changed state",
                                    extra={"run_id": run_id, "step": "EVALUATE_TRENDS", "trend_id": trend_id, "topic_id": topic_id,
                                           "topic": names.get(topic_id, {}).get("name"), "status_before": before_status, "status": status,
                                           "reasons": reasons, "z": None if detection.z is None else round(detection.z, 2),
                                           "share_24h": round(lifecycle.share, 5) if lifecycle and lifecycle.share is not None else None})
                    topic = names.get(topic_id, {})
                    central = list(dict.fromkeys(topic.get("representative_document_ids", []) + topic.get("sample_document_ids", [])))
                    window = timedelta(hours=params.trend_window_hours)
                    episode_start = ((state.created_at if state is not None and state.created_at else evaluated_at) - window)
                    topic_members = members.get(topic_id, [])
                    # The score covers the whole episode (opening window to T), not only the latest window; a topic
                    # without documents in this run keeps the score and evidence it had.
                    if topic_members or state is None:
                        episode = episode_signals(topic_members, episode_start=episode_start, evaluated_at=evaluated_at,
                                                  params=params, coverage_start=coverage_start, seed_channels=seed_channels,
                                                  active_sources=len(active_sources), engagement_medians=medians)
                        score_fields, score_reasons = _score_fields(episode, params.score), episode.reasons
                        episode_fields = {"items": episode.items, "sources": episode.sources, "channels": episode.channels}
                        episode_members = [m for m in topic_members if _aware(m.published_at) > episode_start]
                        trend_engagement = engagement_summary(episode_members or topic_members)
                    else:
                        episode_fields = None
                        trend_engagement = None
                        score_fields, score_reasons = state.latest_score or _score_fields(episode_signals(
                            [], episode_start=episode_start, evaluated_at=evaluated_at, params=params,
                            coverage_start=coverage_start, seed_channels=seed_channels), params.score), ["SCORE_KEPT_NO_MEMBERS"]
                    # `title` is set once at open; ANALYZE_TRENDS replaces it with the locked story name (ADR-0027),
                    # so a drifting topic no longer renames its trend every run.
                    trend_set = {"status": status, "inactive_streak": streak, "latest_score": score_fields,
                                 "updated_at": evaluated_at, "last_run_id": run_id, "last_observed_at": evaluated_at,
                                 "z": detection.z, "written_at": now,
                                 "dynamics": (trend_dynamics(topic_members, seed_channels, evaluated_at, params.trend_window_hours)
                                              or empty_trend_dynamics(evaluated_at, params.trend_window_hours))}
                    if episode_fields is not None:
                        # Posts, platforms and channels of the whole episode for the trend list (plan v0.8 3.5).
                        trend_set["episode"] = episode_fields
                    if topic_members or state is None:
                        trend_set["engagement"] = trend_engagement
                        trend_set["evidence_document_ids"] = episode_evidence(topic_members, episode_start=episode_start,
                                                                              central=central, medians=medians)
                    if lifecycle is not None:
                        prior = (state.lifecycle if state and state.lifecycle else None)
                        historical_peak = max(lifecycle.peak_share, max_wave_peak_share(lifecycle))
                        trend_set |= {
                            **lifecycle.to_document(),
                            "end_level": effective_end_level(lifecycle.pre_trend_share, historical_peak, params.lifecycle),
                            "dip_threshold": params.lifecycle.dip_ratio * lifecycle.peak_share,
                            "lifecycle_before": prior.to_document() if prior else None,
                        }
                    if created:
                        trend_ops.append(UpdateOne({"_id": trend_id}, {"$set": {**trend_set, "status_before": None, "inactive_streak_before": 0},
                                                                        "$setOnInsert": {"topic_id": topic_id, "title": topic_at_open(topic, scope)["name"] or topic_id,
                                                                                         "created_at": evaluated_at,
                                                                                         "created_by_run_id": run_id, "analysis": None,
                                                                                         "namespace": namespace,
                                                                                         **({"scope_before_open": None, "container_at_open": False}
                                                                                            if params.analysis_mode == "none" else container_fields(db, topic_id, evaluated_at, params.detection)),
                                                                                         "topic_at_open": topic_at_open(topic, scope)}}, upsert=True))
                    else:
                        # Never overwrite a trend a user dismissed while this run was evaluating.
                        trend_ops.append(UpdateOne({"_id": trend_id, "dismissed_by": {"$ne": USER}},
                                                   {"$set": {**trend_set, "status_before": state.status,
                                                             "inactive_streak_before": state.inactive_streak}}))
                    trend_observation_ops.append(ReplaceOne({"_id": observation_id(run_id, trend_id)}, {
                        "trend_id": trend_id, "topic_id": topic_id, "run_id": run_id, "observed_at": evaluated_at, "status": status,
                        "detection": detection.to_document(), "items": signals.items, "sources": signals.sources,
                        **score_fields, "window_score": _score_fields(signals)["score"],
                        "reasons": reasons + signals.reasons + score_reasons, "wave": lifecycle.wave if lifecycle else None,
                        "share_24h": lifecycle.share if lifecycle else None,
                        "smoothed_share_24h": lifecycle.smoothed_share if lifecycle else None,
                        "written_at": now}, upsert=True))
                topic_ops.append(ReplaceOne({"_id": observation_id(run_id, topic_id)}, {
                    "topic_id": topic_id, "run_id": run_id, "observed_at": evaluated_at, "status": evaluation.status,
                    "conditions": evaluation.conditions, "reasons": evaluation.reasons, **_signals_fields(signals),
                    "share_24h": topic_share_24h,
                    "coverage_start": coverage_start, "trend_id": trend_id, "detection": detection.to_document(),
                    "evaluation": {"bertrend": baseline.get(topic_id)}, "written_at": now}, upsert=True))
                topic_set = {
                    "last_evaluated_at": evaluated_at,
                    "last_status": evaluation.status,
                    "engagement": engagement_summary(members.get(topic_id, [])),
                }
                topic_update_doc: dict = {"$set": topic_set}
                if unlock_topic_name:
                    # Clear the stale name lock and trigger fresh topic analysis after drift ends the trend (plan v0.9.18).
                    topic_set["reanalyze_requested_at"] = now
                    topic_update_doc["$unset"] = {"name_lock": ""}
                topic_updates.append(UpdateOne({"_id": topic_id}, topic_update_doc))
            context.checkpoint()
            for collection, operations in ((TOPIC_OBSERVATIONS, topic_ops), (TRENDS, trend_ops),
                                           (TREND_OBSERVATIONS, trend_observation_ops), (TOPICS, topic_updates)):
                if operations:
                    db[collection].bulk_write(operations, ordered=False)
            archived = db[TRENDS].update_many(
                {"status": {"$in": sorted(CLOSED_TREND_STATUSES)}, "namespace": namespace,
                 "updated_at": {"$lt": evaluated_at - timedelta(hours=params.max_item_age_hours)}},
                {"$set": {"status": "ARCHIVED", "archived_at": evaluated_at}}).modified_count
        result = {"topics_evaluated": len(topic_ids), "trends_archived": archived, **dict(sorted(counts.items()))}
        logger.info("trends evaluated", extra={"run_id": run_id, "step": "EVALUATE_TRENDS", "counts": result})
        return StepResult(result, {"coverage_start": coverage_start.isoformat()})

    @staticmethod
    def _published(db: Database, run_id: str) -> list[datetime]:
        """Publication times of every document selected at T (collection volume for "share" mode and lifecycle v2)."""

        published = [row["published_at"] for row in db[RUN_DOCUMENTS].find({"run_id": run_id}, projection={"published_at": 1})]
        return [moment if moment.tzinfo else moment.replace(tzinfo=timezone.utc) for moment in published]

    @staticmethod
    def _members(db: Database, run_id: str) -> tuple[dict[str, list[Member]], dict]:
        """Load this run's assignments as members per topic with their channels."""

        rows = list(db[ASSIGNMENTS].find({"run_id": run_id}, projection={"topic_id": 1, "document_id": 1, "content_item_id": 1,
                                                                         "source": 1, "published_at": 1}))
        item_ids = sorted({row["content_item_id"] for row in rows})
        channels = item_channels(db, item_ids)
        metrics_by_item = latest_metrics(db[OBSERVATIONS], item_ids)
        members: dict[str, list[Member]] = defaultdict(list)
        for row in rows:
            channel = channels.get(row["content_item_id"])
            item_metrics = metrics_by_item.get(row["content_item_id"])
            members[row["topic_id"]].append(Member(
                row["published_at"], row["source"], channel.channel if channel else None,
                item_metrics.interactions if item_metrics else None, row.get("document_id"),
                item_metrics.views if item_metrics else None,
            ))
        return dict(members), channels


def topic_at_open(topic: dict, scope: str | None) -> dict:
    """Snapshot what the topic was when its trend opened.

    The topic keeps changing (members, LLM name and scope), so the trend page needs the version that
    actually trended to explain the trend (plan v0.7 T3).

    Args:
        topic: Topic document as read by the step.
        scope: Scope the detection used (the user's category wins over the LLM's).

    Returns:
        `name`, `summary` and `scope` of the topic at opening; None where it was not analyzed yet.
    """

    analysis = topic.get("analysis") or {}
    return {"name": analysis.get("name") or topic.get("name"), "summary": analysis.get("summary"), "scope": scope}


def _from_v1(trend: TrendState, member_times: list[datetime], published: list[datetime], evaluated_at: datetime,
             share: float) -> LifecycleState:
    """Start lifecycle v2 for a trend opened under v1: freeze the pre-trend share as of its creation.

    Args:
        trend: The v1 trend before this run.
        member_times: Publication times of the topic's documents at T.
        published: Publication times of every document selected at T.
        evaluated_at: Evaluation time T.
        share: The topic's 24-hour share at T.

    Returns:
        A v2 state in the trend's status (CANDIDATE stays CANDIDATE), wave 1, peaking now.
    """

    created = trend.created_at or evaluated_at
    day = timedelta(days=1)
    pre_trend = share_between(member_times, published, created - 4 * day, created - day)
    status = trend.status if trend.status in OPEN_TREND_STATUSES else "CANDIDATE"
    return LifecycleState(status, 1, pre_trend, share, None, share, created, None, (WaveRecord(1, created, evaluated_at, share),))
