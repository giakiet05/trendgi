"""Content-addressed cache of LLM analyses, shared by ANALYZE_TOPICS and ANALYZE_TRENDS.

The key is the analyzer identity plus the exact evidence text sent to the model, so a hit returns the
answer the provider already gave for the same input. Backtest series over the same dataset rebuild
mostly identical evidence under new topic IDs; the cache keeps them from paying for it again.
Only complete answers are stored: refusals and truncated descriptions are retried on the next call.
"""

from __future__ import annotations

import hashlib
from collections.abc import Callable, Mapping
from dataclasses import asdict
from datetime import datetime, timezone
from typing import Protocol, TypeVar

from trend_processor.processing.keyword_review import ReviewResult
from trend_processor.processing.topic_analysis import AnalyzerResult, Judgement
from trend_processor.processing.trend_analysis import TrendAnalyzerResult

TOPIC_KIND = "topic"
TREND_KIND = "trend"
KEYWORD_KIND = "keyword_review"
ZERO_USAGE = {"input_tokens": 0, "cached_tokens": 0, "output_tokens": 0, "reasoning_tokens": 0}

ResultT = TypeVar("ResultT", AnalyzerResult, TrendAnalyzerResult, ReviewResult)


class CacheStore(Protocol):
    """Key-value store of encoded results; a MongoDB collection in production, a dict-backed fake in tests."""

    def find_one(self, filter: Mapping[str, object]) -> Mapping[str, object] | None:
        """Return the document matching `filter`, or None."""

    def replace_one(self, filter: Mapping[str, object], replacement: Mapping[str, object], upsert: bool = False) -> object:
        """Replace (or insert, with `upsert`) the document matching `filter`."""


def cache_key(kind: str, identity_key: str, evidence: str) -> str:
    """Hash the analyzer kind, identity and evidence into a cache key.

    Args:
        kind: `topic` or `trend`; keeps the two analyzers apart even if their evidence ever matched.
        identity_key: `AnalyzerIdentity.key` (provider, model, effort, prompt and schema versions).
        evidence: Exact evidence text sent to both calls.

    Returns:
        Hex SHA-256 digest.
    """

    return hashlib.sha256("\x1f".join((kind, identity_key, evidence)).encode("utf-8")).hexdigest()


def _judgement(data: Mapping[str, object]) -> Judgement:
    """Rebuild a `Judgement` from its stored mapping."""

    return Judgement(status=data["status"], choice=data.get("choice"), confidence=data.get("confidence"),
                     probabilities=dict(data.get("probabilities") or {}))


def _complete(statuses: list[str]) -> bool:
    """Return whether every status is `OK` (only complete answers are worth reusing)."""

    return all(status == "OK" for status in statuses)


def encode_topic(result: AnalyzerResult) -> dict | None:
    """Encode a topic result for the cache.

    Args:
        result: Analyzer outcome.

    Returns:
        Storable mapping, or None when the answer is incomplete or refused and must not be reused.
    """

    if not _complete([result.description_status, result.coherence.status, result.scope.status, result.domain.status]):
        return None
    data = asdict(result)
    data["search_queries"] = list(result.search_queries)
    data["key_points"] = list(result.key_points)
    return data


def decode_topic(data: Mapping[str, object]) -> AnalyzerResult:
    """Rebuild a topic result from the cache; usage is zero because no tokens were spent.

    Args:
        data: Mapping produced by `encode_topic`.

    Returns:
        Analyzer outcome.
    """

    return AnalyzerResult(
        description_status=data["description_status"], name=data.get("name"), summary=data.get("summary"),
        incomplete_reason=data.get("incomplete_reason"), coherence=_judgement(data["coherence"]),
        scope=_judgement(data["scope"]), usage=dict(ZERO_USAGE),
        search_queries=tuple(data.get("search_queries") or ()), key_points=tuple(data.get("key_points") or ()),
        domain=_judgement(data["domain"]) if data.get("domain") else Judgement("REFUSED"),
    )


def encode_trend(result: TrendAnalyzerResult) -> dict | None:
    """Encode a trend result for the cache.

    Args:
        result: Trend analyzer outcome.

    Returns:
        Storable mapping, or None when the answer is incomplete or refused and must not be reused.
    """

    optional = [j.status for j in (result.on_story, result.marketing_stance, result.social_management_stance) if j is not None]
    if not _complete([result.description_status, result.sentiment.status, result.risk.status, *optional]):
        return None
    data = asdict(result)
    for name in ("key_events", "entities", "recommendations", "marketing_actions", "social_management_actions", "new_events", "selected_evidence"):
        data[name] = list(getattr(result, name))
    return data


def decode_trend(data: Mapping[str, object]) -> TrendAnalyzerResult:
    """Rebuild a trend result from the cache; usage is zero because no tokens were spent.

    Args:
        data: Mapping produced by `encode_trend`.

    Returns:
        Trend analyzer outcome.
    """

    return TrendAnalyzerResult(
        description_status=data["description_status"], development=data.get("development"), summary=data.get("summary"),
        key_events=tuple(data.get("key_events") or ()), entities=tuple(data.get("entities") or ()),
        recommendations=tuple(data.get("recommendations") or ()), incomplete_reason=data.get("incomplete_reason"),
        sentiment=_judgement(data["sentiment"]), risk=_judgement(data["risk"]), usage=dict(ZERO_USAGE),
        on_story=_judgement(data["on_story"]) if data.get("on_story") else None,
        marketing_stance=_judgement(data["marketing_stance"]) if data.get("marketing_stance") else None,
        social_management_stance=_judgement(data["social_management_stance"]) if data.get("social_management_stance") else None,
        marketing_rationale=data.get("marketing_rationale"),
        marketing_actions=tuple(data.get("marketing_actions") or ()),
        social_management_rationale=data.get("social_management_rationale"),
        social_management_actions=tuple(data.get("social_management_actions") or ()),
        new_events=tuple(dict(event) for event in data.get("new_events") or ()),
        selected_evidence=tuple(dict(item) for item in data.get("selected_evidence") or ()),
    )


def encode_review(result: ReviewResult) -> dict | None:
    """Encode a keyword review for the cache.

    Args:
        result: Reviewer outcome.

    Returns:
        Storable mapping, or None when the verdict was refused or the reason is missing, so it must not be reused.
    """

    if result.status != "OK" or result.reason_status != "OK":
        return None
    return {"status": result.status, "decision": result.decision, "score": result.score, "reason": result.reason,
            "flags": dict(result.flags), "approve_probability": result.approve_probability,
            "flag_probabilities": dict(result.flag_probabilities), "judgement_status": dict(result.judgement_status),
            "reason_status": result.reason_status}


def decode_review(data: Mapping[str, object]) -> ReviewResult:
    """Rebuild a keyword review from the cache; usage is zero because no tokens were spent.

    Args:
        data: Mapping produced by `encode_review`.

    Returns:
        Reviewer outcome.
    """

    return ReviewResult(status=data["status"], decision=data.get("decision"), score=data.get("score"), reason=data.get("reason"),
                        flags=dict(data.get("flags") or {}), usage=dict(ZERO_USAGE), approve_probability=data.get("approve_probability"),
                        flag_probabilities=dict(data.get("flag_probabilities") or {}),
                        judgement_status=dict(data.get("judgement_status") or {}), reason_status=data.get("reason_status"))


class AnalysisCache:
    """Look up and store analyses by evidence; a disabled cache always calls the analyzer."""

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
        """Return the cached answer for this evidence, or call the analyzer and remember a complete answer.

        Args:
            kind: `topic` or `trend`.
            identity_key: Analyzer identity key.
            evidence: Exact evidence text the analyzer sends.
            call: Runs the analyzer on that evidence.
            encode: Turns a result into a storable mapping, or None when it must not be reused.
            decode: Rebuilds a result (with zero usage) from a stored mapping.
            fresh: Skip the lookup but still store the new answer (a user asked to re-analyze).

        Returns:
            The result and whether it came from the cache.

        Raises:
            openai.APIError: Propagated from `call`; nothing is stored.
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
