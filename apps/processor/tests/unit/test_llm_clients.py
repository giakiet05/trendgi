"""Unit tests for split Decisions + Response/Writer LLM adapters (`llm_clients.py`)."""

from __future__ import annotations

import json
import unittest
from http.client import IncompleteRead
from types import SimpleNamespace

from openai import APIConnectionError, APIStatusError
from trend_processor.config import LLMSettings
from trend_processor.processing.llm_clients import (
    GeminiDecisionsClient,
    HttpResult,
    JevDecisionsClient,
    LLMProviderError,
    LogprobDecisionsClient,
    OpenAICompatResponsesClient,
    SplitLLMClient,
    _clean_json_text,
    _is_sandbase,
    build_llm_client,
)
from trend_processor.processing.llm_common import (
    LLM_MAX_RETRIES,
    judgement_from,
    scoring_identity,
    writing_identity,
    yes_no_question,
)
from trend_processor.processing.topic_review import LLMTopicReviewer, ReviewInput
from trend_processor.processing.topic_writer import (
    EvidencePost,
    LLMTopicWriter,
    TopicBirth,
    TopicEvidence,
)

BASE_ENV = {
    "LLM_PROVIDER": "openai",
    "LLM_MODEL": "gpt-6-luna",
    "LLM_REASONING_EFFORT": "low",
    "LLM_MAX_OUTPUT_TOKENS": "4000",
    "LLM_TIMEOUT_SECONDS": "120",
    "LLM_REANALYZE_JACCARD": "0.7",
}


def sdk_error(status: int, headers: dict[str, str] | None = None) -> Exception:
    """Return an error answer as the OpenAI SDK raises it."""

    response = SimpleNamespace(status_code=status, headers=headers or {}, request=None)
    return APIStatusError("refused", response=response, body=None)


def connection_error() -> Exception:
    """Return a lost connection as the OpenAI SDK raises it."""

    return APIConnectionError(request=None)


def _question(name: str, *values: str) -> dict:
    """Return one choice question."""

    return {"type": "choice", "name": name, "instructions": "Judge.", "choices": [{"value": v, "description": v.lower()} for v in values]}


QUESTIONS = [_question("coherence", "COHERENT", "MIXED", "INCOHERENT"), _question("scope", "EVENT", "GENERAL", "NOISE"),
             _question("domain", "NEWS", "OTHER")]
ADVICE = {"rationale": "Lý do.", "actions": {f"action_{n}": f"Làm việc {n}" for n in range(1, 6)}}
TOPIC = {
    "subject": "VTV Cup", "matter": "Giải Pickleball VTV Cup 2026", "name": "Giải Pickleball VTV Cup 2026", "domain": "SPORTS",
    "summary": "Giải đấu thu hút nhiều tay vợt.", "search_queries": ["pickleball vtv cup 2026"], "new_events": [],
    "entities": ["VTV Cup"],
    "marketing": {"stance": "RIDE", **ADVICE}, "social_management": {"stance": "MONITOR", **ADVICE},
    "risk_reason": "Ít tranh cãi.",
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
        for identity in (scoring_identity(settings, "v1"), writing_identity(settings, "v1")):
            self.assertEqual((identity.provider, identity.model), ("openai", "gpt-6-luna"))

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
        self.assertNotEqual(scoring_identity(settings, "v1").key, scoring_identity(prod_settings, "v1").key)
        self.assertNotEqual(writing_identity(settings, "v1").key, writing_identity(prod_settings, "v1").key)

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
        self.assertEqual(len(sleeps), 1)
        self.assertTrue(1 <= sleeps[0] <= 1.25, sleeps)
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
        self.assertAlmostEqual(scope.of("EVENT"), 0.88)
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


class RetryTest(unittest.TestCase):
    """A call is tried again while the error may pass, and spread out in time."""

    @staticmethod
    def jev(answers: list, sleeps: list[float]) -> JevDecisionsClient:
        """Return a client whose transport gives the answers in order and raises the exceptions among them."""

        def post(_url, _headers, _body, _timeout):
            answer = answers.pop(0)
            if isinstance(answer, Exception):
                raise answer
            return answer

        return JevDecisionsClient(api_key="k", transport=post, sleep=sleeps.append, max_retries=LLM_MAX_RETRIES)

    @staticmethod
    def writer(error: Exception, failures: int, sleeps: list[float]) -> tuple[OpenAICompatResponsesClient, list[dict]]:
        """Return a writer whose provider fails this many times first, and the requests it got."""

        sent: list[dict] = []

        class _FakeCompletions:
            def create(self, **kwargs):
                sent.append(kwargs)
                if len(sent) <= failures:
                    raise error
                return SimpleNamespace(choices=[], usage=None)

        sdk = SimpleNamespace(chat=SimpleNamespace(completions=_FakeCompletions()))
        return OpenAICompatResponsesClient(api_key="k", base_url="https://x/v1", sdk_client=sdk, sleep=sleeps.append, max_retries=LLM_MAX_RETRIES), sent

    def test_decisions_survive_every_passing_error(self) -> None:
        """Rate limits, server errors, lost connections and cut answers are asked again."""

        sleeps: list[float] = []
        failures = [HttpResult(429, {}, ""), HttpResult(502, {}, ""), TimeoutError("slow"), ConnectionResetError("gone"),
                    IncompleteRead(b""), HttpResult(200, {}, '{"answers": [')]
        client = self.jev([*failures, HttpResult(200, {}, '{"answers": []}')], sleeps)
        client.create(model="m", input="x", questions=[])
        self.assertEqual(len(sleeps), len(failures))

    def test_gives_up_after_minutes_of_rate_limit(self) -> None:
        """Waits grow to a limit, last well over a minute in all, and the error then reaches the caller."""

        sleeps: list[float] = []
        with self.assertRaises(LLMProviderError) as caught:
            self.jev([HttpResult(429, {}, "limit")] * 9, sleeps).create(model="m", input="x", questions=[])
        self.assertEqual((caught.exception.status_code, len(sleeps)), (429, 8))
        self.assertGreater(sum(sleeps), 80)
        self.assertLessEqual(max(sleeps), 60)
        with self.assertRaises(LLMProviderError):
            self.jev([TimeoutError("slow")] * 9, []).create(model="m", input="x", questions=[])

    def test_final_errors_are_not_repeated(self) -> None:
        """A wrong key or request fails at once."""

        sleeps: list[float] = []
        with self.assertRaises(LLMProviderError):
            self.jev([HttpResult(401, {}, "no")], sleeps).create(model="m", input="x", questions=[])
        refused = sdk_error(401)
        with self.assertRaises(type(refused)):
            self.writer(refused, 1, sleeps)[0].parse(model="m", instructions="i", input="x", text_format=TopicBirth)
        self.assertEqual(sleeps, [])

    def test_writer_waits_like_decisions(self) -> None:
        """The writer repeats the errors of the SDK, waits as long as the server asks, and keeps its answer format."""

        for error, shortest in ((sdk_error(429, {"retry-after": "20"}), 20), (sdk_error(503), 0.75), (connection_error(), 0.75)):
            sleeps: list[float] = []
            client, sent = self.writer(error, 2, sleeps)
            client.parse(model="m", instructions="i", input="x", text_format=TopicBirth)
            self.assertEqual((len(sent), {request["response_format"]["type"] for request in sent}), (3, {"json_schema"}))
            self.assertTrue(len(sleeps) == 2 and min(sleeps) >= shortest, sleeps)

    def test_calls_refused_together_do_not_return_together(self) -> None:
        """Each call waits its own time."""

        sleeps: list[float] = []
        for _ in range(20):
            self.jev([HttpResult(429, {}, ""), HttpResult(200, {}, '{"answers": []}')], sleeps).create(model="m", input="x", questions=[])
        self.assertGreater(len(set(sleeps)), 15)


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
                payload = TOPIC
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
            text_format=TopicBirth,
            max_output_tokens=2000,
        )
        self.assertEqual(formats_seen, ["json_schema", "json_object"])
        self.assertEqual(res.status, "completed")
        self.assertIsInstance(res.output_parsed, TopicBirth)
        self.assertEqual(res.output_parsed.name, TOPIC["name"])
        self.assertEqual(res.usage.input_tokens, 100)
        self.assertEqual(res.usage.input_tokens_details.cached_tokens, 20)
        self.assertEqual(res.usage.output_tokens, 60)

        adapter.parse(
            model="qwen/qwen3-235b-a22b",
            instructions="Write Vietnamese JSON",
            input="Evidence 2",
            text_format=TopicBirth,
        )
        self.assertEqual(formats_seen, ["json_schema", "json_object", "json_object"])

    def test_reasoning_effort_is_sent_as_asked(self) -> None:
        """Every effort reaches the provider; only a call that names none leaves the choice to it."""

        sent: list[dict] = []

        class _FakeCompletions:
            def create(self, **kwargs):
                sent.append(kwargs)
                return SimpleNamespace(choices=[], usage=None)

        adapter = OpenAICompatResponsesClient(api_key="k", base_url="https://api.sandbase.ai/v1",
                                              sdk_client=SimpleNamespace(chat=SimpleNamespace(completions=_FakeCompletions())))
        for reasoning in ({"effort": "none"}, {"effort": "low"}, None):
            adapter.parse(model="m", instructions="i", input="x", text_format=TopicBirth, reasoning=reasoning)
        self.assertEqual([request.get("reasoning_effort") for request in sent], ["none", "low", None])
        self.assertNotIn("reasoning_effort", sent[2])

    def test_warns_on_reasoning_tokens_with_effort_none_and_output_overflow(self) -> None:
        """Warn on unexpected reasoning tokens under effort=none and on output exceeding max_output_tokens."""

        responses: list[object] = []

        class _FakeCompletions:
            def create(self, **kwargs):
                _ = kwargs
                return responses.pop(0)

        adapter = OpenAICompatResponsesClient(
            api_key="k",
            base_url="https://api.sandbase.ai/v1",
            sdk_client=SimpleNamespace(chat=SimpleNamespace(completions=_FakeCompletions())),
        )
        ok_msg = SimpleNamespace(content=json.dumps(TOPIC, ensure_ascii=False), refusal=None)

        # Case 1: completed with reasoning_tokens > 0 while reasoning_effort=none.
        responses.append(SimpleNamespace(
            choices=[SimpleNamespace(finish_reason="stop", message=ok_msg)],
            usage=SimpleNamespace(prompt_tokens=100, completion_tokens=150, completion_tokens_details=SimpleNamespace(reasoning_tokens=120)),
        ))
        with self.assertLogs("trend_processor.processing.llm_clients", level="WARNING") as logs:
            res = adapter.parse(model="m", instructions="i", input="x", text_format=TopicBirth, reasoning={"effort": "none"}, max_output_tokens=4000)
        self.assertEqual(res.status, "completed")
        self.assertTrue(any("reasoning_tokens=120" in line and "reasoning_effort=none" in line for line in logs.output))
        self.assertFalse(any("exceeded max_output_tokens" in line for line in logs.output))

        # Case 2: truncated by length with reasoning_tokens > 0 while reasoning_effort=none.
        responses.append(SimpleNamespace(
            choices=[SimpleNamespace(finish_reason="length", message=SimpleNamespace(content="", refusal=None))],
            usage=SimpleNamespace(prompt_tokens=100, completion_tokens=4000, completion_tokens_details=SimpleNamespace(reasoning_tokens=3950)),
        ))
        with self.assertLogs("trend_processor.processing.llm_clients", level="WARNING") as logs:
            res = adapter.parse(model="m", instructions="i", input="x", text_format=TopicBirth, reasoning={"effort": "none"}, max_output_tokens=4000)
        self.assertEqual((res.status, res.incomplete_details.reason), ("incomplete", "max_output_tokens"))
        self.assertTrue(any("reasoning_tokens=3950" in line for line in logs.output))
        self.assertFalse(any("exceeded max_output_tokens" in line for line in logs.output))

        # Case 3: reasoning requested explicitly -> no warning.
        responses.append(SimpleNamespace(
            choices=[SimpleNamespace(finish_reason="stop", message=ok_msg)],
            usage=SimpleNamespace(prompt_tokens=100, completion_tokens=500, completion_tokens_details=SimpleNamespace(reasoning_tokens=400)),
        ))
        with self.assertNoLogs("trend_processor.processing.llm_clients", level="WARNING"):
            res = adapter.parse(model="m", instructions="i", input="x", text_format=TopicBirth, reasoning={"effort": "low"}, max_output_tokens=4000)
        self.assertEqual(res.status, "completed")

        # Case 4: output_tokens exceeds max_output_tokens without finish_reason=length.
        responses.append(SimpleNamespace(
            choices=[SimpleNamespace(finish_reason="stop", message=ok_msg)],
            usage=SimpleNamespace(prompt_tokens=100, completion_tokens=150, completion_tokens_details=SimpleNamespace(reasoning_tokens=0)),
        ))
        with self.assertLogs("trend_processor.processing.llm_clients", level="WARNING") as logs:
            res = adapter.parse(model="m", instructions="i", input="x", text_format=TopicBirth, reasoning={"effort": "none"}, max_output_tokens=100)
        self.assertEqual(res.status, "completed")
        self.assertTrue(any("exceeded max_output_tokens" in line and "output_tokens=150 max_output_tokens=100" in line for line in logs.output))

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
                return SimpleNamespace(
                    choices=[SimpleNamespace(finish_reason="stop", message=SimpleNamespace(content=json.dumps(TOPIC, ensure_ascii=False), refusal=None))],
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

        evidence = TopicEvidence(50, {"news": 50}, [EvidencePost("doc-1", "Bán kết Pickleball VTV Cup", "news", "14/12", "recent")])
        written = LLMTopicWriter(settings, client=split_client).write(evidence)
        self.assertEqual((written.status, written.identity.name), ("OK", TOPIC["name"]))
        self.assertEqual(written.content["entities"], TOPIC["entities"])
        self.assertEqual(written.usage["input_tokens"], 300)

        review = LLMTopicReviewer(settings, client=split_client).review(ReviewInput(["pickleball vtv cup"], TOPIC["name"], None, "bài"))
        self.assertTrue(review.complete)
        self.assertEqual((review.keywords[0].decision, review.usage["input_tokens"]), ("APPROVE", 200))

    def test_self_hosted_decisions_need_an_address(self) -> None:
        """An OpenAI-compatible decision server must name its URL; its key never falls back to the OpenAI one."""

        env = {**BASE_ENV, "LLM_DECISION_PROVIDER": "openai_compat", "LLM_DECISION_MODEL": "qwen", "LLM_RESPONSE_PROVIDER": "openai_compat",
               "LLM_RESPONSE_BASE_URL": "http://llm/v1", "LLM_RESPONSE_MODEL": "qwen"}
        with self.assertRaises(ValueError):
            LLMSettings.from_env(env)
        settings = LLMSettings.from_env({**env, "LLM_DECISION_BASE_URL": "http://llm/v1"})
        with self.assertRaisesRegex(ValueError, "LLM_DECISION_API_KEY"):
            build_llm_client(settings, env={"OPENAI_API_KEY": "sk", "LLM_RESPONSE_API_KEY": "own"})
        client = build_llm_client(settings, env={"LLM_RESPONSE_API_KEY": "own", "LLM_DECISION_API_KEY": "own"})
        self.assertIsInstance(client.decisions, LogprobDecisionsClient)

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

    def test_sandbase_serves_both_calls_with_its_own_key(self) -> None:
        settings = LLMSettings.from_env({
            **BASE_ENV,
            "LLM_DECISION_PROVIDER": "jev",
            "LLM_DECISION_MODEL": "typesafe/jev-1.16",
            "LLM_DECISION_BASE_URL": "https://api.sandbase.ai/v1/decisions",
            "LLM_RESPONSE_PROVIDER": "openai_compat",
            "LLM_RESPONSE_BASE_URL": "https://api.sandbase.ai/v1",
            "LLM_RESPONSE_MODEL": "deepseek/deepseek-v4.1-flash",
        })
        assert settings is not None
        others = {"OPENAI_API_KEY": "openai", "TYPESAFE_API_KEY": "typesafe"}
        client = build_llm_client(settings, env={**others, "SANDBASE_API_KEY": "sandbase"})
        self.assertIsInstance(client.decisions, JevDecisionsClient)
        self.assertEqual((client.decisions._api_key, client.responses._api_key), ("sandbase", "sandbase"))
        with self.assertRaises(ValueError):
            build_llm_client(settings, env=others)

    def test_only_the_host_name_makes_an_address_sandbase(self) -> None:
        self.assertTrue(_is_sandbase("https://api.sandbase.ai/v1"))
        for address in (None, "", "https://example.com/sandbase.ai", "https://notsandbase.ai/v1"):
            self.assertFalse(_is_sandbase(address))

    def test_jev_answers_yes_or_no_with_its_own_type(self) -> None:
        sent: list[dict] = []

        def fake_post(url, headers, body, timeout):
            sent.append(json.loads(body)["questions"])
            return HttpResult(200, {}, json.dumps({"answers": {"post_1": {"noul": 0.9, "type": "noul"}, "post_2": {"noul": 0, "type": "noul"}}}))

        questions = [yes_no_question(name, "It counts.") for name in ("post_1", "post_2", "post_3")]
        answers = JevDecisionsClient(api_key="k", transport=fake_post).create(model="m", input="x", questions=[*questions, QUESTIONS[0]]).answers
        self.assertEqual(sent[0]["post_1"], {"type": "noul", "instructions": "It counts."})
        self.assertEqual(sent[0]["coherence"]["type"], "choice")
        self.assertEqual([judgement_from(answer).of("YES") for answer in answers[:2]], [0.9, 0.0])
        self.assertEqual([answer.choice for answer in answers[:2]], ["YES", "NO"])
        self.assertEqual(answers[2].type, "refusal")

    def test_a_proxy_timeout_is_asked_again(self) -> None:
        replies = [HttpResult(524, {}, "timeout"), HttpResult(200, {}, json.dumps({"answers": {}}))]
        client = JevDecisionsClient(api_key="k", transport=lambda *_: replies.pop(0), sleep=lambda _: None, max_retries=1)
        self.assertEqual(client.create(model="m", input="x", questions=QUESTIONS[:1]).answers[0].type, "refusal")


if __name__ == "__main__":
    unittest.main()
