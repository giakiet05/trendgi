"""Unit tests for the LLM keyword proposal reviewer (plan v0.8 section 3.7, ADR-0034)."""

from __future__ import annotations

import unittest
from types import SimpleNamespace

from trend_processor.config import LLMSettings
from trend_processor.processing.keyword_review import (
    KeywordReview,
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


def response(parsed: KeywordReview | None = None, *, refusal: bool = False, incomplete: bool = False) -> SimpleNamespace:
    """Build a Responses API result with fixed usage."""

    content = [SimpleNamespace(type="refusal", refusal="no")] if refusal else [SimpleNamespace(type="output_text", parsed=parsed)]
    usage = SimpleNamespace(input_tokens=500, input_tokens_details=SimpleNamespace(cached_tokens=0), output_tokens=80,
                            output_tokens_details=SimpleNamespace(reasoning_tokens=20))
    return SimpleNamespace(output=[SimpleNamespace(type="message", content=content)], output_parsed=parsed,
                           status="incomplete" if incomplete else "completed", usage=usage)


class FakeClient:
    """Records the `responses.parse` call and returns a canned result."""

    def __init__(self, result: SimpleNamespace) -> None:
        self.calls: list[dict] = []
        self.responses = SimpleNamespace(parse=lambda **kwargs: self.calls.append(kwargs) or result)


class ReviewerTests(unittest.TestCase):
    """The reviewer sends the rendered context and reads the strict schema."""

    def setUp(self) -> None:
        self.settings = LLMSettings.from_env(ENV)

    def test_ok_review(self) -> None:
        parsed = KeywordReview(decision="APPROVE", score=82, reason="Cụ thể và mới.", specific=True, novel=True, searchable=True, safe=True)
        client = FakeClient(response(parsed))
        result = OpenAIKeywordReviewer(self.settings, client).review(ITEM)
        self.assertEqual((result.status, result.decision, result.score), ("OK", "APPROVE", 82))
        self.assertEqual(result.flags, {"specific": True, "novel": True, "searchable": True, "safe": True})
        self.assertEqual(result.usage["input_tokens"], 500)
        sent = client.calls[0]
        self.assertIs(sent["text_format"], KeywordReview)
        self.assertIn("Từ khoá đề xuất: giày ecco giả", sent["input"])
        self.assertIn("- ecco: 12 bài vào topic, 0 lượt cào rỗng liên tiếp, đang chạy", sent["input"])

    def test_refusal_and_incomplete(self) -> None:
        refused = OpenAIKeywordReviewer(self.settings, FakeClient(response(refusal=True))).review(ITEM)
        incomplete = OpenAIKeywordReviewer(self.settings, FakeClient(response(incomplete=True))).review(ITEM)
        self.assertEqual((refused.status, refused.decision), ("REFUSED", None))
        self.assertEqual((incomplete.status, incomplete.score), ("INCOMPLETE", None))

    def test_render_is_stable(self) -> None:
        shuffled = ReviewInput(**{**ITEM.__dict__, "active_keywords": ["iphone duo", "ecco"]})
        self.assertEqual(render_review_input(ITEM), render_review_input(shuffled))

    def test_cache_reuses_only_complete_reviews(self) -> None:
        store: dict = {}
        fake = SimpleNamespace(find_one=lambda query: store.get(query["_id"]),
                               replace_one=lambda query, document, upsert=False: store.__setitem__(query["_id"], document))
        cache = AnalysisCache(fake, enabled=True)
        parsed = KeywordReview(decision="REJECT", score=20, reason="Quá chung.", specific=False, novel=True, searchable=True, safe=True)
        reviewer = OpenAIKeywordReviewer(self.settings, FakeClient(response(parsed)))
        first, hit = cache.analyze(KEYWORD_KIND, "id", render_review_input(ITEM), lambda: reviewer.review(ITEM), encode_review, decode_review)
        again, hit_again = cache.analyze(KEYWORD_KIND, "id", render_review_input(ITEM), lambda: reviewer.review(ITEM), encode_review, decode_review)
        self.assertEqual((hit, hit_again, again.decision, again.usage["input_tokens"]), (False, True, "REJECT", 0))
        self.assertEqual(first.score, again.score)
        refused = OpenAIKeywordReviewer(self.settings, FakeClient(response(refusal=True))).review(ITEM)
        self.assertIsNone(encode_review(refused))

    def test_review_document(self) -> None:
        parsed = KeywordReview(decision="APPROVE", score=70, reason="Ổn.", specific=True, novel=True, searchable=True, safe=True)
        result = OpenAIKeywordReviewer(self.settings, FakeClient(response(parsed))).review(ITEM)
        document = review_document(result, OpenAIKeywordReviewer(self.settings).identity, run_id="r1", reviewed_at="t")
        self.assertEqual((document["decision"], document["score"], document["model"], document["run_id"]), ("APPROVE", 70, "gpt-6-luna", "r1"))
        self.assertEqual(len(document["identity_key"]), 16)


if __name__ == "__main__":
    unittest.main()
