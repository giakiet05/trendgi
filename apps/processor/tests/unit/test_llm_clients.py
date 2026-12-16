"""Unit tests for split Decisions + Response/Writer LLM adapters (`llm_clients.py`)."""

from __future__ import annotations

import json
import unittest
from types import SimpleNamespace

from trend_processor.config import LLMSettings
from trend_processor.processing.llm_clients import (
    GeminiDecisionsClient,
    HttpResult,
    JevDecisionsClient,
    LLMProviderError,
    OpenAICompatResponsesClient,
    SplitLLMClient,
    _clean_json_text,
    build_llm_client,
)
from trend_processor.processing.topic_analysis import (
    QUESTIONS,
    OpenAITopicAnalyzer,
    TopicDescription,
    TopicInput,
    identity_of,
    judgement_from,
)
from trend_processor.processing.trend_analysis import (
    OpenAITrendAnalyzer,
    TrendEvidencePost,
    TrendInput,
    trend_identity_of,
)

BASE_ENV = {
    "LLM_PROVIDER": "openai",
    "LLM_MODEL": "gpt-6-luna",
    "LLM_REASONING_EFFORT": "low",
    "LLM_MAX_OUTPUT_TOKENS": "4000",
    "LLM_TIMEOUT_SECONDS": "120",
    "LLM_REANALYZE_JACCARD": "0.7",
    "LLM_INCOHERENT_FLAG_MIN": "0.3",
}


class LLMSettingsSplitTest(unittest.TestCase):
    """Verify backwards compatibility and validation of split LLM provider env settings."""

    def test_default_openai_preserves_exact_identity(self) -> None:
        settings = LLMSettings.from_env(BASE_ENV)
        self.assertIsNotNone(settings)
        assert settings is not None
        self.assertEqual(settings.decision_provider, "openai")
        self.assertEqual(settings.response_provider, "openai")
        self.assertEqual(settings.effective_provider, "openai")
        self.assertEqual(settings.effective_model, "gpt-6-luna")
        self.assertEqual(identity_of(settings).provider, "openai")
        self.assertEqual(identity_of(settings).model, "gpt-6-luna")

    def test_split_gemini_and_nim_config(self) -> None:
        env = {
            **BASE_ENV,
            "LLM_DECISION_PROVIDER": "gemini",
            "LLM_RESPONSE_PROVIDER": "openai_compat",
            "LLM_RESPONSE_BASE_URL": "https://integrate.api.nvidia.com/v1",
            "LLM_RESPONSE_MODEL": "meta/llama-3.3-70b-instruct",
        }
        settings = LLMSettings.from_env(env)
        assert settings is not None
        self.assertEqual(settings.decision_provider, "gemini")
        self.assertEqual(settings.resolved_decision_model, "gemini-decision-1")
        self.assertEqual(settings.response_provider, "openai_compat")
        self.assertEqual(settings.resolved_response_model, "meta/llama-3.3-70b-instruct")
        self.assertEqual(settings.effective_provider, "gemini+openai_compat")
        self.assertEqual(settings.effective_model, "gemini-decision-1+meta/llama-3.3-70b-instruct")
        prod_settings = LLMSettings.from_env(BASE_ENV)
        assert prod_settings is not None
        self.assertNotEqual(identity_of(settings).key, identity_of(prod_settings).key)
        self.assertNotEqual(trend_identity_of(settings).key, trend_identity_of(prod_settings).key)

    def test_split_jev_default_model_and_validation(self) -> None:
        env = {
            **BASE_ENV,
            "LLM_DECISION_PROVIDER": "jev",
            "LLM_RESPONSE_PROVIDER": "openai_compat",
            "LLM_RESPONSE_BASE_URL": "https://integrate.api.nvidia.com/v1",
            "LLM_RESPONSE_MODEL": "qwen/qwen3-235b-a22b",
        }
        settings = LLMSettings.from_env(env)
        assert settings is not None
        self.assertEqual(settings.resolved_decision_model, "jev-latest")

        with self.assertRaises(ValueError):
            LLMSettings.from_env({**BASE_ENV, "LLM_RESPONSE_PROVIDER": "openai_compat"})
        with self.assertRaises(ValueError):
            LLMSettings.from_env({**BASE_ENV, "LLM_DECISION_PROVIDER": "unknown"})


class RestDecisionsAdaptersTest(unittest.TestCase):
    """Verify Gemini Decisions and TypeSafe Jev REST payload formatting, parsing, and retries."""

    def test_gemini_decisions_converts_questions_and_retries_429(self) -> None:
        calls: list[dict] = []
        sleeps: list[float] = []

        def fake_post(url, headers, body, timeout):
            calls.append({
                "url": url,
                "headers": {k.lower(): v for k, v in headers.items()},
                "body": json.loads(body.decode("utf-8")),
                "timeout": timeout,
            })
            if len(calls) == 1:
                return HttpResult(429, {"retry-after": "1"}, "rate limited")
            payload = {
                "answers": {
                    "coherence": {
                        "value": "COHERENT",
                        "confidence": 0.91,
                        "probabilities": {"COHERENT": 0.91, "MIXED": 0.07, "INCOHERENT": 0.02},
                    },
                    "scope": {
                        "value": "EVENT",
                        "probabilities": {"EVENT": 0.88, "GENERAL": 0.10, "NOISE": 0.02},
                    },
                    "domain": {"refused": True},
                },
                "usageMetadata": {"promptTokenCount": 512, "cachedContentTokenCount": 0},
            }
            return HttpResult(200, {}, json.dumps(payload))

        client = GeminiDecisionsClient(
            api_key="test-gemini-key",
            transport=fake_post,
            sleep=sleeps.append,
            max_retries=2,
        )
        res = client.create(model="gemini-decision-1", input="Sample evidence", questions=QUESTIONS)

        self.assertEqual(len(calls), 2)
        self.assertEqual(sleeps, [1.0])
        self.assertEqual(calls[0]["headers"]["x-goog-api-key"], "test-gemini-key")
        self.assertTrue(calls[0]["url"].endswith("/decisions"))
        self.assertEqual(calls[0]["body"]["model"], "gemini-decision-1")
        self.assertIn("COHERENT", calls[0]["body"]["questions"]["coherence"]["criteria"])

        by_name = {a.name: a for a in res.answers}
        coh = judgement_from(by_name["coherence"])
        self.assertEqual(coh.status, "OK")
        self.assertEqual(coh.choice, "COHERENT")
        self.assertAlmostEqual(coh.probabilities["COHERENT"], 0.91)
        scope = judgement_from(by_name["scope"])
        self.assertEqual(scope.choice, "EVENT")
        self.assertAlmostEqual(scope.confidence or 0.0, 0.88)
        dom = judgement_from(by_name["domain"])
        self.assertEqual(dom.status, "REFUSED")
        self.assertEqual(res.usage.input_tokens, 512)

    def test_jev_decisions_payload_and_error_handling(self) -> None:
        captured: dict = {}

        def fake_post(url, headers, body, timeout):
            _ = timeout
            captured["url"] = url
            captured["auth"] = headers.get("Authorization")
            captured["body"] = json.loads(body.decode("utf-8"))
            payload = {
                "answers": [
                    {
                        "name": "coherence",
                        "choice": "MIXED",
                        "confidence": 0.72,
                        "probabilities": [
                            {"value": "COHERENT", "probability": 0.20},
                            {"value": "MIXED", "probability": 0.72},
                            {"value": "INCOHERENT", "probability": 0.08},
                        ],
                    },
                ],
                "usage": {"input_tokens": 333},
            }
            return HttpResult(200, {}, json.dumps(payload))

        client = JevDecisionsClient(api_key="test-jev-key", transport=fake_post, max_retries=1)
        res = client.create(model="jev-latest", input="Cluster text", questions=QUESTIONS[:1])
        self.assertEqual(captured["url"], "https://api.typesafe.ai/v1/systemone")
        self.assertEqual(captured["auth"], "Bearer test-jev-key")
        self.assertEqual(captured["body"]["model"], "jev-latest")
        self.assertEqual(captured["body"]["state"], "Cluster text")
        ans = judgement_from(res.answers[0])
        self.assertEqual(ans.choice, "MIXED")
        self.assertEqual(res.usage.input_tokens, 333)

        bad_client = JevDecisionsClient(
            api_key="bad",
            transport=lambda u, h, b, t: HttpResult(401, {}, "unauthorized"),
            max_retries=0,
        )
        with self.assertRaises(LLMProviderError):
            bad_client.create(model="jev-latest", input="x", questions=QUESTIONS[:1])


class OpenAICompatResponsesTest(unittest.TestCase):
    """Verify OpenAI-compatible Chat Completions structured output parsing and fallback."""

    def test_fallback_to_json_object_and_strip_think_tags(self) -> None:
        formats_seen: list[str] = []

        class _FakeBadRequest(Exception):
            status_code = 400

        class _FakeCompletions:
            def create(self, **kwargs):
                fmt = kwargs["response_format"]["type"]
                formats_seen.append(fmt)
                if fmt == "json_schema":
                    raise _FakeBadRequest("json_schema not supported")
                payload = {
                    "name": "Hội nghị Thượng đỉnh G20 2026",
                    "summary": "Lãnh đạo Việt Nam tham dự Hội nghị Thượng đỉnh G20.",
                    "key_points": ["Phát biểu tại phiên toàn thể"],
                    "search_queries": ["hội nghị g20 2026"],
                }
                content = f"<think>internal reasoning</think>\n```json\n{json.dumps(payload, ensure_ascii=False)}\n```"
                return SimpleNamespace(
                    choices=[SimpleNamespace(finish_reason="stop", message=SimpleNamespace(content=content, refusal=None))],
                    usage=SimpleNamespace(
                        prompt_tokens=100,
                        completion_tokens=60,
                        prompt_tokens_details=SimpleNamespace(cached_tokens=20),
                        completion_tokens_details=SimpleNamespace(reasoning_tokens=15),
                    ),
                )

        fake_sdk = SimpleNamespace(chat=SimpleNamespace(completions=_FakeCompletions()))
        adapter = OpenAICompatResponsesClient(
            api_key="nvapi-test",
            base_url="https://integrate.api.nvidia.com/v1",
            sdk_client=fake_sdk,
        )
        res = adapter.parse(
            model="qwen/qwen3-235b-a22b",
            instructions="Write Vietnamese JSON",
            input="Evidence",
            text_format=TopicDescription,
            max_output_tokens=2000,
        )
        self.assertEqual(formats_seen, ["json_schema", "json_object"])
        self.assertEqual(res.status, "completed")
        self.assertIsInstance(res.output_parsed, TopicDescription)
        self.assertEqual(res.output_parsed.name, "Hội nghị Thượng đỉnh G20 2026")
        self.assertEqual(res.usage.input_tokens, 100)
        self.assertEqual(res.usage.input_tokens_details.cached_tokens, 20)
        self.assertEqual(res.usage.output_tokens, 60)

        adapter.parse(
            model="qwen/qwen3-235b-a22b",
            instructions="Write Vietnamese JSON",
            input="Evidence 2",
            text_format=TopicDescription,
        )
        self.assertEqual(formats_seen, ["json_schema", "json_object", "json_object"])

    def test_clean_json_text_and_end_to_end_analyzers(self) -> None:
        self.assertEqual(_clean_json_text('Sure! {"a": 1} thanks'), '{"a": 1}')

        def fake_gemini(url, headers, body, timeout):
            _ = url, headers, timeout
            parsed = json.loads(body.decode("utf-8"))
            answers = {}
            for name, spec in parsed["questions"].items():
                first_choice = next(iter(spec["criteria"].keys()))
                answers[name] = {"value": first_choice, "confidence": 0.9, "probabilities": {first_choice: 0.9}}
            return HttpResult(200, {}, json.dumps({"answers": answers, "usageMetadata": {"promptTokenCount": 200}}))

        class _FakeCompletions:
            def create(self, **kwargs):
                name = kwargs["response_format"]["json_schema"]["name"]
                if name == "TopicDescription":
                    data = {
                        "name": "Giải Pickleball VTV Cup 2026",
                        "summary": "Giải đấu thu hút nhiều tay vợt tham gia.",
                        "key_points": ["Khai mạc giải đấu"],
                        "search_queries": ["pickleball vtv cup 2026"],
                    }
                else:
                    data = {
                        "development": "Vòng bán kết diễn ra sôi nổi.",
                        "summary": "Giải đấu đang bước vào giai đoạn quyết định.",
                        "key_events": ["Vòng bán kết khởi tranh"],
                        "new_events": [{"date": "2026-12-14", "text": "Khai mạc bán kết", "major": True}],
                        "selected_evidence": [{"post_index": 1, "display_title": "Trực tiếp bán kết Pickleball VTV Cup"}],
                        "entities": ["VTV Cup"],
                        "marketing_rationale": "Phù hợp thương hiệu thể thao.",
                        "marketing_actions": ["Lên nội dung thể thao"],
                        "social_management_rationale": "Thảo luận tích cực.",
                        "social_management_actions": ["Theo dõi kết quả"],
                    }
                return SimpleNamespace(
                    choices=[SimpleNamespace(finish_reason="stop", message=SimpleNamespace(content=json.dumps(data, ensure_ascii=False), refusal=None))],
                    usage=SimpleNamespace(prompt_tokens=300, completion_tokens=150),
                )

        settings = LLMSettings.from_env({
            **BASE_ENV,
            "LLM_DECISION_PROVIDER": "gemini",
            "LLM_RESPONSE_PROVIDER": "openai_compat",
            "LLM_RESPONSE_BASE_URL": "https://integrate.api.nvidia.com/v1",
            "LLM_RESPONSE_MODEL": "meta/llama-3.3-70b-instruct",
        })
        assert settings is not None

        split_client = SplitLLMClient(
            decisions=GeminiDecisionsClient(api_key="test-key", transport=fake_gemini),
            responses=OpenAICompatResponsesClient(
                api_key="nvapi-test",
                base_url="https://integrate.api.nvidia.com/v1",
                sdk_client=SimpleNamespace(chat=SimpleNamespace(completions=_FakeCompletions())),
            ),
        )

        topic_res = OpenAITopicAnalyzer(settings, client=split_client).analyze(
            TopicInput(topic_id="t1", keywords=[("pickleball", 0.9)], size=50, sources={"news": 50}, posts=["Giải Pickleball VTV Cup 2026"])
        )
        self.assertEqual(topic_res.description_status, "OK")
        self.assertEqual(topic_res.name, "Giải Pickleball VTV Cup 2026")
        self.assertEqual(topic_res.coherence.choice, "COHERENT")
        self.assertEqual(topic_res.usage["input_tokens"], 500)

        trend_res = OpenAITrendAnalyzer(settings, client=split_client).analyze(
            TrendInput(
                trend_id="tr1",
                topic_name="Giải Pickleball VTV Cup 2026",
                topic_summary="Giải đấu thể thao.",
                topic_scope="EVENT",
                keywords=[("pickleball", 0.9)],
                status="RISING",
                created_at=None,
                detection=None,
                sources={"facebook": 10},
                posts=[TrendEvidencePost(text="Bán kết Pickleball VTV Cup", source="facebook", published_at=None, document_id="doc-1")],
            )
        )
        self.assertEqual(trend_res.description_status, "OK")
        self.assertEqual(len(trend_res.selected_evidence), 1)
        self.assertEqual(trend_res.selected_evidence[0]["document_id"], "doc-1")
        self.assertEqual(trend_res.selected_evidence[0]["display_title"], "Trực tiếp bán kết Pickleball VTV Cup")

    def test_build_llm_client_wires_split_providers(self) -> None:
        settings = LLMSettings.from_env({
            **BASE_ENV,
            "LLM_DECISION_PROVIDER": "gemini",
            "LLM_RESPONSE_PROVIDER": "openai_compat",
            "LLM_RESPONSE_BASE_URL": "https://integrate.api.nvidia.com/v1",
            "LLM_RESPONSE_MODEL": "meta/llama-3.3-70b-instruct",
        })
        assert settings is not None
        client = build_llm_client(
            settings,
            env={"GEMINI_API_KEY": "g-key", "NVIDIA_API_KEY": "nvapi-key"},
        )
        self.assertIsInstance(client, SplitLLMClient)
        self.assertIsInstance(client.decisions, GeminiDecisionsClient)
        self.assertIsInstance(client.responses, OpenAICompatResponsesClient)


if __name__ == "__main__":
    unittest.main()
