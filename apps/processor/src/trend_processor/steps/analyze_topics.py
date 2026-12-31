"""ANALYZE_TOPICS: write the identity of new topics once and keep the content of every topic current."""

from __future__ import annotations

import logging
from collections import Counter
from collections.abc import Callable, Mapping, Sequence, Set
from dataclasses import asdict, dataclass, field, replace
from datetime import datetime, timezone

from pymongo.database import Database

from trend_processor.config import LLMSettings, Settings
from trend_processor.processing.embedding import identity_of
from trend_processor.processing.event_edits import (
    EVENT_EDITS,
    shown_events,
    view_events,
    withdrawn_events,
)
from trend_processor.processing.event_filter import (
    EventFilter,
    EventVerdicts,
    LLMEventFilter,
    render_events,
    worth_recording,
)
from trend_processor.processing.llm_cache import (
    EVENT_KIND,
    PICK_KIND,
    REVIEW_KIND,
    WRITING_KIND,
    ZERO_USAGE,
    AnalysisCache,
    decode_events,
    decode_picks,
    decode_review,
    decode_writing,
    encode_events,
    encode_picks,
    encode_review,
    encode_writing,
)
from trend_processor.processing.llm_common import (
    INCOMPLETE,
    OK,
    REFUSED,
    fatal_llm_error,
)
from trend_processor.processing.manual import (
    clear_reanalysis,
    edited_by_user,
    reanalysis_requested,
)
from trend_processor.processing.parallel import ordered_map
from trend_processor.processing.post_picker import (
    CANDIDATES_PER_PLATFORM,
    LLMPostPicker,
    PostPicker,
    arrange_picks,
    choose_candidates,
    rank_members,
    render_candidates,
)
from trend_processor.processing.review_rules import NAME, NEW_TOPIC, REMOVED
from trend_processor.processing.sampling import pick
from trend_processor.processing.timeline import DISPLAY_TZ, free_places, years_in
from trend_processor.processing.topic_facets import FacetAnalyst, LLMFacetAnalyst
from trend_processor.processing.topic_inspector import (
    LLMTopicInspector,
    TopicInspector,
)
from trend_processor.processing.topic_names import LLMNameChecker, NameChecker
from trend_processor.processing.topic_review import (
    LLMTopicReviewer,
    PastKeyword,
    ReviewInput,
    ReviewResult,
    TopicReviewer,
    render_review,
    review_document,
)
from trend_processor.processing.topic_writer import (
    BACKGROUND,
    MAX_ACTIONS,
    MAX_COMMENTS,
    MAX_QUERIES,
    Comment,
    EvidencePost,
    Identity,
    LLMTopicWriter,
    TopicEvidence,
    TopicWriter,
    Writing,
    render_evidence,
    render_posts,
)
from trend_processor.processing.trend_rules import OPEN_STATUSES
from trend_processor.steps.base import JobCancelled, StepContext, StepError, StepResult
from trend_processor.steps.embed_documents import require_embedding
from trend_processor.steps.facets import FACET_COUNTERS, FacetUpdater
from trend_processor.steps.matter_check import CHECK_COUNTERS, add_usage, check_matters
from trend_processor.steps.name_check import (
    NAME_COUNTERS,
    Fitted,
    SameNameMerger,
    fit_matter,
    read_topics,
)
from trend_processor.storage.comments import comments_for_items
from trend_processor.storage.mongo import COMMENTS, DOCUMENTS, OBSERVATIONS, connect
from trend_processor.storage.observations import latest_interactions
from trend_processor.storage.processing import (
    KEYWORD_PROPOSALS,
    LLM_ANALYSIS_CACHE,
    RUN_DOCUMENTS,
    SCRAPER_KEYWORDS,
    TOPIC_ANALYSES,
    TOPICS,
    TRENDS,
    count_natural_items,
    propose_keywords,
    renewal_min_natural_items,
)
from trend_processor.storage.topic_checks import restore_checks
from trend_processor.worker.schemas import JobInput, ProcessingParameters

logger = logging.getLogger("trend_processor.steps.analyze_topics")

MAX_POSTS = 18
# What the writer reads: central posts that carry the story, and posts it never read, which the developments come from.
MAX_BASE_POSTS = 3
MAX_NEW_POSTS = 15
MAX_CENTRAL_POSTS = 5
MAX_RECENT_POSTS = 5
RECENT_CANDIDATES_PER_SOURCE = 3
SUBSTANTIVE_CHARS = 60
MAX_EVENTS = 60
MAX_ANCHORS = 3
# `analysis.review_status` before the review answered; FAILED is tried again by the next run, a refusal is final.
PENDING, FAILED = "PENDING", "FAILED"
# Flaws worth writing a topic again for, worst first. They come and go between equal calls, so the same call is repeated.
WRONG_YEAR, MISSING_EVENT, FEW_ACTIONS = "WRONG_YEAR", "MISSING_EVENT", "FEW_ACTIONS"
MAX_REWRITES = 2


def jaccard(left: set[str], right: set[str]) -> float:
    """Return the Jaccard similarity of two sets (1.0 when both are empty)."""

    union = left | right
    return len(left & right) / len(union) if union else 1.0


def writing_reason(topic: Mapping, identity_key: str, run_id: str, members: Callable[[str], set[str]], threshold: float) -> str | None:
    """Tell why a topic must be written in this run, or None when its content is still current.

    Args:
        topic: Topic document.
        identity_key: Key of the current writer (model and prompt).
        run_id: Current run.
        members: Cluster members of the topic in a given run.
        threshold: Smallest member similarity that keeps the stored content.

    Returns:
        `new`, `requested`, `model changed`, `members changed`, or None.
    """

    analysis = topic.get("analysis")
    if not topic.get("matter") or not analysis:
        return "new"
    if reanalysis_requested(topic):
        return "requested"
    if analysis.get("identity_key") != identity_key:
        return "model changed"
    if analysis.get("analyzed_run_id") == run_id:
        return None
    return "members changed" if jaccard(members(analysis.get("analyzed_run_id")), members(run_id)) < threshold else None


def has_wrong_year(evidence: TopicEvidence, identity: Identity) -> bool:
    """Tell whether an identity names a year neither the posts nor the calendar give.

    A model without a year in the posts sometimes writes the one it knows best ("Giáng sinh 2025" in December 2026). An
    identity is permanent, and a topic of the wrong year is never matched or merged with the right one.
    """

    known = {year for text in (*(post.text for post in evidence.posts), *(comment.text for comment in evidence.comments)) for year in years_in(text)}
    if evidence.latest_day:
        known.add(int(evidence.latest_day[:4]))
    return bool(years_in(f"{identity.name}\n{identity.subject}\n{identity.matter}") - known)


def flaws_of(evidence: TopicEvidence, result: Writing, verdicts: EventVerdicts | None, min_probability: float,
             *, needs_event: bool = False) -> tuple[str, ...]:
    """Return what is wrong enough with a writing to write it again.

    Args:
        evidence: What the writer read.
        result: Complete answer.
        verdicts: Answer of the event check; None when nothing was asked.
        min_probability: Probability from which the judge's answer counts.
        needs_event: An earlier attempt left a happening out, so an answer without events cannot have repaired it.

    Returns:
        `WRONG_YEAR` when a new identity names a year nothing it read gives; `MISSING_EVENT` when a writing that needs an
        event, as the first of a topic does, has none, or the summary tells a major happening no event states; `FEW_ACTIONS` when either audience has fewer than five suggestions.
    """

    empty = (needs_event or evidence.identity is None) and not new_events(evidence, result)
    missing = empty or (verdicts is not None and verdicts.missing >= min_probability)
    few = any(len(result.content[audience]["actions"]) < MAX_ACTIONS for audience in ("marketing", "social_management"))
    year = result.identity is not None and has_wrong_year(evidence, result.identity)
    return tuple(name for name, found in ((WRONG_YEAR, year), (MISSING_EVENT, missing), (FEW_ACTIONS, few)) if found)


def flaw_rank(flaws: Sequence[str]) -> tuple[bool, bool, bool]:
    """Order writings by their flaws: a wrong year stays forever, and a missing event is worse than missing suggestions."""

    return WRONG_YEAR in flaws, MISSING_EVENT in flaws, FEW_ACTIONS in flaws


def new_events(evidence: TopicEvidence, result: Writing) -> list[dict]:
    """Return the events a writing calls new; none when it read nothing new, because they were told before."""

    return [] if all(post.role == BACKGROUND for post in evidence.posts) else result.content["new_events"]


def merge_events(existing: Sequence[Mapping], new: Sequence[Mapping], *, run_id: str, evaluated_at: datetime,
                 edits: Sequence[Mapping] = ()) -> list[dict]:
    """Append new developments to a topic's timeline; recorded ones are never rewritten.

    Args:
        existing: Current `events`, oldest first. Those of this same run are replaced, so a retry adds nothing twice.
        new: Events of this analysis (`date`, `text`, `major`).
        run_id: Run that produced the analysis.
        evaluated_at: Evaluation time T.
        edits: A user's edits of the timeline. A deleted event takes no place in its day but stays recorded, so it can
            come back; a corrected one counts for its corrected day.

    Returns:
        At most `MAX_EVENTS` events; the oldest are dropped first. A day holds at most `MAX_EVENTS_PER_DAY`, whatever run
        wrote them; on a full day only a turning point gets in, in place of the oldest minor event.
    """

    kept = [dict(event) for event in existing if event.get("first_seen_run_id") != run_id]
    views = view_events(kept, edits)
    shown = [view for view in views if view is not None]
    known = {str(event.get("text", "")).casefold() for event in (*kept, *shown)}
    added = [{**event, "first_seen_run_id": run_id, "first_seen_at": evaluated_at} for event in new if event["text"].casefold() not in known]
    stay, fitted = free_places(shown, added, replace=True)
    places = {id(view) for view in stay}
    recorded = [event for event, view in zip(kept, views, strict=True) if view is None or id(view) in places]
    return [*recorded, *fitted][-MAX_EVENTS:]


def latest_development(events: Sequence[Mapping]) -> str | None:
    """Return the text of the event with the latest date; the last recorded one when none is dated."""

    if not events:
        return None
    return max(enumerate(events), key=lambda entry: (entry[1].get("date") or "", entry[0]))[1].get("text")


def choose_posts(central: Sequence[str], sample: Sequence[str], members: Sequence[Mapping], texts: Mapping[str, str]) -> list[tuple[str, str]]:
    """Choose the posts the reviewer reads: central ones, the latest per platform, then a random sample.

    Args:
        central: Representative document IDs, most central first.
        sample: Uniform random sample of document IDs.
        members: Cluster members (`document_id`, `source`, `published_at`).
        texts: Text per document ID; documents without text are skipped.

    Returns:
        Up to `MAX_POSTS` `(document_id, role)` pairs.
    """

    chosen: dict[str, str] = {}

    def add(document_id: str, role: str) -> bool:
        """Add a post that has text and is not chosen yet."""

        if len(chosen) >= MAX_POSTS or document_id in chosen or not texts.get(document_id, "").strip():
            return False
        chosen[document_id] = role
        return True

    for document_id in central[:MAX_CENTRAL_POSTS]:
        add(document_id, "representative")
    recent = recent_candidates(members)
    # Prefer a post with substance from every platform; fall back to a short one.
    served: set[str] = set()
    for minimum in (SUBSTANTIVE_CHARS, 1):
        for source, document_id in recent:
            if len(served) < MAX_RECENT_POSTS and source not in served and len(texts.get(document_id, "").strip()) >= minimum:
                if add(document_id, "recent"):
                    served.add(source)
    for document_id in sample:
        add(document_id, "sample")
    for document_id in central[MAX_CENTRAL_POSTS:]:
        add(document_id, "representative")
    for _source, document_id in recent:
        add(document_id, "recent")
    return list(chosen.items())


def reading_order(central: Sequence[str], members: Sequence[Mapping], read: Set[str], since: datetime | None,
                  seed: int) -> tuple[list[str], list[tuple[str, str]], list[str]]:
    """List the posts the writer may read, before their texts are known.

    Args:
        central: Representative document IDs, most central first.
        members: Cluster members (`document_id`, `source`, `published_at`).
        read: Posts an earlier run already gave to the writer.
        since: Evaluation time of the last writing; None when there was none.
        seed: Seed of the sample.

    Returns:
        Central posts still in the topic; the newest unread `(source, document_id)` pairs per platform; a sample of the
        other unread posts, those published since the last writing first.
    """

    held = {row["document_id"] for row in members}
    unread = sorted((row for row in members if row["document_id"] not in read), key=lambda row: row["document_id"])
    later = [row["document_id"] for row in unread if since is not None and row["published_at"] > since]
    earlier = [row["document_id"] for row in unread if since is None or row["published_at"] <= since]
    # Twice as many as needed, because some have no text worth reading.
    sample = [*pick(later, 2 * MAX_NEW_POSTS, seed), *pick(earlier, 2 * MAX_NEW_POSTS, seed)]
    return [document_id for document_id in central if document_id in held], recent_candidates(unread), sample


def choose_reading(central: Sequence[str], recent: Sequence[tuple[str, str]], sample: Sequence[str], read: Set[str],
                   texts: Mapping[str, str]) -> list[tuple[str, str]]:
    """Choose what the writer reads: a few central posts, then only posts it never read.

    A central post read before is marked `background`: it keeps the summary on the story, but gives no new development.

    Args:
        central: Central posts, most central first.
        recent: Newest unread `(source, document_id)` pairs per platform.
        sample: Other unread posts, in order of preference.
        read: Posts an earlier run already gave to the writer.
        texts: Text per document ID; documents without text are skipped.

    Returns:
        `(document_id, role)` pairs: up to `MAX_BASE_POSTS` central posts and `MAX_NEW_POSTS` others, fewer when little is unread.
    """

    def length(document_id: str) -> int:
        """Return the length of a post's text."""

        return len(texts.get(document_id, "").strip())

    base = [document_id for document_id in central if length(document_id)][:MAX_BASE_POSTS]
    chosen = {document_id: BACKGROUND if document_id in read else "representative" for document_id in base}
    new: dict[str, str] = {}
    served: set[str] = set()
    # Posts with substance first: the newest of every platform, then the sample. Short ones only fill what is left.
    for minimum in (SUBSTANTIVE_CHARS, 1):
        for source, document_id in recent:
            if source not in served and document_id not in chosen and length(document_id) >= minimum:
                new[document_id] = "recent"
                served.add(source)
        for document_id in (*sample, *(document_id for _source, document_id in recent)):
            if len(new) < MAX_NEW_POSTS and document_id not in chosen and length(document_id) >= minimum:
                new.setdefault(document_id, "sample")
    return [*chosen.items(), *list(new.items())[:MAX_NEW_POSTS]]


def recent_candidates(members: Sequence[Mapping]) -> list[tuple[str, str]]:
    """Return the newest `(source, document_id)` pairs of every platform, newest first within each."""

    by_source: dict[str, list[Mapping]] = {}
    for member in sorted(members, key=lambda row: (row["published_at"], row["document_id"]), reverse=True):
        by_source.setdefault(member["source"], []).append(member)
    return [(source, member["document_id"]) for source, rows in sorted(by_source.items()) for member in rows[:RECENT_CANDIDATES_PER_SOURCE]]


def display(topic: Mapping) -> tuple[str, str | None]:
    """Return the name and domain readers see: a human override first."""

    return topic.get("name_override") or topic.get("name") or topic["_id"], (topic.get("domain_override") or {}).get("value") or topic.get("domain")


@dataclass(frozen=True)
class Draft:
    """One written topic with its checks.

    Attributes:
        result: Answer of the writer.
        verdicts: Answer of the event check; without verdicts when it failed, None when nothing was asked.
        flaws: What is still wrong with it, see `flaws_of`.
        calls: Usage and cache hit of every call spent on the topic, dropped attempts included.
        rewrites: Attempts after the first, a failed one included.
    """

    result: Writing
    verdicts: EventVerdicts | None = None
    flaws: tuple[str, ...] = ()
    calls: Sequence[tuple[Mapping[str, int], bool]] = field(default_factory=tuple)
    rewrites: int = 0


@dataclass(frozen=True)
class Picked:
    """Representative posts of one topic.

    Attributes:
        posts: `document_id`, `source` and `display_title` of each, most interactions first; None when the call failed.
        calls: Usage and cache hit of the call; empty when it raised or there was nothing to pick from.
    """

    posts: list[dict] | None
    calls: Sequence[tuple[Mapping[str, int], bool]] = field(default_factory=tuple)


class AnalyzeTopicsStep:
    """Write new and changed topics, check the new ones, then score sentiment, risk and proposed keywords.

    Only topics the language model confirmed as one story are written: an identity can never be changed afterwards.
    """

    def __init__(self, settings: Settings, writer_factory: Callable[[LLMSettings], TopicWriter] = LLMTopicWriter,
                 reviewer_factory: Callable[[LLMSettings], TopicReviewer] = LLMTopicReviewer,
                 inspector_factory: Callable[[LLMSettings], TopicInspector] = LLMTopicInspector,
                 filter_factory: Callable[[LLMSettings], EventFilter] = LLMEventFilter,
                 picker_factory: Callable[[LLMSettings], PostPicker] = LLMPostPicker,
                 facet_factory: Callable[[LLMSettings], FacetAnalyst] = LLMFacetAnalyst,
                 name_factory: Callable[[LLMSettings], NameChecker] = LLMNameChecker) -> None:
        """Wire dependencies.

        Args:
            settings: Processor settings.
            writer_factory: Builds the writer; tests inject a fake.
            reviewer_factory: Builds the reviewer; tests inject a fake.
            inspector_factory: Builds the inspector of new topics; tests inject a fake.
            filter_factory: Builds the filter of new events; tests inject a fake.
            picker_factory: Builds the picker of representative posts; tests inject a fake.
            facet_factory: Builds the model layer that divides large topics; tests inject a fake.
            name_factory: Builds the checker of topic names; tests inject a fake.
        """

        self._settings = settings
        self._writer_factory = writer_factory
        self._reviewer_factory = reviewer_factory
        self._writer: TopicWriter | None = None
        self._reviewer: TopicReviewer | None = None
        self._inspector_factory = inspector_factory
        self._inspector: TopicInspector | None = None
        self._filter_factory = filter_factory
        self._filter: EventFilter | None = None
        self._picker_factory = picker_factory
        self._picker: PostPicker | None = None
        self._facet_factory = facet_factory
        self._facets: FacetAnalyst | None = None
        self._name_factory = name_factory
        self._names: NameChecker | None = None
        self._topic_llm: LLMSettings | None = None
        self._facet_llm: LLMSettings | None = None

    def __call__(self, job_input: JobInput, context: StepContext) -> StepResult:
        """Analyze the topics that got a cluster in this run.

        A failed call skips its topic, which the next run picks up again; it never fails the run.

        Args:
            job_input: Evaluation time and parameters.
            context: Job context.

        Returns:
            Counters of written, reused, refused and failed topics, keyword proposals, token usage and cache hits;
            output `skipped_reason` when analysis is off or no LLM is configured.
        """

        counts: Counter[str] = Counter(dict.fromkeys((
            "topics_analyzed", "topics_created_identity", "topics_reused", "topics_unconfirmed", "topics_skipped_manual", "topics_refused",
            "topics_incomplete", "topics_failed", "events_dropped", "event_checks_failed", "post_picks_failed",
            "topics_rewritten", "topics_still_flawed", "topics_reviewed", "reviews_failed", "keyword_proposals_created",
            "keyword_proposals_reviewed", *CHECK_COUNTERS, *NAME_COUNTERS, *FACET_COUNTERS, "llm_input_tokens", "llm_output_tokens", "llm_cache_hits", "llm_unexpected_reasoning_calls"), 0))
        params, llm = job_input.parameters, self._settings.llm
        if params.analysis_mode == "none" or llm is None:
            return StepResult(dict(counts), {"skipped_reason": "ANALYSIS_MODE_NONE" if params.analysis_mode == "none" else "LLM_NOT_CONFIGURED"})
        self._use_effort(llm.with_effort(params.writing.topic_effort), llm.with_effort(params.writing.facet_effort))
        self._reviewer = self._reviewer or self._reviewer_factory(llm)
        self._filter = self._filter or self._filter_factory(llm)
        run_id, target = context.run_id, self._settings.mongo
        with connect(target) as client:
            db = client[target.database]
            # Merges by name came last and may keep a topic of an earlier run, so they are taken back first and by kind.
            restore_checks(db, run_id, kind=NAME)
            # A repeated attempt checks the topics it named again, starting from the state before their check.
            restore_checks(db, run_id, [row["_id"] for row in db[TOPICS].find({"identity_run_id": run_id}, projection={"_id": 1})])
            topics = []
            for topic in db[TOPICS].find({"last_run_id": run_id, "removed": None}, projection={"centroid": 0, "before": 0}).sort("_id", 1):
                if topic.get("hidden"):
                    counts["topics_skipped_manual"] += 1
                elif not topic.get("confirmed"):
                    counts["topics_unconfirmed"] += 1
                else:
                    topics.append(topic)
            cache = AnalysisCache(db[LLM_ANALYSIS_CACHE], enabled=llm.cache)
            current = self._write(db, topics, job_input, llm, cache, context, counts)
            context.checkpoint()
            gone = self._check_new(db, job_input, llm, cache, context, counts)
            context.checkpoint()
            if params.review.merge_same_names == "on":
                encoder = identity_of(require_embedding(self._settings, params))
                gone |= SameNameMerger(db, self._names, llm, cache, params, encoder.key, job_input.evaluated_at, context, counts).run()
            for topic, analysis, written in current:
                # A retry, or a live topic whose expired keyword may be due for renewal.
                if topic["_id"] not in gone and (written or params.topic_namespace is None or analysis.get("analyzed_run_id") == run_id):
                    counts["keyword_proposals_created"] += self._propose(db, topic, analysis, run_id, params.topic_namespace)
            self._review(db, [topic["_id"] for topic in topics if topic["_id"] not in gone], params, llm, cache, context, counts)
            self._divide(db, job_input, llm, cache, context, counts)
        logger.info("topics analyzed", extra={"run_id": run_id, "step": "ANALYZE_TOPICS", "counts": dict(counts)})
        return StepResult(dict(counts), {"model": self._writer.identity.model, "decision_model": self._reviewer.identity.model,
                                         "identity_key": self._writer.identity.key})

    def _use_effort(self, topic_llm: LLMSettings, facet_llm: LLMSettings) -> None:
        """Build the layers that write, again when a run asks for another reasoning effort than the run before.

        Args:
            topic_llm: Settings for writing topics, picking their posts and comparing their names.
            facet_llm: Settings for naming and summarizing topic parts.
        """

        if topic_llm != self._topic_llm:
            self._writer, self._picker, self._topic_llm = self._writer_factory(topic_llm), self._picker_factory(topic_llm), topic_llm
            self._names = self._name_factory(topic_llm)
        if facet_llm != self._facet_llm:
            self._facets, self._facet_llm = self._facet_factory(facet_llm), facet_llm

    def _divide(self, db: Database, job_input: JobInput, llm: LLMSettings, cache: AnalysisCache, context: StepContext, counts: Counter[str]) -> None:
        """Bring the facets of large topics up to date, last because the posts of every topic are settled by then.

        Facets only add to a topic, so an error here is logged and never fails the run.
        """

        try:
            FacetUpdater(db, self._facets, llm, cache, job_input.parameters, job_input.evaluated_at, context, counts).run()
        except (JobCancelled, StepError):
            raise
        except Exception as error:
            fatal = fatal_llm_error(error)
            if fatal is not None:
                raise StepError(fatal[0], fatal[1]) from error
            counts["facets_failed"] += 1
            logger.error("facets not updated", exc_info=error, extra={"run_id": context.run_id, "step": "ANALYZE_TOPICS"})

    def _write(self, db: Database, topics: list[dict], job_input: JobInput, llm: LLMSettings, cache: AnalysisCache,
               context: StepContext, counts: Counter[str]) -> list[tuple[dict, dict, bool]]:
        """Write every topic that needs it, saving results in topic order so a retry only does what is left.

        Returns:
            Topic, its current analysis and whether this call wrote it; topics that failed are left out.
        """

        writer, run_id, params = self._writer, context.run_id, job_input.parameters
        work: list[tuple[dict, str]] = []
        current: list[tuple[dict, dict, bool]] = []
        for topic in topics:
            context.checkpoint()
            reason = writing_reason(topic, writer.identity.key, run_id,
                                    lambda run, topic_id=topic["_id"]: {row["document_id"] for row in cluster_members(db, run, topic_id)},
                                    llm.reanalyze_jaccard)
            if reason:
                work.append((topic, reason))
                continue
            counts["topics_reused"] += 1
            current.append((topic, topic["analysis"], False))

        def write(entry: tuple[dict, str]) -> tuple[TopicEvidence, Draft, Picked | None, Fitted | None] | None:
            """Write one topic; a failed call returns None so the other topics still finish."""

            topic, reason = entry
            try:
                evidence = load_reading(db, topic, run_id, job_input.evaluated_at, params.seed)
                draft = self._draft(evidence, cache, params.review.llm_min_probability, run_id, topic["_id"], fresh=reason == "requested")
                draft, fitted = self._fit(db, topic, draft, cache, run_id, params.seed)
                picked = self._pick_posts(db, topic, evidence.identity or draft.result.identity, job_input.evaluated_at, cache, run_id,
                                          fresh=reason == "requested") if draft.result.status == OK else None
                return evidence, draft, picked, fitted
            except StepError:
                raise
            except Exception as error:
                fatal = fatal_llm_error(error)
                if fatal is not None:
                    raise StepError(fatal[0], fatal[1]) from error
                logger.warning("topic writing failed", exc_info=error, extra={
                    "run_id": run_id, "step": "ANALYZE_TOPICS", "topic_id": topic["_id"]})
                return None

        topic_no_reasoning = self._writer.identity.reasoning_effort == "none"
        for (topic, reason), outcome in ordered_map(work, write, concurrency=llm.concurrency, before_submit=context.checkpoint):
            if outcome is None:
                counts["topics_failed"] += 1
                continue
            evidence, draft, picked, fitted = outcome
            if fitted:
                fitted.count(counts, expect_no_reasoning=topic_no_reasoning)
            result = draft.result
            for usage, hit in (*draft.calls, *(picked.calls if picked else ())):
                add_usage(counts, usage, hit, expect_no_reasoning=topic_no_reasoning)
            if result.status != OK:
                counts["topics_refused" if result.status == REFUSED else "topics_incomplete"] += 1
                logger.warning("topic not written", extra={"run_id": run_id, "step": "ANALYZE_TOPICS", "topic_id": topic["_id"],
                                                           "status": result.status, "reason": result.incomplete_reason})
                continue
            new = new_events(evidence, result)
            recorded = worth_recording(new, draft.verdicts.verdicts if draft.verdicts else (), params.review.llm_min_probability)
            counts["events_dropped"] += len(new) - len(recorded)
            counts["event_checks_failed"] += draft.verdicts is not None and not draft.verdicts.verdicts
            counts["post_picks_failed"] += picked is None or picked.posts is None
            counts["topics_rewritten"] += draft.rewrites > 0
            counts["topics_still_flawed"] += bool(draft.flaws)
            if draft.flaws:
                logger.warning("topic kept with flaws", extra={"run_id": run_id, "step": "ANALYZE_TOPICS", "topic_id": topic["_id"],
                                                               "flaws": draft.flaws, "rewrites": draft.rewrites})
            stored = self._save(db, topic, evidence, draft, picked.posts if picked else None, recorded, reason, job_input.evaluated_at, run_id, params.topic_namespace)
            counts["topics_analyzed"] += 1
            counts["topics_created_identity"] += result.identity is not None
            current.append((topic, stored, True))
            logger.info("topic analyzed", extra={"run_id": run_id, "step": "ANALYZE_TOPICS", "topic_id": topic["_id"], "reason": reason,
                                                 "cache_hit": all(hit for _usage, hit in draft.calls), "rewrites": draft.rewrites, "input_tokens": result.usage["input_tokens"],
                                                 "output_tokens": result.usage["output_tokens"]})
            context.report_progress(dict(counts))
        return current

    def _fit(self, db: Database, topic: Mapping, draft: Draft, cache: AnalysisCache, run_id: str, seed: int) -> tuple[Draft, Fitted | None]:
        """Make the matter of a topic that was just named as wide as its name, before the identity is stored for good.

        Returns:
            The draft, with the wider matter when there is one, and what the comparison found; None when nothing was named.
        """

        identity = draft.result.identity
        if draft.result.status != OK or identity is None:
            return draft, None
        view = read_topics(db, [{**topic, **asdict(identity)}], run_id, seed)[topic["_id"]]
        fitted = fit_matter(self._names, cache, view, run_id=run_id, topic_id=topic["_id"])
        return replace(draft, result=replace(draft.result, identity=replace(identity, matter=fitted.matter))), fitted

    def _draft(self, evidence: TopicEvidence, cache: AnalysisCache, min_probability: float, run_id: str, topic_id: str, *, fresh: bool) -> Draft:
        """Write one topic and check it; write it again, at most `MAX_REWRITES` times, while the answer has flaws.

        Args:
            evidence: What the writer reads, the same for every attempt.
            cache: Answer cache.
            min_probability: Probability from which the judge's answer counts.
            run_id: Current run, for logs.
            topic_id: Topic, for logs.
            fresh: Skip stored answers because a user asked for a new one.

        Returns:
            The first answer with the fewest flaws and the calls of all attempts.

        Raises:
            Exception: The first writing failed after the provider's own retries; a failed rewrite keeps what is there.
        """

        best: Draft | None = None
        incomplete_retried = False
        # The first summary that told a happening its events left out. A rewrite must record it, not just stop mentioning it.
        unrecorded = ""
        calls: list[tuple[Mapping[str, int], bool]] = []
        text = render_evidence(evidence)
        for attempt in range(MAX_REWRITES + 1):
            # The attempt is part of the cache key only, so a retry of the run replays the same attempts for free.
            key = f"{text}\n\nRewrite {attempt}" if attempt else text
            try:
                result, hit = cache.analyze(WRITING_KIND, self._writer.identity.key, key, lambda: self._writer.write(evidence),
                                            encode_writing, decode_writing, fresh=fresh)
            except Exception as error:
                fatal = fatal_llm_error(error)
                if fatal is not None:
                    raise StepError(fatal[0], fatal[1]) from error
                if best is None:
                    raise
                logger.warning("topic rewrite failed", exc_info=error, extra={"run_id": run_id, "step": "ANALYZE_TOPICS", "topic_id": topic_id})
                break
            calls.append((result.usage, hit))
            if result.status != OK:
                # Normal topic summaries stay under ~2,800 tokens; retry once only when reasoning_tokens == 0
                # (a rare decode loop). Reasoning-induced truncation is systematic upstream and would burn 2x tokens.
                reasoning_tokens = int(result.usage.get("reasoning_tokens", 0) or 0)
                if (
                    best is None
                    and not incomplete_retried
                    and result.status == INCOMPLETE
                    and result.incomplete_reason == "max_output_tokens"
                    and attempt < MAX_REWRITES
                ):
                    if reasoning_tokens > 0:
                        logger.warning(
                            "topic writing hit max_output_tokens with reasoning_tokens=%d output_tokens=%d "
                            "(reasoning_effort=%s), skipping retry",
                            reasoning_tokens,
                            int(result.usage.get("output_tokens", 0) or 0),
                            self._writer.identity.reasoning_effort,
                            extra={"run_id": run_id, "step": "ANALYZE_TOPICS", "topic_id": topic_id},
                        )
                    else:
                        incomplete_retried = True
                        logger.warning(
                            "topic writing hit max_output_tokens, retrying once",
                            extra={"run_id": run_id, "step": "ANALYZE_TOPICS", "topic_id": topic_id},
                        )
                        continue
                best = best or Draft(result)
                break
            verdicts = self._check_events(evidence, result, f"{unrecorded} {result.content['summary']}".strip(), cache, run_id, topic_id)
            if verdicts:
                calls.append((verdicts[0].usage, verdicts[1]))
            draft = Draft(result, verdicts[0] if verdicts else None,
                          flaws_of(evidence, result, verdicts[0] if verdicts else None, min_probability, needs_event=bool(unrecorded)))
            if best is None or flaw_rank(draft.flaws) < flaw_rank(best.flaws):
                best = draft
            if not draft.flaws:
                break
            if verdicts and verdicts[0].missing >= min_probability and not unrecorded:
                unrecorded = result.content["summary"]
        return replace(best, calls=calls, rewrites=attempt)

    def _check_events(self, evidence: TopicEvidence, result: Writing, summary: str, cache: AnalysisCache, run_id: str,
                      topic_id: str) -> tuple[EventVerdicts, bool] | None:
        """Ask which of the new events are repeats or mere views, and whether the summary tells a major happening they leave out.

        A failed or refused check never costs the writing: its events are then kept as the writer gave them.

        Returns:
            The verdicts, empty when the check failed, and whether they came from the cache; None when there was nothing to ask.
        """

        new = new_events(evidence, result) if result.status == OK else []
        identity = evidence.identity or result.identity
        if not new or identity is None:
            return None
        call = (identity.subject, identity.matter, [*evidence.events, *evidence.withdrawn], new, summary)
        try:
            return cache.analyze(EVENT_KIND, self._filter.identity.key, render_events(*call), lambda: self._filter.check(*call),
                                 encode_events, decode_events)
        except Exception as error:
            fatal = fatal_llm_error(error)
            if fatal is not None:
                raise StepError(fatal[0], fatal[1]) from error
            logger.warning("event check failed", exc_info=error, extra={"run_id": run_id, "step": "ANALYZE_TOPICS", "topic_id": topic_id})
            return EventVerdicts(usage=dict(ZERO_USAGE)), False

    def _pick_posts(self, db: Database, topic: Mapping, identity: Identity, evaluated_at: datetime, cache: AnalysisCache, run_id: str,
                    *, fresh: bool) -> Picked:
        """Pick the posts readers see for one topic, a few per platform; a failure never costs the writing.

        Args:
            db: Processor database.
            topic: Topic document.
            identity: Its identity, just written for a new topic.
            evaluated_at: Evaluation time T; later interaction counts are ignored.
            cache: Answer cache.
            run_id: Current run.
            fresh: Skip a stored answer because a user asked for a new one.

        Returns:
            The posts and the call spent on them.
        """

        try:
            members = cluster_members(db, run_id, topic["_id"])
            interactions = latest_interactions(db[OBSERVATIONS], [row["content_item_id"] for row in members], evaluated_at)
            # Twice as many as needed, because some have no text or repeat another.
            ranked = {source: rows[:2 * CANDIDATES_PER_PLATFORM] for source, rows in rank_members(members, interactions).items()}
            candidates = choose_candidates(ranked, load_texts(db, [document_id for rows in ranked.values() for document_id in rows]))
            if not candidates:
                return Picked([])
            result, hit = cache.analyze(PICK_KIND, self._picker.identity.key, render_candidates(identity, candidates),
                                        lambda: self._picker.choose(identity, candidates), encode_picks, decode_picks, fresh=fresh)
        except Exception as error:
            fatal = fatal_llm_error(error)
            if fatal is not None:
                raise StepError(fatal[0], fatal[1]) from error
            logger.warning("post picking failed", exc_info=error, extra={"run_id": run_id, "step": "ANALYZE_TOPICS", "topic_id": topic["_id"]})
            return Picked(None)
        calls = ((result.usage, hit),)
        if result.status != OK:
            logger.warning("posts not picked", extra={"run_id": run_id, "step": "ANALYZE_TOPICS", "topic_id": topic["_id"], "status": result.status})
            return Picked(None, calls)
        count = {row["document_id"]: interactions.get(row["content_item_id"], -1.0) for row in members}
        return Picked(arrange_picks(result.picks, candidates, count), calls)

    def _check_new(self, db: Database, job_input: JobInput, llm: LLMSettings, cache: AnalysisCache, context: StepContext,
                   counts: Counter[str]) -> set[str]:
        """Check the topics that got their identity in this run, so a mixed cluster never opens a trend.

        REVIEW_TOPICS runs before this step and has nothing to compare a new topic with.

        Returns:
            Topics that were taken down.
        """

        run_id, params = context.run_id, job_input.parameters
        if params.review.check_matter != "on":
            return set()
        self._inspector = self._inspector or self._inspector_factory(llm)
        rows = db[TOPICS].find({"identity_run_id": run_id, "matter": {"$ne": None}, "removed": None}, projection={
            "before": 0, "analysis": 0, "centroid": 0}).sort("_id", 1)
        outcomes = check_matters(db, [(row, [NEW_TOPIC]) for row in rows if not edited_by_user(row)], params, job_input.evaluated_at, llm,
                                 self._inspector, cache, context, counts, step="ANALYZE_TOPICS")
        return {topic_id for topic_id, outcome in outcomes.items() if outcome == REMOVED}

    def _save(self, db: Database, topic: dict, evidence: TopicEvidence, draft: Draft, posts: list[dict] | None, recorded: Sequence[Mapping],
              reason: str, evaluated_at: datetime, run_id: str, namespace: str | None) -> dict:
        """Store one written topic and its history record. `recorded` are the new events that passed the check; `posts` the
        representative posts, None when picking them failed, which keeps the ones already there.

        Returns:
            The stored `topics.analysis` record.
        """

        result = draft.result
        content = dict(result.content)
        del content["new_events"]
        events = merge_events(topic.get("events") or [], recorded, run_id=run_id, evaluated_at=evaluated_at,
                              edits=topic.get(EVENT_EDITS) or ())
        identity, previous = self._writer.identity, topic.get("analysis") or {}
        content["selected_posts"] = posts if posts is not None else previous.get("selected_posts") or []
        stored = {**content, "development": latest_development(shown_events({**topic, "events": events})),
                  # The last known labels stay until the review below answers, so readers never see them disappear.
                  "sentiment": previous.get("sentiment"), "risk": previous.get("risk"), "review_status": PENDING, "review_identity_key": None,
                  "identity_key": identity.key, "model": identity.model, "reasoning_effort": identity.reasoning_effort,
                  "prompt_version": identity.prompt_version, "analyzed_run_id": run_id, "analyzed_at": datetime.now(timezone.utc),
                  "usage": result.usage}
        if result.identity:
            # `matter: None` in the filter: an identity is written once, whatever runs at the same time.
            db[TOPICS].update_one({"_id": topic["_id"], "matter": None}, {"$set": {
                **asdict(result.identity), "anchor_document_ids": list(topic.get("representative_document_ids") or [])[:MAX_ANCHORS],
                "identity_run_id": run_id}})
        db[TOPICS].update_one({"_id": topic["_id"]}, {"$set": {"analysis": stored, "events": events}})
        saved = db[TOPICS].find_one({"_id": topic["_id"]}, projection={"name": 1, "subject": 1, "matter": 1, "domain": 1})
        topic.update(saved)
        db[TOPIC_ANALYSES].replace_one({"_id": f"{topic['_id']}:{run_id}"}, {
            "topic_id": topic["_id"], "run_id": run_id, "evaluated_at": evaluated_at, "namespace": namespace, "reason": reason,
            "member_count": evidence.size, "read_document_ids": [post.document_id for post in evidence.posts], "name": saved["name"],
            "domain": saved["domain"],
            "new_events": [event for event in events if event["first_seen_run_id"] == run_id],
            "dropped_events": [event for event in new_events(evidence, result) if event not in recorded],
            "rewrites": draft.rewrites, "flaws": list(draft.flaws), **stored}, upsert=True)
        clear_reanalysis(db[TOPICS], topic)
        return stored

    def _review(self, db: Database, topic_ids: list[str], params: ProcessingParameters, llm: LLMSettings, cache: AnalysisCache,
                context: StepContext, counts: Counter[str]) -> None:
        """Score sentiment and risk of rewritten topics, with their new keyword proposals in the same call.

        The proposals are only scored on live runs in LLM_ASSISTED mode, and only `review` is written while a proposal is
        PENDING: the server stays the only writer of decisions.
        """

        reviewer, run_id = self._reviewer, context.run_id
        assisted = params.keyword_review_mode == "LLM_ASSISTED" and params.topic_namespace is None
        waiting: dict[str, list[dict]] = {}
        if assisted:
            for proposal in db[KEYWORD_PROPOSALS].find({"status": "PENDING", "namespace": None, "review": {"$exists": False},
                                                        "topic_id": {"$in": topic_ids}}, projection={"topic_id": 1, "query": 1}).sort("_id", 1):
                waiting.setdefault(proposal["topic_id"], []).append(proposal)
        work = []
        for topic in db[TOPICS].find({"_id": {"$in": topic_ids}, "analysis": {"$ne": None}}, projection={"centroid": 0, "before": 0}).sort("_id", 1):
            analysis = topic["analysis"]
            due = analysis.get("review_status") in (None, PENDING, FAILED) or analysis.get("review_identity_key") != reviewer.identity.key
            if due or topic["_id"] in waiting:
                work.append((topic, waiting.get(topic["_id"], [])[:MAX_QUERIES]))
        if not work:
            return
        keywords = list(db[SCRAPER_KEYWORDS].find({}, projection={"query": 1, "is_active": 1, "origin": 1, "items_into_topic": 1,
                                                                   "empty_crawls": 1, "disabled_reason": 1})) if assisted else []

        def review(entry: tuple[dict, list[dict]]) -> tuple[ReviewResult, bool] | None:
            """Review one topic; a failed call returns None so the other topics still finish."""

            topic, proposals = entry
            try:
                item = self._review_input(db, topic, [proposal["query"] for proposal in proposals], keywords, run_id, params.topic_namespace)
                return cache.analyze(REVIEW_KIND, reviewer.identity.key, render_review(item), lambda: reviewer.review(item),
                                     encode_review, decode_review)
            except Exception as error:
                fatal = fatal_llm_error(error)
                if fatal is not None:
                    raise StepError(fatal[0], fatal[1]) from error
                logger.warning("topic review failed", exc_info=error, extra={
                    "run_id": run_id, "step": "ANALYZE_TOPICS", "topic_id": topic["_id"]})
                return None

        for (topic, proposals), outcome in ordered_map(work, review, concurrency=llm.concurrency, before_submit=context.checkpoint):
            if outcome is None:
                counts["reviews_failed"] += 1
                db[TOPICS].update_one({"_id": topic["_id"]}, {"$set": {"analysis.review_status": FAILED}})
                continue
            result, hit = outcome
            add_usage(counts, result.usage, hit)
            labels = {"sentiment": result.sentiment, "risk": result.risk, "review_status": OK if result.sentiment and result.risk else REFUSED,
                      "review_identity_key": reviewer.identity.key}
            db[TOPICS].update_one({"_id": topic["_id"]}, {"$set": {f"analysis.{key}": value for key, value in labels.items()}})
            db[TOPIC_ANALYSES].update_one({"_id": f"{topic['_id']}:{topic['analysis']['analyzed_run_id']}"}, {"$set": labels})
            counts["topics_reviewed"] += 1
            for proposal, verdict in zip(proposals, result.keywords, strict=True):
                if verdict.decision is None:
                    logger.warning("keyword not scored", extra={"run_id": run_id, "step": "ANALYZE_TOPICS", "proposal_id": proposal["_id"]})
                    continue
                db[KEYWORD_PROPOSALS].update_one({"_id": proposal["_id"], "status": "PENDING"}, {"$set": {
                    "review": review_document(verdict, reviewer.identity, run_id=run_id, reviewed_at=datetime.now(timezone.utc))}})
                counts["keyword_proposals_reviewed"] += 1
            context.report_progress(dict(counts))

    @staticmethod
    def _review_input(db: Database, topic: dict, queries: list[str], keywords: list[dict], run_id: str, namespace: str | None) -> ReviewInput:
        """Collect what the reviewer reads about one topic."""

        trend = db[TRENDS].find_one({"topic_id": topic["_id"], "namespace": namespace, "status": {"$in": sorted(OPEN_STATUSES)}},
                                    projection={"status": 1}) if queries else None
        own = [keyword for keyword in keywords if (keyword.get("origin") or {}).get("topic_id") == topic["_id"]] if queries else []
        return ReviewInput(
            queries=queries, topic_name=display(topic)[0], topic_summary=topic["analysis"].get("summary"),
            evidence=render_posts(load_evidence(db, topic, run_id)), trend_status=trend["status"] if trend else None,
            topic_keywords=[keyword["query"] for keyword in own if keyword.get("is_active")],
            active_keywords=[keyword["query"] for keyword in keywords if keyword.get("is_active")] if queries else [],
            past_keywords=[PastKeyword(keyword["query"], bool(keyword.get("is_active")), int(keyword.get("items_into_topic") or 0),
                                       int(keyword.get("empty_crawls") or 0), keyword.get("disabled_reason")) for keyword in own])

    @staticmethod
    def _propose(db: Database, topic: dict, analysis: dict, run_id: str, namespace: str | None) -> int:
        """Turn the search queries of a topic into keyword proposals and return how many were created."""

        if not analysis.get("search_queries"):
            return 0
        natural = count_natural_items(db, topic["_id"], run_id)
        created = propose_keywords(db, topic_id=topic["_id"], topic_name=display(topic)[0], queries=analysis["search_queries"], run_id=run_id,
                                   namespace=namespace, created_at=datetime.now(timezone.utc), natural_items_count=natural,
                                   min_natural_items=renewal_min_natural_items(db))
        if created:
            logger.info("keyword proposals created", extra={"run_id": run_id, "step": "ANALYZE_TOPICS", "topic_id": topic["_id"],
                                                           "proposals": created, "natural_items": natural})
        return created


def cluster_members(db: Database, run_id: str | None, topic_id: str) -> list[dict]:
    """Return the posts the topic's clusters held in one run; empty once the server expired the run's details."""

    return list(db[RUN_DOCUMENTS].find({"run_id": run_id, "topic_id": topic_id},
                                       projection={"document_id": 1, "content_item_id": 1, "source": 1, "published_at": 1, "channel": 1}))


def read_before(db: Database, topic_id: str, evaluated_at: datetime) -> tuple[set[str], datetime | None]:
    """Return the posts the writer read about a topic before T and when it last wrote it.

    Topics merged into this one count too: their developments moved here. Only earlier runs count, so a retry reads the same posts.

    Args:
        db: Processor database.
        topic_id: Topic.
        evaluated_at: Evaluation time T.

    Returns:
        Document IDs, and the evaluation time of the last writing or None.
    """

    ids, frontier = {topic_id}, [topic_id]
    while frontier:
        frontier = [row["_id"] for row in db[TOPICS].find({"removed.into": {"$in": frontier}}, projection={"_id": 1}) if row["_id"] not in ids]
        ids.update(frontier)
    rows = list(db[TOPIC_ANALYSES].find({"topic_id": {"$in": sorted(ids)}, "evaluated_at": {"$lt": evaluated_at}},
                                        projection={"evaluated_at": 1, "read_document_ids": 1}))
    return {document_id for row in rows for document_id in row.get("read_document_ids") or []}, max((row["evaluated_at"] for row in rows), default=None)


def load_reading(db: Database, topic: Mapping, run_id: str, evaluated_at: datetime, seed: int) -> TopicEvidence:
    """Load what the writer reads about one topic: a few central posts and posts it never read.

    Args:
        db: Processor database.
        topic: Topic document as MATCH_TOPICS left it.
        run_id: Run whose cluster members describe the topic.
        evaluated_at: Evaluation time T.
        seed: Seed of the sample.

    Returns:
        The evidence; `identity` is None until the topic has one.
    """

    members = cluster_members(db, run_id, topic["_id"])
    read, since = read_before(db, topic["_id"], evaluated_at)
    central, recent, sample = reading_order(topic.get("representative_document_ids") or [], members, read, since, seed)
    texts = load_texts(db, [*central, *(document_id for _source, document_id in recent), *sample])
    return build_evidence(db, topic, run_id, members, choose_reading(central, recent, sample, read, texts), texts)


def load_evidence(db: Database, topic: Mapping, run_id: str) -> TopicEvidence:
    """Load what the reviewer reads about one topic: a view of the whole topic, read before or not.

    Args:
        db: Processor database.
        topic: Topic document as MATCH_TOPICS left it.
        run_id: Run whose cluster members describe the topic.

    Returns:
        The evidence.
    """

    members = cluster_members(db, run_id, topic["_id"])
    central, sample = topic.get("representative_document_ids") or [], topic.get("sample_document_ids") or []
    texts = load_texts(db, [*central, *sample, *(document_id for _source, document_id in recent_candidates(members))])
    held = {row["document_id"] for row in members}
    return build_evidence(db, topic, run_id, members, [entry for entry in choose_posts(central, sample, members, texts) if entry[0] in held], texts)


def load_texts(db: Database, document_ids: Sequence[str]) -> dict[str, str]:
    """Return the analysis text of documents; those without a record are left out."""

    rows = db[DOCUMENTS].find({"_id": {"$in": list(dict.fromkeys(document_ids))}}, projection={"analysis_text": 1})
    return {row["_id"]: row.get("analysis_text") or "" for row in rows}


def build_evidence(db: Database, topic: Mapping, run_id: str, members: Sequence[Mapping], chosen: Sequence[tuple[str, str]],
                   texts: Mapping[str, str]) -> TopicEvidence:
    """Add the counts, comments and recorded developments of a topic to the posts chosen for a call.

    Events this same run recorded are left out, so a retry sends the same evidence and hits the cache.

    Args:
        db: Processor database.
        topic: Topic document.
        run_id: Current run.
        members: Cluster members of the topic.
        chosen: `(document_id, role)` pairs, all of them members.
        texts: Text per document ID.

    Returns:
        The evidence.
    """

    by_id = {row["document_id"]: row for row in members}
    channels = Counter(row["channel"] for row in members if row.get("channel"))
    days = Counter(row["published_at"].astimezone(DISPLAY_TZ).date() for row in members)
    comments = [entry for found in comments_for_items(db[COMMENTS], [by_id[document_id]["content_item_id"] for document_id, _ in chosen]).values()
                for entry in found]
    comments.sort(key=lambda entry: (-(entry.get("likes") or 0), str(entry.get("external_id") or "")))
    name, domain = display(topic)
    return TopicEvidence(
        size=len(members), sources=Counter(row["source"] for row in members),
        posts=[EvidencePost(document_id, texts[document_id], by_id[document_id]["source"],
                            by_id[document_id]["published_at"].astimezone(DISPLAY_TZ).strftime("%d/%m"), role) for document_id, role in chosen],
        identity=Identity(topic["subject"], topic["matter"], name, domain or "OTHER") if topic.get("matter") else None,
        channels=len(channels) or None,
        # Ties break by channel key, so equal members always render the same evidence.
        top_channels=[count for _channel, count in sorted(channels.items(), key=lambda entry: (-entry[1], entry[0]))],
        posts_per_day=[(day.strftime("%d/%m"), count) for day, count in sorted(days.items())],
        comments=[Comment(str(entry.get("source") or "unknown"), entry["text"], entry.get("likes")) for entry in comments[:MAX_COMMENTS]],
        events=[event for event in shown_events(topic) if event.get("first_seen_run_id") != run_id],
        withdrawn=withdrawn_events(topic),
        latest_day=max(days).isoformat() if days else None)
