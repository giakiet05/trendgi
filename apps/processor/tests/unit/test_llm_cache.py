"""Content-addressed LLM analysis cache (plan v0.7, S2)."""

from __future__ import annotations

import unittest
from collections.abc import Mapping

from trend_processor.processing.llm_cache import (
    TOPIC_KIND,
    TREND_KIND,
    AnalysisCache,
    cache_key,
    decode_topic,
    decode_trend,
    encode_topic,
    encode_trend,
)
from trend_processor.processing.topic_analysis import AnalyzerResult, Judgement
from trend_processor.processing.trend_analysis import TrendAnalyzerResult

USAGE = {"input_tokens": 4000, "cached_tokens": 0, "output_tokens": 500, "reasoning_tokens": 100}
ZERO = {"input_tokens": 0, "cached_tokens": 0, "output_tokens": 0, "reasoning_tokens": 0}


class DictStore:
    """In-memory stand-in for the MongoDB collection, counting lookups and writes."""

    def __init__(self) -> None:
        """Start empty."""

        self.docs: dict[str, dict] = {}
        self.lookups = 0

    def find_one(self, filter: Mapping[str, object]) -> dict | None:
        """Return the document with the filtered `_id`."""

        self.lookups += 1
        return self.docs.get(filter["_id"])

    def replace_one(self, filter: Mapping[str, object], replacement: Mapping[str, object], upsert: bool = False) -> None:
        """Store the replacement under the filtered `_id`."""

        self.docs[filter["_id"]] = dict(replacement)


def topic_result(status: str = "OK", scope_status: str = "OK", domain_status: str = "OK") -> AnalyzerResult:
    """Build a topic result with the given description, scope and domain statuses."""

    return AnalyzerResult(status, "Tên", "Tóm tắt.", None,
                          Judgement("OK", "COHERENT", 0.9, {"COHERENT": 0.9, "MIXED": 0.1}),
                          Judgement(scope_status, "EVENT" if scope_status == "OK" else None, 0.8 if scope_status == "OK" else None,
                                    {"EVENT": 0.8} if scope_status == "OK" else {}),
                          dict(USAGE), ("truy vấn một",), ("ý chính",),
                          Judgement(domain_status, "SPORTS", 0.7, {"SPORTS": 0.7}) if domain_status == "OK" else Judgement(domain_status))


def trend_result() -> TrendAnalyzerResult:
    """Build a complete trend result."""

    return TrendAnalyzerResult("OK", "Tiêu đề", "Tóm tắt.", ("Sự kiện",), ("Hà Nội",), ("Theo dõi",), None,
                               Judgement("OK", "NEUTRAL", 0.7, {"NEUTRAL": 0.7}), Judgement("OK", "LOW", 0.6, {"LOW": 0.6}),
                               dict(USAGE))


class CacheKeyTests(unittest.TestCase):
    """The key changes with kind, identity and evidence."""

    def test_key_depends_on_every_part(self) -> None:
        """Any changed part gives a different key; identical parts give the same key."""

        base = cache_key(TOPIC_KIND, "id1", "evidence")
        self.assertEqual(base, cache_key(TOPIC_KIND, "id1", "evidence"))
        self.assertNotEqual(base, cache_key(TREND_KIND, "id1", "evidence"))
        self.assertNotEqual(base, cache_key(TOPIC_KIND, "id2", "evidence"))
        self.assertNotEqual(base, cache_key(TOPIC_KIND, "id1", "evidence."))


class CodecTests(unittest.TestCase):
    """Encoded results round-trip with zero usage; incomplete answers are not encoded."""

    def test_topic_round_trip(self) -> None:
        """Every field survives except usage, which becomes zero."""

        result = topic_result()
        decoded = decode_topic(encode_topic(result))
        self.assertEqual(decoded.usage, ZERO)
        self.assertEqual(decoded, AnalyzerResult(**{**result.__dict__, "usage": ZERO}))

    def test_trend_round_trip(self) -> None:
        """Every field survives except usage, which becomes zero."""

        result = trend_result()
        decoded = decode_trend(encode_trend(result))
        self.assertEqual(decoded, TrendAnalyzerResult(**{**result.__dict__, "usage": ZERO}))

    def test_trend_on_story_round_trip(self) -> None:
        """The on_story judgement survives; a refused one keeps the answer out of the cache (ADR-0039)."""

        result = TrendAnalyzerResult(**{**trend_result().__dict__, "on_story": Judgement("OK", "ON_STORY", 0.8, {"ON_STORY": 0.8})})
        self.assertEqual(decode_trend(encode_trend(result)), TrendAnalyzerResult(**{**result.__dict__, "usage": ZERO}))
        self.assertIsNone(decode_trend(encode_trend(trend_result())).on_story)
        refused = TrendAnalyzerResult(**{**trend_result().__dict__, "on_story": Judgement("REFUSED")})
        self.assertIsNone(encode_trend(refused))

    def test_incomplete_or_refused_is_not_encoded(self) -> None:
        """A truncated description or a refused judgement must be retried, not reused."""

        self.assertIsNone(encode_topic(topic_result(status="INCOMPLETE")))
        self.assertIsNone(encode_topic(topic_result(scope_status="REFUSED")))
        self.assertIsNone(encode_topic(topic_result(domain_status="REFUSED")))


class AnalysisCacheTests(unittest.TestCase):
    """Lookups, stores, bypass and refresh."""

    def setUp(self) -> None:
        """Fresh store and call counter."""

        self.store, self.calls = DictStore(), 0

    def call(self, result: AnalyzerResult | None = None):
        """Return a callable that counts calls and returns `result` (a complete topic result by default)."""

        def run() -> AnalyzerResult:
            self.calls += 1
            return result or topic_result()
        return run

    def analyze(self, cache: AnalysisCache, evidence: str = "ev", result: AnalyzerResult | None = None, **kwargs):
        """Run one cached topic analysis."""

        return cache.analyze(TOPIC_KIND, "id1", evidence, self.call(result), encode_topic, decode_topic, **kwargs)

    def test_second_identical_evidence_is_a_hit(self) -> None:
        """The first call pays and stores; the second returns the stored answer with zero usage."""

        cache = AnalysisCache(self.store, enabled=True)
        first, first_hit = self.analyze(cache)
        second, second_hit = self.analyze(cache)
        self.assertEqual((first_hit, second_hit, self.calls), (False, True, 1))
        self.assertEqual(first.usage, USAGE)
        self.assertEqual(second.usage, ZERO)
        self.assertEqual((second.name, second.scope.choice), ("Tên", "EVENT"))
        stored = next(iter(self.store.docs.values()))
        self.assertEqual((stored["kind"], stored["identity_key"], stored["usage"]), (TOPIC_KIND, "id1", USAGE))

    def test_different_evidence_misses(self) -> None:
        """Changed evidence calls the analyzer again."""

        cache = AnalysisCache(self.store, enabled=True)
        self.analyze(cache, "a")
        _, hit = self.analyze(cache, "b")
        self.assertEqual((hit, self.calls, len(self.store.docs)), (False, 2, 2))

    def test_incomplete_answer_is_retried(self) -> None:
        """An incomplete answer is returned but not stored, so the next call pays again."""

        cache = AnalysisCache(self.store, enabled=True)
        result, _ = self.analyze(cache, result=topic_result(status="INCOMPLETE"))
        self.assertEqual(result.description_status, "INCOMPLETE")
        _, hit = self.analyze(cache)
        self.assertEqual((hit, self.calls), (False, 2))

    def test_disabled_cache_never_touches_the_store(self) -> None:
        """`LLM_CACHE=false` calls every time and neither reads nor writes."""

        cache = AnalysisCache(self.store, enabled=False)
        self.analyze(cache)
        _, hit = self.analyze(cache)
        self.assertEqual((hit, self.calls, self.store.lookups, len(self.store.docs)), (False, 2, 0, 0))

    def test_fresh_skips_lookup_and_overwrites(self) -> None:
        """A requested re-analysis calls the analyzer even with a stored answer, then replaces it."""

        cache = AnalysisCache(self.store, enabled=True)
        self.analyze(cache)
        renamed = AnalyzerResult(**{**topic_result().__dict__, "name": "Tên mới"})
        result, hit = self.analyze(cache, result=renamed, fresh=True)
        self.assertEqual((hit, self.calls, result.name), (False, 2, "Tên mới"))
        again, hit = self.analyze(cache)
        self.assertEqual((hit, again.name), (True, "Tên mới"))

    def test_trend_kind(self) -> None:
        """Trend results go through the same path with their own codec."""

        cache = AnalysisCache(self.store, enabled=True)
        calls = []

        def run() -> TrendAnalyzerResult:
            calls.append(1)
            return trend_result()

        cache.analyze(TREND_KIND, "t1", "ev", run, encode_trend, decode_trend)
        result, hit = cache.analyze(TREND_KIND, "t1", "ev", run, encode_trend, decode_trend)
        self.assertEqual((hit, len(calls), result.development, result.usage), (True, 1, "Tiêu đề", ZERO))


if __name__ == "__main__":
    unittest.main()
