"""Content-addressed cache of language model answers, shared by MATCH_TOPICS, REVIEW_TOPICS and ANALYZE_TOPICS.

The key is the call identity (provider, model, prompt version) plus the exact evidence sent, so a hit returns the
answer the provider already gave for the same input. A backtest series over the same dataset rebuilds identical
evidence under new topic IDs; the cache keeps it from paying twice. Only complete answers are stored.
"""

from __future__ import annotations

import hashlib
from collections.abc import Callable, Mapping
from dataclasses import asdict
from datetime import datetime, timezone
from typing import Protocol, TypeVar

from trend_processor.processing.cluster_judge import JudgeResult
from trend_processor.processing.event_filter import EventVerdict, EventVerdicts
from trend_processor.processing.llm_common import OK
from trend_processor.processing.matching import ClusterVerdict
from trend_processor.processing.post_picker import PostPicks
from trend_processor.processing.topic_facets import (
    FacetName,
    FacetPlan,
    FacetSorting,
    FacetSummaries,
)
from trend_processor.processing.topic_inspector import Inspection
from trend_processor.processing.topic_names import NameGroups, WiderMatter
from trend_processor.processing.topic_review import KeywordVerdict, ReviewResult
from trend_processor.processing.topic_writer import Identity, Writing

CLUSTER_KIND, WRITING_KIND, REVIEW_KIND = "cluster", "topic_writing", "topic_review"
MATTER_KIND, PAIR_KIND, EVENT_KIND, PICK_KIND = "topic_matter", "topic_pair", "topic_events", "topic_posts"
FACET_PLAN_KIND, FACET_SORT_KIND, FACET_SUMMARY_KIND = "facet_plan", "facet_sorting", "facet_summaries"
NAME_SEARCH_KIND, NAME_PAIR_KIND, SCOPE_KIND, WIDEN_KIND = "name_search", "name_pair", "matter_fit", "matter_widen"
ZERO_USAGE = {"input_tokens": 0, "cached_tokens": 0, "output_tokens": 0, "reasoning_tokens": 0}

ResultT = TypeVar("ResultT", JudgeResult, Writing, ReviewResult, Inspection, EventVerdicts, PostPicks,
                  FacetPlan, FacetSorting, FacetSummaries, NameGroups, WiderMatter)


class CacheStore(Protocol):
    """Key-value store of encoded results; a MongoDB collection in production, a dict-backed fake in tests."""

    def find_one(self, filter: Mapping[str, object]) -> Mapping[str, object] | None:
        """Return the document matching `filter`, or None."""

    def replace_one(self, filter: Mapping[str, object], replacement: Mapping[str, object], upsert: bool = False) -> object:
        """Replace (or insert, with `upsert`) the document matching `filter`."""


def cache_key(kind: str, identity_key: str, evidence: str) -> str:
    """Hash the call kind, identity and evidence into a cache key.

    Args:
        kind: Call kind; keeps calls apart even if their evidence ever matched.
        identity_key: `CallIdentity.key`.
        evidence: Exact evidence text sent.

    Returns:
        Hex SHA-256 digest.
    """

    return hashlib.sha256("\x1f".join((kind, identity_key, evidence)).encode("utf-8")).hexdigest()


def encode_judge(result: JudgeResult) -> dict | None:
    """Encode a cluster verdict; None when the model refused. Topic IDs are stored by position.

    Two series build the same evidence for topics with different IDs, so the stored answer must not name them.
    """

    if result.verdict is None:
        return None
    verdict = result.verdict
    return {"one_story": verdict.one_story, "advertising": verdict.advertising, "same": list(verdict.same.values())}


def judge_decoder(topic_ids: list[str]) -> Callable[[Mapping[str, object]], JudgeResult]:
    """Return a decoder that puts the topic IDs of the current call, in question order, back into a verdict."""

    def decode(data: Mapping[str, object]) -> JudgeResult:
        return JudgeResult(ClusterVerdict(data["one_story"], data["advertising"], dict(zip(topic_ids, data["same"], strict=True))),
                           dict(ZERO_USAGE))

    return decode


def encode_writing(result: Writing) -> dict | None:
    """Encode written content; None when it is refused or incomplete."""

    if result.status != OK:
        return None
    return {"identity": asdict(result.identity) if result.identity else None, "content": result.content}


def decode_writing(data: Mapping[str, object]) -> Writing:
    """Rebuild written content; usage is zero because no tokens were spent."""

    identity = data.get("identity")
    return Writing(OK, identity=Identity(**identity) if identity else None, content=dict(data["content"]), usage=dict(ZERO_USAGE))


def encode_review(result: ReviewResult) -> dict | None:
    """Encode a topic review; None when any question was refused."""

    if not result.complete:
        return None
    return {"sentiment": result.sentiment, "risk": result.risk, "keywords": [asdict(entry) for entry in result.keywords]}


def decode_review(data: Mapping[str, object]) -> ReviewResult:
    """Rebuild a topic review; usage is zero because no tokens were spent."""

    return ReviewResult(data["sentiment"], data["risk"], tuple(KeywordVerdict(**entry) for entry in data["keywords"]), dict(ZERO_USAGE))


def encode_inspection(result: Inspection) -> dict | None:
    """Encode the answer to a REVIEW_TOPICS question; None when the model refused."""

    return {"probabilities": result.probabilities} if result.probabilities else None


def decode_inspection(data: Mapping[str, object]) -> Inspection:
    """Rebuild an answer; usage is zero because no tokens were spent."""

    return Inspection(dict(data["probabilities"]), dict(ZERO_USAGE))


def encode_events(result: EventVerdicts) -> dict | None:
    """Encode the verdicts on new events, in order; None when the model refused."""

    return {"verdicts": [asdict(verdict) for verdict in result.verdicts], "missing": result.missing} if result.verdicts else None


def decode_events(data: Mapping[str, object]) -> EventVerdicts:
    """Rebuild the verdicts; usage is zero because no tokens were spent."""

    return EventVerdicts(tuple(EventVerdict(**verdict) for verdict in data["verdicts"]), data["missing"], dict(ZERO_USAGE))


def encode_picks(result: PostPicks) -> dict | None:
    """Encode the picked posts by position; None when the answer is refused or incomplete."""

    return {"picks": [list(pick) for pick in result.picks]} if result.status == OK else None


def decode_picks(data: Mapping[str, object]) -> PostPicks:
    """Rebuild the picked posts; usage is zero because no tokens were spent."""

    return PostPicks(OK, tuple((position, title) for position, title in data["picks"]), dict(ZERO_USAGE))


def encode_facet_plan(result: FacetPlan) -> dict | None:
    """Encode proposed facets; None when the answer is refused or incomplete."""

    return {"kind": result.kind, "facets": [asdict(facet) for facet in result.facets]} if result.status == OK else None


def decode_facet_plan(data: Mapping[str, object]) -> FacetPlan:
    """Rebuild proposed facets; usage is zero because no tokens were spent."""

    return FacetPlan(OK, data["kind"], tuple(FacetName(**facet) for facet in data["facets"]), dict(ZERO_USAGE))


def encode_facet_sorting(result: FacetSorting) -> dict | None:
    """Encode where the posts of one call went, in order."""

    return {"places": list(result.places)}


def decode_facet_sorting(data: Mapping[str, object]) -> FacetSorting:
    """Rebuild where the posts went; usage is zero because no tokens were spent."""

    return FacetSorting(tuple(data["places"]), dict(ZERO_USAGE))


def encode_facet_summaries(result: FacetSummaries) -> dict | None:
    """Encode facet summaries as `(position, text)` pairs; None when the answer is refused or incomplete."""

    return {"summaries": [list(entry) for entry in result.summaries.items()]} if result.status == OK else None


def decode_facet_summaries(data: Mapping[str, object]) -> FacetSummaries:
    """Rebuild facet summaries; usage is zero because no tokens were spent."""

    return FacetSummaries(OK, {position: text for position, text in data["summaries"]}, dict(ZERO_USAGE))


def encode_groups(result: NameGroups) -> dict | None:
    """Encode groups of names by position; None when the answer is refused or incomplete."""

    return {"groups": [list(group) for group in result.groups]} if result.status == OK else None


def decode_groups(data: Mapping[str, object]) -> NameGroups:
    """Rebuild groups of names; usage is zero because no tokens were spent."""

    return NameGroups(OK, tuple(tuple(group) for group in data["groups"]), dict(ZERO_USAGE))


def encode_matter(result: WiderMatter) -> dict | None:
    """Encode a rewritten matter; None when the answer is refused or incomplete."""

    return {"matter": result.matter} if result.status == OK else None


def decode_matter(data: Mapping[str, object]) -> WiderMatter:
    """Rebuild a rewritten matter; usage is zero because no tokens were spent."""

    return WiderMatter(OK, data["matter"], dict(ZERO_USAGE))


class AnalysisCache:
    """Look up and store answers by evidence; a disabled cache always calls the model."""

    def __init__(self, store: CacheStore | None, *, enabled: bool) -> None:
        """Wire the store.

        Args:
            store: Backing collection; ignored when disabled.
            enabled: False bypasses the cache entirely (`LLM_CACHE=false`, e.g. to measure LLM noise).
        """

        self._store = store if enabled else None

    def analyze(self, kind: str, identity_key: str, evidence: str, call: Callable[[], ResultT],
                encode: Callable[[ResultT], dict | None], decode: Callable[[Mapping[str, object]], ResultT],
                *, fresh: bool = False) -> tuple[ResultT, bool]:
        """Return the cached answer for this evidence, or call the model and remember a complete answer.

        Args:
            kind: Call kind.
            identity_key: Call identity key.
            evidence: Exact evidence text the call sends.
            call: Runs the call on that evidence.
            encode: Turns a result into a storable mapping, or None when it must not be reused.
            decode: Rebuilds a result (with zero usage) from a stored mapping.
            fresh: Skip the lookup but still store the new answer (a user asked to re-analyze).

        Returns:
            The result and whether it came from the cache.

        Raises:
            Exception: Propagated from `call`; nothing is stored.
        """

        if self._store is None:
            return call(), False
        key = cache_key(kind, identity_key, evidence)
        hit = None if fresh else self._store.find_one({"_id": key})
        if hit is not None:
            return decode(hit["result"]), True
        result = call()
        encoded = encode(result)
        if encoded is not None:
            # Concurrent runs may race on the same key; the answers are interchangeable, so last write wins.
            self._store.replace_one({"_id": key}, {"_id": key, "kind": kind, "identity_key": identity_key, "result": encoded,
                                                   "usage": dict(result.usage), "created_at": datetime.now(timezone.utc)},
                                    upsert=True)
        return result, False
