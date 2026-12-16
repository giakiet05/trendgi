"""Unit tests for ANALYZE_TRENDS: evidence rendering, OpenAI request shapes, result parsing and stored document."""

from __future__ import annotations

import unittest
from dataclasses import replace
from datetime import datetime, timezone
from types import SimpleNamespace

from openai.lib._pydantic import to_strict_json_schema
from openai.types.decision import Decision
from trend_processor.config import LLMSettings
from trend_processor.processing.topic_analysis import Judgement
from trend_processor.processing.trend_analysis import (
    ON_STORY_DRIFT_MIN,
    ON_STORY_QUESTION,
    PROMPT_VERSION,
    TREND_INSTRUCTIONS,
    TREND_QUESTIONS,
    OpenAITrendAnalyzer,
    SelectedEvidence,
    StoryEvent,
    TrendAnalyzerResult,
    TrendDescription,
    TrendEvidencePost,
    TrendInput,
    clean_items,
    clean_new_events,
    off_story_probability,
    render_trend_evidence,
    resolve_on_story,
    trend_identity_of,
)
from trend_processor.steps.analyze_topics import needs_analysis
from trend_processor.steps.analyze_trends import (
    locked_identity,
    trend_analysis_document,
)

ENV = {"LLM_PROVIDER": "openai", "LLM_MODEL": "gpt-6-luna", "LLM_REASONING_EFFORT": "low", "LLM_MAX_OUTPUT_TOKENS": "4000",
       "LLM_TIMEOUT_SECONDS": "120", "LLM_REANALYZE_JACCARD": "0.7", "LLM_INCOHERENT_FLAG_MIN": "0.3"}
USAGE = {"input_tokens": 1200, "input_tokens_details": {"cached_tokens": 300, "cache_write_tokens": 0}, "output_tokens": 0,
         "output_tokens_details": {"reasoning_tokens": 0}, "total_tokens": 1200}
TREND = TrendInput(
    trend_id="trend-1",
    topic_name="Chung kết Đường lên đỉnh Olympia 2026",
    topic_summary="Thảo luận về trận chung kết năm thứ 26.",
    topic_scope="EVENT",
    keywords=[("olympia", 0.5), ("chung kết", 0.4)],
    status="RISING",
    created_at=datetime(2026, 11, 1, 1, 30, tzinfo=timezone.utc),
    detection={"items": 120, "expected": 10.0, "z": 33.17, "channels": 38, "window_hours": 6},
    sources={"tiktok": 60, "threads": 40, "news": 20},
    posts=[
        TrendEvidencePost(datetime(2026, 11, 1, 2, 0, tzinfo=timezone.utc), "news", "Trận chung kết Olympia bắt đầu.", document_id="doc-1"),
        TrendEvidencePost(datetime(2026, 11, 1, 4, 15, tzinfo=timezone.utc), "threads", "Đoàn Lê Anh Đức   giành vòng nguyệt quế.", document_id="doc-2"),
    ],
)


def decision(sentiment: dict | None = None, risk: dict | None = None, on_story: dict | None = None,
             marketing_stance: dict | None = None, social_management_stance: dict | None = None) -> Decision:
    """Build a real SDK `Decision` with trend judgements (or refusals) and an optional on_story answer."""

    answers = [
        sentiment or {"type": "refusal", "name": "sentiment"},
        risk or {"type": "refusal", "name": "risk"},
        marketing_stance or {"type": "refusal", "name": "marketing_stance"},
        social_management_stance or {"type": "refusal", "name": "social_management_stance"},
        *([on_story] if on_story else []),
    ]
    return Decision.model_validate({"answers": answers, "model": "gpt-6-luna", "usage": USAGE})


def response(*, parsed: TrendDescription | None = None, refusal: bool = False, incomplete: str | None = None) -> SimpleNamespace:
    """Build a Responses result with the attributes `OpenAITrendAnalyzer` reads."""

    content = [SimpleNamespace(type="refusal", refusal="no")] if refusal else [SimpleNamespace(type="output_text", parsed=parsed)]
    usage = SimpleNamespace(input_tokens=1100, input_tokens_details=SimpleNamespace(cached_tokens=200), output_tokens=220,
                            output_tokens_details=SimpleNamespace(reasoning_tokens=80))
    return SimpleNamespace(output=[SimpleNamespace(type="reasoning"), SimpleNamespace(type="message", content=content)],
                           status="incomplete" if incomplete else "completed",
                           incomplete_details=SimpleNamespace(reason=incomplete) if incomplete else None,
                           output_parsed=parsed, usage=usage)


class FakeClient:
    """Records calls to `decisions.create` and `responses.parse`."""

    def __init__(self, decided: Decision, responded: SimpleNamespace) -> None:
        """Remember canned responses."""

        self.calls: dict[str, dict] = {}
        self.decisions = SimpleNamespace(create=lambda **kwargs: self._record("decisions", kwargs, decided))
        self.responses = SimpleNamespace(parse=lambda **kwargs: self._record("responses", kwargs, responded))

    def _record(self, name: str, kwargs: dict, result: object) -> object:
        """Store keyword arguments and return the canned result."""

        self.calls[name] = kwargs
        return result


class TrendAnalysisTests(unittest.TestCase):
    """Prompt rendering, OpenAI request shape, parsing and stored MongoDB document."""

    def setUp(self) -> None:
        """Build LLM settings."""

        self.settings = LLMSettings.from_env(ENV)

    def test_strict_schema_is_accepted_by_openai_sdk(self) -> None:
        """`TrendDescription` satisfies strict Structured Outputs without unsupported constraints."""

        schema = to_strict_json_schema(TrendDescription)
        self.assertEqual(
            set(schema["required"]),
            {"development", "summary", "key_events", "new_events", "entities", "marketing_rationale", "marketing_actions",
             "social_management_rationale", "social_management_actions", "selected_evidence"},
        )
        self.assertFalse(schema["additionalProperties"])

    def test_render_evidence_ends_with_recorded_story_events(self) -> None:
        """Recorded events come last, after the evidence posts, so the shared prefix is unchanged (plan v0.9.1 3.18)."""

        empty = render_trend_evidence(TREND)
        self.assertTrue(empty.endswith("Story events already recorded:\n(none yet)"))
        recorded = render_trend_evidence(replace(TREND, story_events=[
            {"date": "2026-11-01", "text": "Đoàn Lê Anh Đức vô địch."}, {"date": None, "text": "VTV phát lại trận đấu."}]))
        self.assertTrue(recorded.startswith(empty.removesuffix("(none yet)")))
        self.assertIn("- [2026-11-01] Đoàn Lê Anh Đức vô địch.", recorded)
        self.assertIn("- [undated] VTV phát lại trận đấu.", recorded)

    def test_new_events_are_cleaned(self) -> None:
        """Only ISO dates are kept; empty and repeated texts are dropped; the list is bounded."""

        events = [SimpleNamespace(date="2026-11-01", text="Anh Đức vô địch.", major=True), SimpleNamespace(date="1/11", text="VTV phát lại.", major=False),
                  SimpleNamespace(date="", text="  ", major=False), SimpleNamespace(date="2026-11-02", text="anh đức vô địch.", major=False)]
        self.assertEqual(clean_new_events(events), ({"date": "2026-11-01", "text": "Anh Đức vô địch.", "major": True},
                                                    {"date": None, "text": "VTV phát lại.", "major": False}))
        many = [SimpleNamespace(date="", text=f"Sự kiện {index}") for index in range(9)]
        self.assertEqual(len(clean_new_events(many)), 5)

    def test_render_evidence_includes_context_metrics_and_chronological_posts(self) -> None:
        """Both OpenAI calls share one deterministic evidence block."""

        rendered = render_trend_evidence(TREND)
        self.assertIn("Topic: Chung kết Đường lên đỉnh Olympia 2026", rendered)
        self.assertIn("Topic scope: EVENT", rendered)
        self.assertIn("Latest 6h surge: 120 posts (usual 10.0, z=33.17), 38 independent channels", rendered)
        self.assertIn("[1] (news, 2026-11-01 02:00 UTC)", rendered)
        self.assertIn("Đoàn Lê Anh Đức giành vòng nguyệt quế.", rendered)
        self.assertNotIn("Locked trend story", rendered)

    def test_locked_identity_needs_a_complete_analysis_and_a_topic_name(self) -> None:
        """The story is the topic name plus a complete analysis; refused, incomplete or unnamed ones lock nothing."""

        at = datetime(2026, 11, 1, 6, 0, tzinfo=timezone.utc)
        ok = {"description_status": "OK", "title": None, "summary": "Tóm tắt."}
        self.assertEqual(locked_identity(ok, "Chung kết Đường lên đỉnh Olympia 2026", run_id="r1", evaluated_at=at),
                         {"title": "Chung kết Đường lên đỉnh Olympia 2026", "summary": "Tóm tắt.", "run_id": "r1", "locked_at": at})
        self.assertIsNone(locked_identity({**ok, "description_status": "REFUSED"}, "Olympia", run_id="r1", evaluated_at=at))
        self.assertIsNone(locked_identity(ok, None, run_id="r1", evaluated_at=at))

    def test_render_evidence_with_locked_story(self) -> None:
        """A trend with a locked story sends that story and no headline to keep."""

        locked = replace(TREND, identity={"title": "Chung kết Olympia 2026", "summary": "Bốn thí sinh tranh tài."})
        rendered = render_trend_evidence(locked)
        self.assertIn("Locked trend story (named when the trend opened): Chung kết Olympia 2026", rendered)
        self.assertIn("Locked story summary: Bốn thí sinh tranh tài.", rendered)
        self.assertNotIn("Current trend headline", rendered)
        self.assertNotEqual(rendered, render_trend_evidence(TREND))

    def test_resolve_on_story_uses_combined_off_story_threshold(self) -> None:
        """Borderline argmax DRIFTED stays ON_STORY; combined DRIFTED + ABSORBED >= 0.70 selects the stronger off-story label."""

        borderline_olympia = Judgement("OK", "DRIFTED", 0.47, {"ON_STORY": 0.43, "DRIFTED": 0.47, "ABSORBED": 0.10})
        borderline_tie = Judgement("OK", "DRIFTED", 0.47, {"ON_STORY": 0.47, "DRIFTED": 0.47, "ABSORBED": 0.06})
        split_off_story = Judgement("OK", "DRIFTED", 0.50, {"ON_STORY": 0.05, "DRIFTED": 0.50, "ABSORBED": 0.45})
        clear_drifted = Judgement("OK", "DRIFTED", 0.76, {"ON_STORY": 0.04, "DRIFTED": 0.76, "ABSORBED": 0.20})
        clear_absorbed = Judgement("OK", "ABSORBED", 0.60, {"ON_STORY": 0.30, "DRIFTED": 0.10, "ABSORBED": 0.60})

        self.assertEqual(resolve_on_story(borderline_olympia), "ON_STORY")
        self.assertEqual(resolve_on_story(borderline_tie), "ON_STORY")
        self.assertEqual(resolve_on_story(split_off_story), "DRIFTED")
        self.assertEqual(resolve_on_story(clear_drifted), "DRIFTED")
        self.assertEqual(resolve_on_story(clear_absorbed), "ABSORBED")
        self.assertAlmostEqual(off_story_probability(clear_drifted.probabilities), 0.96)
        self.assertIsNone(resolve_on_story(Judgement("REFUSED")))
        self.assertIsNone(resolve_on_story(None))
        self.assertEqual(ON_STORY_DRIFT_MIN, 0.70)

    def test_requests_and_successful_result(self) -> None:
        """Decisions gets sentiment and risk; Responses gets strict schema, effort, store=False, no temperature."""

        sentiment = {"type": "choice", "name": "sentiment", "choice": "POSITIVE", "confidence": 0.78,
                     "probabilities": [{"value": "POSITIVE", "probability": 0.78}, {"value": "NEUTRAL", "probability": 0.17},
                                       {"value": "NEGATIVE", "probability": 0.05}]}
        risk = {"type": "choice", "name": "risk", "choice": "LOW", "confidence": 0.91,
                "probabilities": [{"value": "LOW", "probability": 0.91}, {"value": "MEDIUM", "probability": 0.07},
                                  {"value": "HIGH", "probability": 0.02}]}
        m_stance = {"type": "choice", "name": "marketing_stance", "choice": "RIDE", "confidence": 0.88,
                    "probabilities": [{"value": "RIDE", "probability": 0.88}, {"value": "CAUTIOUS", "probability": 0.10},
                                      {"value": "AVOID", "probability": 0.02}]}
        s_stance = {"type": "choice", "name": "social_management_stance", "choice": "MONITOR", "confidence": 0.92,
                    "probabilities": [{"value": "MONITOR", "probability": 0.92}, {"value": "WATCH", "probability": 0.07},
                                      {"value": "INTERVENE", "probability": 0.01}]}
        described = TrendDescription(
            development="Đoàn Lê Anh Đức giành vòng nguyệt quế",
            summary="Lượt thảo luận tăng vọt khi chung kết Olympia 2026 khép lại với chiến thắng của Đoàn Lê Anh Đức.",
            key_events=["Sáng 1/11 diễn ra trận chung kết.", "Sáng 1/11 diễn ra trận chung kết.", "  ", "Đoàn Lê Anh Đức vô địch."],
            new_events=[StoryEvent(date="2026-11-01", text="Đoàn Lê Anh Đức vô địch.", major=True)],
            entities=["Đoàn Lê Anh Đức", "Olympia 2026", "olympia 2026"],
            marketing_rationale="Sự kiện giáo dục tích cực, an toàn thương hiệu và giàu cảm xúc chúc mừng.",
            marketing_actions=["Làm video ngắn chúc mừng nỗ lực học tập trên TikTok."],
            social_management_rationale="Không có rủi ro khủng hoảng xã hội, chỉ cần theo dõi thông thường.",
            social_management_actions=["Đối chiếu đáp án câu hỏi trước khi chia sẻ lại."],
            selected_evidence=[
                SelectedEvidence(post_index=1, display_title="Khai mạc trận chung kết Olympia 2026"),
                SelectedEvidence(post_index=2, display_title="Đoàn Lê Anh Đức giành vòng nguyệt quế Olympia 2026"),
            ],
        )
        client = FakeClient(decision(sentiment, risk, marketing_stance=m_stance, social_management_stance=s_stance),
                            response(parsed=described))
        analyzer = OpenAITrendAnalyzer(self.settings, client)
        result = analyzer.analyze(TREND)

        decided, responded = client.calls["decisions"], client.calls["responses"]
        self.assertEqual((decided["model"], [q["name"] for q in decided["questions"]]),
                         ("gpt-6-luna", ["sentiment", "risk", "marketing_stance", "social_management_stance"]))
        self.assertTrue(responded["input"].startswith(decided["input"]))
        self.assertIn("Scored audience stances: marketing_stance=RIDE; social_management_stance=MONITOR", responded["input"])
        self.assertEqual((responded["text_format"], responded["reasoning"], responded["store"], responded["max_output_tokens"]),
                         (TrendDescription, {"effort": "low"}, False, 4000))
        self.assertNotIn("temperature", responded)
        self.assertEqual(result.description_status, "OK")
        self.assertEqual(result.key_events, ("Sáng 1/11 diễn ra trận chung kết.", "Đoàn Lê Anh Đức vô địch."))
        self.assertEqual(result.new_events, ({"date": "2026-11-01", "text": "Đoàn Lê Anh Đức vô địch.", "major": True},))
        self.assertEqual(
            result.selected_evidence,
            (
                {"document_id": "doc-1", "source": "news", "display_title": "Khai mạc trận chung kết Olympia 2026"},
                {"document_id": "doc-2", "source": "threads", "display_title": "Đoàn Lê Anh Đức giành vòng nguyệt quế Olympia 2026"},
            ),
        )
        self.assertEqual(result.entities, ("Đoàn Lê Anh Đức", "Olympia 2026"))
        self.assertEqual(result.marketing_stance.choice, "RIDE")
        self.assertEqual(result.social_management_stance.choice, "MONITOR")
        self.assertEqual(result.usage, {"input_tokens": 2300, "cached_tokens": 500, "output_tokens": 220, "reasoning_tokens": 80})

        stored = trend_analysis_document(result, analyzer.identity, run_id="run-1")
        self.assertEqual(stored["prompt_version"], PROMPT_VERSION)
        self.assertEqual(stored["sentiment"], {"positive": 0.78, "neutral": 0.17, "negative": 0.05})
        self.assertEqual(stored["risk"], "LOW")
        self.assertEqual(stored["risk_probabilities"]["LOW"], 0.91)
        self.assertEqual(stored["guidance"]["marketing"]["stance"], "RIDE")
        self.assertEqual(stored["guidance"]["social_management"]["stance"], "MONITOR")
        self.assertEqual(stored["guidance"]["marketing"]["actions"], ["Làm video ngắn chúc mừng nỗ lực học tập trên TikTok."])
        self.assertEqual(stored["analyzed_run_id"], "run-1")

    def test_refusal_and_incomplete_responses_leave_fields_null_or_empty(self) -> None:
        """Refused or truncated model outputs never fabricate scores or text."""

        refused_client = FakeClient(decision(), response(refusal=True))
        refused = OpenAITrendAnalyzer(self.settings, refused_client).analyze(TREND)
        self.assertEqual((refused.description_status, refused.development, refused.summary, refused.key_events), ("REFUSED", None, None, ()))
        stored = trend_analysis_document(refused, trend_identity_of(self.settings), run_id="run-1")
        self.assertIsNone(stored["sentiment"])
        self.assertIsNone(stored["risk"])
        self.assertEqual(stored["judgement_status"], {"sentiment": "REFUSED", "risk": "REFUSED",
                                                      "marketing_stance": "REFUSED", "social_management_stance": "REFUSED"})

        incomplete_client = FakeClient(decision(), response(incomplete="max_output_tokens"))
        incomplete = OpenAITrendAnalyzer(self.settings, incomplete_client).analyze(TREND)
        self.assertEqual((incomplete.description_status, incomplete.incomplete_reason), ("INCOMPLETE", "max_output_tokens"))

    def test_on_story_is_asked_only_for_locked_trends(self) -> None:
        """A trend with a locked story gets the on_story question; its answer and status are stored (ADR-0039)."""

        on_story = {"type": "choice", "name": "on_story", "choice": "ABSORBED", "confidence": 0.6,
                    "probabilities": [{"value": "ON_STORY", "probability": 0.3}, {"value": "DRIFTED", "probability": 0.1},
                                      {"value": "ABSORBED", "probability": 0.6}]}
        locked = replace(TREND, identity={"title": "Chung kết Olympia 2026", "summary": "Bốn thí sinh tranh tài."})
        client = FakeClient(decision(on_story=on_story), response(refusal=True))
        analyzer = OpenAITrendAnalyzer(self.settings, client)
        result = analyzer.analyze(locked)
        self.assertEqual([q["name"] for q in client.calls["decisions"]["questions"]],
                         ["sentiment", "risk", "marketing_stance", "social_management_stance", "on_story"])
        self.assertEqual((result.on_story.choice, result.on_story.probabilities["ABSORBED"]), ("ABSORBED", 0.6))
        stored = trend_analysis_document(result, analyzer.identity, run_id="run-1")
        self.assertEqual((stored["on_story"], stored["on_story_probabilities"]["ON_STORY"], stored["judgement_status"]["on_story"]),
                         ("ABSORBED", 0.3, "OK"))

        unlocked_client = FakeClient(decision(), response(refusal=True))
        unlocked = OpenAITrendAnalyzer(self.settings, unlocked_client).analyze(TREND)
        self.assertEqual([q["name"] for q in unlocked_client.calls["decisions"]["questions"]],
                         ["sentiment", "risk", "marketing_stance", "social_management_stance"])
        self.assertIsNone(unlocked.on_story)
        stored = trend_analysis_document(unlocked, analyzer.identity, run_id="run-1")
        self.assertEqual((stored["on_story"], stored["on_story_probabilities"]), (None, {}))
        self.assertNotIn("on_story", stored["judgement_status"])

        refused = OpenAITrendAnalyzer(self.settings, FakeClient(decision(), response(refusal=True))).analyze(locked)
        self.assertEqual(refused.on_story.status, "REFUSED")

    def test_briefing_prompt_does_not_judge_the_story(self) -> None:
        """Drift is the Decisions question; the briefing prompt only writes, and covers Marketing + Social Management."""

        self.assertNotIn("say so plainly", TREND_INSTRUCTIONS)
        self.assertIn("marketing_stance", [q["name"] for q in TREND_QUESTIONS])
        self.assertIn("social_management_stance", [q["name"] for q in TREND_QUESTIONS])
        self.assertEqual([choice["value"] for choice in ON_STORY_QUESTION["choices"]], ["ON_STORY", "DRIFTED", "ABSORBED"])
        self.assertTrue(all(choice["description"] for choice in ON_STORY_QUESTION["choices"]))

    def test_clean_items_and_reanalysis_policy(self) -> None:
        """List normalization deduplicates case-insensitively and re-analysis follows identity and Jaccard."""

        self.assertEqual(clean_items([" A ", "a", "", "B", "C"], limit=2, max_chars=10), ("A", "B"))
        identity = trend_identity_of(self.settings)
        doc = trend_analysis_document(
            TrendAnalyzerResult("OK", "T", "S", (), (), (), None, Judgement("REFUSED"), Judgement("REFUSED"),
                                {"input_tokens": 0, "cached_tokens": 0, "output_tokens": 0, "reasoning_tokens": 0}),
            identity, run_id="run-1",
        )
        # Same run (retry) or high Jaccard reuses; drifted members or changed prompt version re-analyzes.
        self.assertFalse(needs_analysis(doc, identity, "run-1", lambda _: set(), 0.7))
        self.assertFalse(needs_analysis(doc, identity, "run-2", lambda r: {"a", "b", "c"} if r == "run-1" else {"a", "b", "c", "d"}, 0.7))
        self.assertTrue(needs_analysis(doc, identity, "run-2", lambda r: {"a", "b"} if r == "run-1" else {"c", "d"}, 0.7))
        self.assertEqual([q["name"] for q in TREND_QUESTIONS], ["sentiment", "risk", "marketing_stance", "social_management_stance"])


if __name__ == "__main__":
    unittest.main()
