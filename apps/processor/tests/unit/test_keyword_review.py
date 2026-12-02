"""Unit tests for the LLM keyword proposal reviewer (plan v0.8 section 3.7, ADR-0034, ADR-0039)."""

from __future__ import annotations

import unittest
from types import SimpleNamespace

from openai.types.decision import Decision
from trend_processor.config import LLMSettings
from trend_processor.processing.keyword_review import (
    FLAGS,
    PROMPT_VERSION,
    REVIEW_QUESTIONS,
    KeywordReason,
    OpenAIKeywordReviewer,
    PastKeyword,
    ReviewInput,
    render_review_input,
    review_document,
)
from trend_processor.processing.llm_cache import (
    KEYWORD_KIND,
    AnalysisCache,
    decode_review,
    encode_review,
)

ENV = {"LLM_PROVIDER": "openai", "LLM_MODEL": "gpt-6-luna", "LLM_REASONING_EFFORT": "low", "LLM_MAX_OUTPUT_TOKENS": "4000",
       "LLM_TIMEOUT_SECONDS": "120", "LLM_REANALYZE_JACCARD": "0.7", "LLM_INCOHERENT_FLAG_MIN": "0.5"}
ITEM = ReviewInput(query="giày ecco giả", topic_name="Giày Ecco giả", topic_summary="Người dùng tố giày Ecco giả.",
                   evidence="[1] tiktok · ...", trend_status="RISING", topic_keywords=["ecco"],
                   active_keywords=["ecco", "iphone duo"], past_keywords=[PastKeyword("ecco", True, 12, 0)])
USAGE = {"input_tokens": 700, "input_tokens_details": {"cached_tokens": 100, "cache_write_tokens": 0}, "output_tokens": 0,
         "output_tokens_details": {"reasoning_tokens": 0}, "total_tokens": 700}


def choice(name: str, value: str, probability: float, other: str) -> dict:
    """Build one Decisions choice answer with two options."""

    return {"type": "choice", "name": name, "choice": value, "confidence": probability,
            "probabilities": [{"value": value, "probability": probability}, {"value": other, "probability": round(1 - probability, 6)}]}


def decision(approve: float | None = 0.82, flags: dict[str, bool | None] | None = None) -> Decision:
    """Build a real SDK `Decision`: the verdict (or a refusal when `approve` is None) and the four flags (None refuses one)."""

    flags = {name: True for name in FLAGS} | (flags or {})
    answers = [{"type": "refusal", "name": "decision"} if approve is None
               else choice("decision", "APPROVE", approve, "REJECT") if approve >= 0.5 else choice("decision", "REJECT", 1 - approve, "APPROVE")]
    for name, value in flags.items():
        answers.append({"type": "refusal", "name": name} if value is None else choice(name, "YES" if value else "NO", 0.9, "NO" if value else "YES"))
    return Decision.model_validate({"answers": answers, "model": "gpt-6-luna", "usage": USAGE})


def response(reason: str | None = "Cụ thể và mới.", *, refusal: bool = False, incomplete: bool = False) -> SimpleNamespace:
    """Build a Responses API result carrying only the reason."""

    parsed = KeywordReason(reason=reason) if reason is not None else None
    content = [SimpleNamespace(type="refusal", refusal="no")] if refusal else [SimpleNamespace(type="output_text", parsed=parsed)]
    usage = SimpleNamespace(input_tokens=500, input_tokens_details=SimpleNamespace(cached_tokens=0), output_tokens=80,
                            output_tokens_details=SimpleNamespace(reasoning_tokens=20))
    return SimpleNamespace(output=[SimpleNamespace(type="message", content=content)], output_parsed=parsed,
                           status="incomplete" if incomplete else "completed",
                           incomplete_details=SimpleNamespace(reason="max_output_tokens") if incomplete else None, usage=usage)


class FakeClient:
    """Records `decisions.create` and `responses.parse` calls and returns canned results."""

    def __init__(self, decided: Decision, responded: SimpleNamespace) -> None:
        self.calls: dict[str, dict] = {}
        self.decisions = SimpleNamespace(create=lambda **kwargs: self._record("decisions", kwargs, decided))
        self.responses = SimpleNamespace(parse=lambda **kwargs: self._record("responses", kwargs, responded))

    def _record(self, name: str, kwargs: dict, result: object) -> object:
        self.calls[name] = kwargs
        return result


class ReviewerTests(unittest.TestCase):
    """The verdict comes from Decisions; Responses only writes the reason."""

    def setUp(self) -> None:
        self.settings = LLMSettings.from_env(ENV)

    def review(self, decided: Decision, responded: SimpleNamespace | None = None):
        client = FakeClient(decided, responded or response())
        return OpenAIKeywordReviewer(self.settings, client).review(ITEM), client

    def test_ok_review(self) -> None:
        """Score is P(APPROVE) x 100; flags and their P(YES) come from Decisions; the reason call sees the verdict."""

        result, client = self.review(decision(0.82, {"novel": False}))
        self.assertEqual((result.status, result.decision, result.score, result.approve_probability), ("OK", "APPROVE", 82, 0.82))
        self.assertEqual(result.flags, {"specific": True, "novel": False, "searchable": True, "safe": True})
        self.assertEqual(result.flag_probabilities, {"specific": 0.9, "novel": 0.1, "searchable": 0.9, "safe": 0.9})
        self.assertEqual((result.reason, result.reason_status), ("Cụ thể và mới.", "OK"))
        self.assertEqual(result.judgement_status, {name: "OK" for name in ("decision", *FLAGS)})
        self.assertEqual(result.usage["input_tokens"], 1200)
        decided, responded = client.calls["decisions"], client.calls["responses"]
        self.assertEqual([q["name"] for q in decided["questions"]], ["decision", *FLAGS])
        self.assertIn("Từ khoá đề xuất: giày ecco giả", decided["input"])
        self.assertIn("- ecco: 12 bài vào topic, 0 lượt cào rỗng liên tiếp, đang chạy", decided["input"])
        self.assertTrue(responded["input"].startswith(decided["input"]))
        self.assertIn("Kết luận đã chấm: APPROVE (P(APPROVE) = 0.82); không đạt: novel", responded["input"])
        self.assertIs(responded["text_format"], KeywordReason)
        self.assertNotIn("temperature", responded)

    def test_reject_score_is_low(self) -> None:
        """A REJECT verdict still scores P(APPROVE), so the list sorts by the same probability."""

        result, _ = self.review(decision(0.2, {"specific": False}))
        self.assertEqual((result.decision, result.score), ("REJECT", 20))

    def test_refused_verdict_skips_the_reason_call(self) -> None:
        """Without a verdict there is nothing to explain, so no Responses call is made."""

        result, client = self.review(decision(None))
        self.assertEqual((result.status, result.decision, result.score, result.reason_status), ("REFUSED", None, None, None))
        self.assertNotIn("responses", client.calls)
        self.assertEqual(result.judgement_status["decision"], "REFUSED")

    def test_refused_flag_is_left_out(self) -> None:
        """A refused flag is not reported as failed."""

        result, _ = self.review(decision(0.7, {"safe": None}))
        self.assertNotIn("safe", result.flags)
        self.assertEqual(result.judgement_status["safe"], "REFUSED")

    def test_reason_failures_keep_the_verdict(self) -> None:
        """A refused, truncated or blank reason keeps the verdict but records why the reason is missing."""

        cases = ((response(refusal=True), ("REFUSED", None)), (response(incomplete=True), ("INCOMPLETE", "max_output_tokens")),
                 (response("  "), ("INCOMPLETE", "empty_output")))
        for responded, expected in cases:
            result, _ = self.review(decision(0.9), responded)
            self.assertEqual((result.status, result.decision, result.reason), ("OK", "APPROVE", None))
            self.assertEqual((result.reason_status, result.incomplete_reason), expected)

    def test_questions_are_well_formed(self) -> None:
        """Every question is a choice with described options; flags are YES/NO."""

        for question in REVIEW_QUESTIONS:
            self.assertEqual(question["type"], "choice")
            self.assertTrue(all(option["description"] for option in question["choices"]))
        self.assertEqual({q["name"]: [c["value"] for c in q["choices"]] for q in REVIEW_QUESTIONS},
                         {"decision": ["APPROVE", "REJECT"], **{name: ["YES", "NO"] for name in FLAGS}})
        self.assertEqual(PROMPT_VERSION, "keyword-review-v2")

    def test_render_is_stable(self) -> None:
        shuffled = ReviewInput(**{**ITEM.__dict__, "active_keywords": ["iphone duo", "ecco"]})
        self.assertEqual(render_review_input(ITEM), render_review_input(shuffled))

    def test_cache_reuses_only_complete_reviews(self) -> None:
        """A complete review round-trips with zero usage; a missing verdict or reason is not cached."""

        store: dict = {}
        fake = SimpleNamespace(find_one=lambda query: store.get(query["_id"]),
                               replace_one=lambda query, document, upsert=False: store.__setitem__(query["_id"], document))
        cache = AnalysisCache(fake, enabled=True)
        reviewer = OpenAIKeywordReviewer(self.settings, FakeClient(decision(0.3, {"specific": False}), response("Quá chung.")))
        first, hit = cache.analyze(KEYWORD_KIND, "id", render_review_input(ITEM), lambda: reviewer.review(ITEM), encode_review, decode_review)
        again, hit_again = cache.analyze(KEYWORD_KIND, "id", render_review_input(ITEM), lambda: reviewer.review(ITEM), encode_review, decode_review)
        self.assertEqual((hit, hit_again, again.decision, again.usage["input_tokens"]), (False, True, "REJECT", 0))
        self.assertEqual((first.score, first.flags, first.flag_probabilities, first.approve_probability),
                         (again.score, again.flags, again.flag_probabilities, again.approve_probability))
        refused, _ = self.review(decision(None))
        no_reason, _ = self.review(decision(0.9), response(refusal=True))
        self.assertIsNone(encode_review(refused))
        self.assertIsNone(encode_review(no_reason))

    def test_review_document(self) -> None:
        """The stored review keeps the fields the server reads plus probabilities and statuses."""

        result, _ = self.review(decision(0.7))
        document = review_document(result, OpenAIKeywordReviewer(self.settings).identity, run_id="r1", reviewed_at="t")
        self.assertEqual((document["decision"], document["score"], document["model"], document["run_id"]), ("APPROVE", 70, "gpt-6-luna", "r1"))
        self.assertEqual((document["approve_probability"], document["reason_status"], document["prompt_version"]),
                         (0.7, "OK", "keyword-review-v2"))
        self.assertEqual(document["flags"], {name: True for name in FLAGS})
        self.assertEqual(len(document["identity_key"]), 16)


if __name__ == "__main__":
    unittest.main()
