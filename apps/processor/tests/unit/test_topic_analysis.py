"""Unit tests for ANALYZE_TOPICS: LLM settings, OpenAI request shapes, result parsing and re-analysis policy."""

from __future__ import annotations

import unittest
from datetime import datetime, timezone
from types import SimpleNamespace

from openai.lib._pydantic import to_strict_json_schema
from openai.types.decision import Decision
from trend_processor.config import LLMSettings
from trend_processor.processing.topic_analysis import (
    DESCRIBE_INSTRUCTIONS,
    DOMAINS,
    PROMPT_VERSION,
    QUESTIONS,
    AnalyzerIdentity,
    AnalyzerResult,
    Judgement,
    OpenAITopicAnalyzer,
    TopicDescription,
    TopicEvidencePost,
    TopicInput,
    clean_key_points,
    clean_queries,
    judgement_from,
    normalize_query,
    render_evidence,
)
from trend_processor.steps.analyze_topics import (
    analysis_document,
    history_record,
    jaccard,
    name_to_keep,
    needs_analysis,
    proposes_keywords,
)
from trend_processor.storage.processing import (
    KEYWORD_PROPOSALS,
    SCRAPER_KEYWORDS,
    proposal_id,
    propose_keywords,
)

ENV = {"LLM_PROVIDER": "openai", "LLM_MODEL": "gpt-6-luna", "LLM_REASONING_EFFORT": "low", "LLM_MAX_OUTPUT_TOKENS": "4000",
       "LLM_TIMEOUT_SECONDS": "120", "LLM_REANALYZE_JACCARD": "0.7", "LLM_INCOHERENT_FLAG_MIN": "0.5"}
USAGE = {"input_tokens": 1000, "input_tokens_details": {"cached_tokens": 200, "cache_write_tokens": 0}, "output_tokens": 0,
         "output_tokens_details": {"reasoning_tokens": 0}, "total_tokens": 1000}
TOPIC = TopicInput("topic-1", [("giá vàng", 0.4), ("vàng", 0.3)], 120, {"tiktok": 80, "threads": 40},
                   ["Giá vàng   hôm nay tăng mạnh", "x" * 900])


def decision(coherence: dict | None = None, *, domain: bool = True) -> Decision:
    """Build a real SDK `Decision` with a coherence answer (or a refusal), a scope answer and a domain answer."""

    answers = [coherence or {"type": "refusal", "name": "coherence"},
               {"type": "choice", "name": "scope", "choice": "EVENT", "confidence": 0.9,
                "probabilities": [{"value": "EVENT", "probability": 0.9}, {"value": "GENERAL", "probability": 0.1}]}]
    if domain:
        answers.append({"type": "choice", "name": "domain", "choice": "ECONOMY", "confidence": 0.8,
                        "probabilities": [{"value": "ECONOMY", "probability": 0.8}, {"value": "NEWS", "probability": 0.2}]})
    return Decision.model_validate({"answers": answers, "model": "gpt-6-luna", "usage": USAGE})


def response(*, parsed: TopicDescription | None = None, refusal: bool = False, incomplete: str | None = None) -> SimpleNamespace:
    """Build a Responses result with the attributes the analyzer reads."""

    content = [SimpleNamespace(type="refusal", refusal="no")] if refusal else [SimpleNamespace(type="output_text", parsed=parsed)]
    usage = SimpleNamespace(input_tokens=900, input_tokens_details=SimpleNamespace(cached_tokens=100), output_tokens=150,
                            output_tokens_details=SimpleNamespace(reasoning_tokens=60))
    return SimpleNamespace(output=[SimpleNamespace(type="reasoning"), SimpleNamespace(type="message", content=content)],
                           status="incomplete" if incomplete else "completed",
                           incomplete_details=SimpleNamespace(reason=incomplete) if incomplete else None,
                           output_parsed=parsed, usage=usage)


class FakeClient:
    """Records calls to `decisions.create` and `responses.parse`."""

    def __init__(self, decided: Decision, responded: SimpleNamespace) -> None:
        """Remember the canned results."""

        self.calls: dict[str, dict] = {}
        self.decisions = SimpleNamespace(create=lambda **kwargs: self._record("decisions", kwargs, decided))
        self.responses = SimpleNamespace(parse=lambda **kwargs: self._record("responses", kwargs, responded))

    def _record(self, name: str, kwargs: dict, result: object) -> object:
        """Store the keyword arguments and return the canned result."""

        self.calls[name] = kwargs
        return result


class SettingsTests(unittest.TestCase):
    """`LLM_*` variables."""

    def test_unset_provider_disables_analysis(self) -> None:
        """Without a provider the step skips instead of failing."""

        self.assertIsNone(LLMSettings.from_env({}))

    def test_values_are_validated(self) -> None:
        """Provider, effort and fractions are checked."""

        settings = LLMSettings.from_env(ENV)
        self.assertEqual((settings.model, settings.reasoning_effort, settings.incoherent_flag_min), ("gpt-6-luna", "low", 0.5))
        self.assertEqual(settings.concurrency, 4)
        self.assertEqual(LLMSettings.from_env({**ENV, "LLM_CONCURRENCY": "8"}).concurrency, 8)
        self.assertTrue(settings.cache)
        self.assertFalse(LLMSettings.from_env({**ENV, "LLM_CACHE": "False"}).cache)
        for key, value in (("LLM_PROVIDER", "anthropic"), ("LLM_REASONING_EFFORT", "fast"), ("LLM_REANALYZE_JACCARD", "1.5"),
                           ("LLM_MAX_OUTPUT_TOKENS", "0"), ("LLM_CONCURRENCY", "0"), ("LLM_CACHE", "maybe")):
            with self.assertRaises(ValueError):
                LLMSettings.from_env({**ENV, key: value})


class AnalyzerTests(unittest.TestCase):
    """Request shapes and parsing of both OpenAI calls."""

    def setUp(self) -> None:
        """Build settings."""

        self.settings = LLMSettings.from_env(ENV)

    def test_requests_and_successful_result(self) -> None:
        """Decisions gets both questions; Responses gets strict output, effort, store=False and no temperature."""

        coherence = {"type": "choice", "name": "coherence", "choice": "MIXED", "confidence": 0.55,
                     "probabilities": [{"value": "COHERENT", "probability": 0.3}, {"value": "MIXED", "probability": 0.55},
                                       {"value": "INCOHERENT", "probability": 0.15}]}
        described = TopicDescription(name="Giá vàng tăng", summary="Bài nói về giá vàng.",
                                     key_points=["- Giá vàng SJC tăng mạnh đầu phiên", "giá vàng sjc tăng mạnh đầu phiên", "  ", "Phản ứng người mua trên Threads"],
                                     search_queries=["Giá  Vàng hôm nay", "giá vàng hôm nay", "  ", "vàng SJC", "vàng nhẫn", "thừa"])
        client = FakeClient(decision(coherence), response(parsed=described))
        result = OpenAITopicAnalyzer(self.settings, client).analyze(TOPIC)
        decided, responded = client.calls["decisions"], client.calls["responses"]
        self.assertEqual((decided["model"], [q["name"] for q in decided["questions"]]), ("gpt-6-luna", ["coherence", "scope", "domain"]))
        self.assertEqual(responded["input"], decided["input"] + "\nScored scope: EVENT", "shared prefix, then the scope")
        self.assertEqual((responded["text_format"], responded["reasoning"], responded["store"], responded["max_output_tokens"]),
                         (TopicDescription, {"effort": "low"}, False, 4000))
        self.assertNotIn("temperature", responded)
        self.assertNotIn("top_p", responded)
        self.assertEqual((result.description_status, result.name), ("OK", "Giá vàng tăng"))
        self.assertEqual((result.coherence.choice, result.coherence.probabilities["INCOHERENT"]), ("MIXED", 0.15))
        self.assertEqual(result.scope.choice, "EVENT")
        self.assertEqual((result.domain.choice, result.domain.probabilities), ("ECONOMY", {"ECONOMY": 0.8, "NEWS": 0.2}))
        self.assertEqual(result.usage, {"input_tokens": 1900, "cached_tokens": 300, "output_tokens": 150, "reasoning_tokens": 60})
        self.assertEqual(result.search_queries, ("giá vàng hôm nay", "vàng sjc", "vàng nhẫn"))
        self.assertEqual(result.key_points, ("Giá vàng SJC tăng mạnh đầu phiên", "Phản ứng người mua trên Threads"))
        self.assertIn("search_queries", responded["instructions"])
        self.assertIn("key_points", responded["instructions"])

        with_prev = TopicInput("topic-1", TOPIC.keywords, TOPIC.size, TOPIC.sources, TOPIC.posts,
                               previous_name="Diễn biến giá vàng trong nước")
        prev_client = FakeClient(decision(coherence), response(parsed=described))
        OpenAITopicAnalyzer(self.settings, prev_client).analyze(with_prev)
        self.assertNotIn("Current topic name", prev_client.calls["decisions"]["input"])
        self.assertTrue(prev_client.calls["responses"]["input"].startswith(prev_client.calls["decisions"]["input"]))
        self.assertIn("Current topic name", prev_client.calls["responses"]["input"])

    def test_refusals_and_incomplete_output(self) -> None:
        """A refused question or description is recorded per part; a truncated response is INCOMPLETE."""

        refused = OpenAITopicAnalyzer(self.settings, FakeClient(decision(), response(refusal=True))).analyze(TOPIC)
        self.assertEqual((refused.coherence.status, refused.scope.status, refused.description_status), ("REFUSED", "OK", "REFUSED"))
        no_domain = OpenAITopicAnalyzer(self.settings, FakeClient(decision(domain=False), response(refusal=True))).analyze(TOPIC)
        self.assertEqual((no_domain.domain.status, no_domain.domain.choice), ("REFUSED", None), "a missing domain answer is a refusal")
        truncated = OpenAITopicAnalyzer(self.settings, FakeClient(decision(), response(incomplete="max_output_tokens"))).analyze(TOPIC)
        self.assertEqual((truncated.description_status, truncated.incomplete_reason, truncated.name, truncated.search_queries),
                         ("INCOMPLETE", "max_output_tokens", None, ()))

    def test_description_schema_is_valid_for_strict_mode(self) -> None:
        """The SDK turns TopicDescription into a strict schema: every field required, no extras, no length keywords."""

        schema = to_strict_json_schema(TopicDescription)
        self.assertEqual((schema["type"], sorted(schema["required"]), schema["additionalProperties"]),
                         ("object", ["key_points", "name", "search_queries", "summary"], False))
        for spec in schema["properties"].values():
            self.assertEqual(set(spec) - {"title", "type", "description", "items"}, set())
        self.assertEqual(schema["properties"]["search_queries"]["items"], {"type": "string"})
        self.assertEqual(schema["properties"]["key_points"]["items"], {"type": "string"})

    def test_queries_are_normalized_like_server_keywords(self) -> None:
        """Lowercase, collapsed whitespace, 1 to 200 characters; duplicates dropped and at most three kept."""

        self.assertEqual(normalize_query("  Bão   Yagi\tmiền Bắc "), "bão yagi miền bắc")
        self.assertIsNone(normalize_query(" \n "))
        self.assertEqual(normalize_query("ạ" * 200), "ạ" * 200)
        self.assertIsNone(normalize_query("ạ" * 201))
        self.assertEqual(clean_queries(["A", "a", "b", "", "c", "d"]), ("a", "b", "c"))

    def test_evidence_and_questions(self) -> None:
        """Posts are clipped and whitespace-collapsed with optional metadata tags; every choice has a description."""

        evidence = render_evidence(TOPIC)
        self.assertIn("Giá vàng hôm nay tăng mạnh", evidence)
        self.assertIn("tiktok: 80", evidence)
        self.assertLess(len(evidence), 700, "posts are clipped to 400 characters")
        rich = TopicInput("topic-2", [("vàng", 0.5)], 50, {"news": 30, "threads": 20},
                          [TopicEvidencePost("Bản tin chiều 03/11", source="news", published_at="03/11", role="representative")])
        self.assertIn("[1] (representative | news | 03/11) Bản tin chiều 03/11", render_evidence(rich))
        self.assertNotIn("Channels:", render_evidence(rich), "channel and day lines are optional")
        spread = TopicInput("topic-3", [("nấu ăn", 0.5)], 40, {"tiktok": 40}, ["Món ngon hôm nay"],
                            channels=3, top_channel_counts=(36, 3, 1), posts_per_day=(("01/11", 10), ("02/11", 30)))
        evidence = render_evidence(spread)
        self.assertIn("Channels: 3 distinct; largest channels: 36 (90%), 3 (8%), 1 (2%)", evidence)
        self.assertIn("Posts per day: 01/11: 10, 02/11: 30", evidence)
        self.assertLess(evidence.index("Posts per day"), evidence.index("Sample posts"))
        self.assertEqual(clean_key_points(["• Ý 1", "ý 1", "", "Ý 2", "Ý 3", "Ý 4", "Ý 5", "Ý 6"]),
                         ("Ý 1", "Ý 2", "Ý 3", "Ý 4", "Ý 5"))
        for question in QUESTIONS:
            self.assertTrue(all(choice.get("description") for choice in question["choices"]))
        domain_question = next(question for question in QUESTIONS if question["name"] == "domain")
        self.assertEqual(tuple(choice["value"] for choice in domain_question["choices"]), DOMAINS)
        self.assertEqual(len(DOMAINS), 8, "seven areas plus OTHER (plan v0.9.1 3.13)")
        self.assertEqual(judgement_from(None).status, "REFUSED")


class PolicyTests(unittest.TestCase):
    """When a topic is analyzed again and what is stored."""

    identity = AnalyzerIdentity("openai", "gpt-6-luna", "low")

    def test_reanalysis_policy(self) -> None:
        """New topics, changed identities and drifted members are analyzed; retries and stable topics reuse."""

        members = {"old": {"a", "b", "c", "d"}, "run": {"a", "b", "c", "d", "e"}, "drift": {"a", "x", "y", "z"}}.__getitem__
        stored = {"identity_key": self.identity.key, "analyzed_run_id": "old"}
        self.assertTrue(needs_analysis(None, self.identity, "run", members, 0.7))
        self.assertTrue(needs_analysis({**stored, "identity_key": "other"}, self.identity, "run", members, 0.7))
        self.assertFalse(needs_analysis(stored, self.identity, "run", members, 0.7))
        self.assertTrue(needs_analysis(stored, self.identity, "drift", members, 0.7))
        self.assertFalse(needs_analysis({**stored, "analyzed_run_id": "run"}, self.identity, "run", members, 0.7))
        self.assertEqual(jaccard(set(), set()), 1.0)

    def test_flag_follows_incoherent_probability(self) -> None:
        """`flagged` compares P(INCOHERENT) with the threshold and is None when coherence was refused."""

        def result(coherence: Judgement) -> AnalyzerResult:
            return AnalyzerResult("OK", "Tên", "Tóm tắt", None, coherence, Judgement("OK", "EVENT", 0.9, {"EVENT": 0.9}), {})

        high = Judgement("OK", "INCOHERENT", 0.6, {"COHERENT": 0.1, "MIXED": 0.3, "INCOHERENT": 0.6})
        low = Judgement("OK", "COHERENT", 0.8, {"COHERENT": 0.8, "MIXED": 0.15, "INCOHERENT": 0.05})
        self.assertTrue(analysis_document(result(high), self.identity, run_id="r", flag_min=0.5)["flagged"])
        self.assertFalse(analysis_document(result(low), self.identity, run_id="r", flag_min=0.5)["flagged"])
        stored = analysis_document(result(Judgement("REFUSED")), self.identity, run_id="r", flag_min=0.5)
        self.assertIsNone(stored["flagged"])
        self.assertEqual((stored["identity_key"], stored["analyzed_run_id"], stored["prompt_version"]),
                         (self.identity.key, "r", PROMPT_VERSION))
        for noise_scope in ("NOISE", "COMMERCIAL", "CHITCHAT"):
            noise_res = AnalyzerResult("OK", "Tên", "Tóm tắt", None, low, Judgement("OK", noise_scope, 0.9, {noise_scope: 0.9}), {})
            self.assertTrue(analysis_document(noise_res, self.identity, run_id="r", flag_min=0.5)["flagged"])

    def test_domain_is_stored_raw_with_probabilities(self) -> None:
        """The raw domain answer is stored for every scope, NOISE included, and copied into the history (ADR-0047)."""

        coherent = Judgement("OK", "COHERENT", 0.9, {"INCOHERENT": 0.02})
        drama = Judgement("OK", "DRAMA", 0.7, {"DRAMA": 0.7, "ENTERTAINMENT": 0.3})
        for scope in ("EVENT", "NOISE"):
            result = AnalyzerResult("OK", "Tên", "Tóm tắt", None, coherent, Judgement("OK", scope, 0.9, {scope: 0.9}), {},
                                    domain=drama)
            stored = analysis_document(result, self.identity, run_id="r", flag_min=0.5)
            self.assertEqual((stored["domain"], stored["domain_probabilities"], stored["judgement_status"]["domain"]),
                             ("DRAMA", {"DRAMA": 0.7, "ENTERTAINMENT": 0.3}, "OK"))
        history = history_record({"_id": "t1", "size": 3}, stored, run_id="r", evaluated_at=datetime(2026, 12, 6, tzinfo=timezone.utc),
                                 namespace=None, reason="new")
        self.assertEqual((history["domain"], history["domain_probabilities"]), ("DRAMA", {"DRAMA": 0.7, "ENTERTAINMENT": 0.3}))
        legacy = AnalyzerResult("OK", "Tên", "Tóm tắt", None, coherent, Judgement("OK", "EVENT", 0.9, {"EVENT": 0.9}), {})
        stored = analysis_document(legacy, self.identity, run_id="r", flag_min=0.5)
        self.assertEqual((stored["domain"], stored["judgement_status"]["domain"]), (None, "REFUSED"))

    def test_flagged_topics_keep_no_lists(self) -> None:
        """Decisions, not the description prompt, decide that a flagged topic keeps no key points or queries (ADR-0039)."""

        def result(coherence: Judgement, scope: str = "EVENT") -> AnalyzerResult:
            return AnalyzerResult("OK", "Tên", "Tóm tắt", None, coherence, Judgement("OK", scope, 0.9, {scope: 0.9}), {},
                                  ("bão yagi",), ("Ý chính",))

        incoherent = Judgement("OK", "INCOHERENT", 0.7, {"INCOHERENT": 0.7})
        coherent = Judgement("OK", "COHERENT", 0.9, {"INCOHERENT": 0.02})
        for flagged in (result(incoherent), result(coherent, "NOISE")):
            stored = analysis_document(flagged, self.identity, run_id="r", flag_min=0.5)
            self.assertEqual((stored["flagged"], stored["key_points"], stored["search_queries"]), (True, [], []))
        for kept in (result(coherent), result(Judgement("REFUSED"))):
            stored = analysis_document(kept, self.identity, run_id="r", flag_min=0.5)
            self.assertEqual((stored["key_points"], stored["search_queries"]), (["Ý chính"], ["bão yagi"]))

    def test_description_prompt_does_not_judge_coherence(self) -> None:
        """The Responses instructions only ask for writing; coherence is the Decisions question."""

        self.assertNotIn("no shared subject", DESCRIBE_INSTRUCTIONS)
        self.assertNotIn("empty list", DESCRIBE_INSTRUCTIONS)

    def test_previous_name_only_sent_to_responses(self) -> None:
        """`previous_name` is appended after the shared evidence prefix for Responses, leaving Decisions unbiased."""

        from trend_processor.processing.topic_analysis import render_describe_input

        topic = TopicInput("topic-4", [("olympia", 0.5)], 80, {"news": 80}, ["Chung kết Olympia 2026"],
                           previous_name="Chung kết Đường lên đỉnh Olympia 2026")
        evidence = render_evidence(topic)
        describe = render_describe_input(topic, evidence)
        self.assertNotIn("Current topic name", evidence)
        self.assertTrue(describe.startswith(evidence))
        self.assertIn("Current topic name (keep unless inaccurate or breaking the naming rules): Chung kết Đường lên đỉnh Olympia 2026", describe)
        self.assertEqual(render_describe_input(TopicInput("topic-5", [("x", 1.0)], 10, {"news": 10}, ["Bài 1"])),
                         render_evidence(TopicInput("topic-5", [("x", 1.0)], 10, {"news": 10}, ["Bài 1"])))

    def test_scored_scope_precedes_previous_name(self) -> None:
        """The scored scope follows the shared evidence prefix and comes before the name to keep."""

        from trend_processor.processing.topic_analysis import render_describe_input

        topic = TopicInput("topic-6", [("vàng", 0.5)], 40, {"news": 40}, ["Giá vàng hôm nay"], previous_name="Giá vàng")
        evidence = render_evidence(topic)
        lines = render_describe_input(topic, evidence, "GENERAL").removeprefix(evidence).splitlines()
        self.assertEqual(lines[1:], ["Scored scope: GENERAL",
                                     "Current topic name (keep unless inaccurate or breaking the naming rules): Giá vàng"])
        self.assertNotIn("Scored scope", render_describe_input(topic, evidence, None))

    def test_analyzer_sends_scored_scope_to_description(self) -> None:
        """The description call receives the scope the Decisions call just chose."""

        client = SimpleNamespace(decisions=SimpleNamespace(create=lambda **_: decision()),
                                 responses=SimpleNamespace(parse=lambda **kwargs: captured.update(kwargs) or response(
                                     parsed=TopicDescription(name="Giá vàng", summary="Tóm tắt.", key_points=[], search_queries=[]))))
        captured: dict = {}
        OpenAITopicAnalyzer(LLMSettings.from_env(ENV), client=client).analyze(TOPIC)
        self.assertIn("\nScored scope: EVENT", captured["input"])

    def test_name_to_keep_only_from_current_prompt(self) -> None:
        """Names written under older naming rules are not offered for keeping."""

        self.assertEqual(name_to_keep({"name": "Giá vàng", "prompt_version": PROMPT_VERSION}), "Giá vàng")
        self.assertEqual(name_to_keep({"name": "Giá vàng", "prompt_version": "topic-analysis-v8"}), "Giá vàng",
                         "v9 only added the domain question, so v8 names follow the current naming rules")
        self.assertIsNone(name_to_keep({"name": "Diễn biến giá vàng và thế giới", "prompt_version": "topic-analysis-v7"}))
        self.assertIsNone(name_to_keep(None))

    def test_instruction_examples_follow_the_rules(self) -> None:
        """Every 'good' example in the instructions passes the mechanical naming checks."""

        import re

        from trend_processor.processing.naming_rules import name_violations

        goods = re.findall(r"-> '([^']+)'", DESCRIBE_INSTRUCTIONS)
        self.assertGreaterEqual(len(goods), 6)
        for good in goods:
            with self.subTest(name=good):
                self.assertEqual(name_violations(good), ())

    def test_non_vietnamese_cluster_filter(self) -> None:
        """Foreign-language clusters are detected deterministically while Vietnamese clusters (even with English keywords) pass."""

        from trend_processor.processing.topic_analysis import is_non_vietnamese_cluster
        from trend_processor.steps.analyze_topics import (
            non_vietnamese_analysis_document,
        )

        french_posts = [
            "Manifestations à Paris contre la réforme en France",
            "Des affrontements éclatent dans les rues de Paris",
            "Paris protests escalate across several districts",
            "Émeutes et blocages en France ce week-end",
            "Breaking: police deploy tear gas in Paris",
        ]
        flagged, ratio = is_non_vietnamese_cluster(french_posts)
        self.assertTrue(flagged)
        self.assertEqual(ratio, 0.0)

        mixed_vi_posts = [
            "BIGBANG Hanoi concert day 1 #cosmos",
            "Vé concert BIGBANG ở Hà Nội đang tăng mạnh",
            "Fan Việt đổ về sân vận động xem đêm diễn",
            "Review đêm diễn cực cháy tại Mỹ Đình",
            "Check-in concert quá đã luôn mọi người ơi",
        ]
        flagged_vi, ratio_vi = is_non_vietnamese_cluster(mixed_vi_posts)
        self.assertFalse(flagged_vi)
        self.assertGreaterEqual(ratio_vi, 0.8)

        # Too few posts never trigger the filter.
        self.assertFalse(is_non_vietnamese_cluster(french_posts[:3])[0])

        stored = non_vietnamese_analysis_document(self.identity, run_id="r-nv", vi_ratio=0.05)
        self.assertEqual((stored["flagged"], stored["scope"], stored["non_vietnamese"], stored["description_status"]),
                         (True, "NOISE", True, "SKIPPED_NON_VIETNAMESE"))
        self.assertEqual((stored["key_points"], stored["search_queries"], stored["usage"]["input_tokens"]), ([], [], 0))
        self.assertFalse(proposes_keywords(stored))

    def test_only_coherent_unflagged_events_propose_keywords(self) -> None:
        """Proposals need COHERENT, flagged exactly False, scope EVENT and at least one query."""

        eligible = {"coherence": "COHERENT", "flagged": False, "scope": "EVENT", "search_queries": ["bão yagi"]}
        self.assertTrue(proposes_keywords(eligible))
        for change in ({"coherence": "MIXED"}, {"flagged": True}, {"flagged": None}, {"scope": "GENERAL"}, {"search_queries": []}):
            self.assertFalse(proposes_keywords({**eligible, **change}), change)
        result = AnalyzerResult("OK", "Tên", "Tóm tắt", None, Judgement("OK", "COHERENT", 0.9, {"INCOHERENT": 0.01}),
                                Judgement("OK", "EVENT", 0.9, {"EVENT": 0.9}), {}, ("bão yagi",))
        self.assertTrue(proposes_keywords(analysis_document(result, self.identity, run_id="r", flag_min=0.5)))

    def test_proposal_id_is_deterministic(self) -> None:
        """The same query always maps to the same UUIDv5."""

        self.assertEqual(proposal_id("bão yagi"), proposal_id("bão yagi"))
        self.assertNotEqual(proposal_id("bão yagi"), proposal_id("bão yagi 2"))
        self.assertEqual(proposal_id("bão yagi")[14], "5")

    def test_proposals_keep_the_run_namespace(self) -> None:
        """Live runs store namespace None and backtest series their own, so only live proposals reach the queue (ADR-0038)."""

        db = FakeProposalDatabase(crawled={"giá vàng"})
        created_at = datetime(2026, 12, 1, tzinfo=timezone.utc)
        live = propose_keywords(db, topic_id="t1", topic_name="Bão", coherence="COHERENT", queries=["bão yagi", "giá vàng"],
                                run_id="r1", namespace=None, created_at=created_at)
        backtest = propose_keywords(db, topic_id="t2", topic_name="Lũ", coherence="COHERENT", queries=["lũ quét"],
                                    run_id="r2", namespace="bt-series", created_at=created_at)
        self.assertEqual((live, backtest), (1, 1))
        self.assertEqual(db.proposals[proposal_id("bão yagi")]["namespace"], None)
        self.assertEqual(db.proposals[proposal_id("lũ quét")]["namespace"], "bt-series")
        self.assertNotIn(proposal_id("giá vàng"), db.proposals)

    def test_renewal_requires_natural_items_and_skips_manual_or_rejected(self) -> None:
        """Expired keywords renew on live runs only with enough organic items; manual stops and rejections stay blocked."""

        created_at = datetime(2026, 12, 2, tzinfo=timezone.utc)
        db = FakeProposalDatabase(
            crawled=set(),
            keyword_rows=[
                {"query": "expired-ok", "is_active": False, "disabled_reason": "TTL"},
                {"query": "expired-manual", "is_active": False, "disabled_reason": "MANUAL"},
                {"query": "still-active", "is_active": True},
            ],
            existing_proposals={
                proposal_id("expired-ok"): {"_id": proposal_id("expired-ok"), "query": "expired-ok", "status": "APPROVED", "revision": 1, "review": {"score": 80}},
                proposal_id("rejected-q"): {"_id": proposal_id("rejected-q"), "query": "rejected-q", "status": "REJECTED", "revision": 1},
            },
        )
        # Too few natural items: renewal is blocked.
        low = propose_keywords(db, topic_id="t1", topic_name="T1", coherence="COHERENT",
                               queries=["expired-ok", "expired-manual", "still-active", "rejected-q"],
                               run_id="r1", namespace=None, created_at=created_at, natural_items_count=2, min_natural_items=3)
        self.assertEqual(low, 0)
        self.assertEqual(db.proposals[proposal_id("expired-ok")]["status"], "APPROVED")

        # Backtest run never renews even with enough natural items.
        bt = propose_keywords(db, topic_id="t1", topic_name="T1", coherence="COHERENT",
                              queries=["expired-ok"], run_id="r2", namespace="bt-series",
                              created_at=created_at, natural_items_count=5, min_natural_items=3)
        self.assertEqual(bt, 0)

        # Live run with enough organic items reopens APPROVED -> PENDING as a renewal.
        ok = propose_keywords(db, topic_id="t1", topic_name="T1", coherence="COHERENT",
                              queries=["expired-ok", "expired-manual", "still-active", "rejected-q"],
                              run_id="r3", namespace=None, created_at=created_at, natural_items_count=5, min_natural_items=3)
        self.assertEqual(ok, 1)
        renewed = db.proposals[proposal_id("expired-ok")]
        self.assertEqual(renewed["status"], "PENDING")
        self.assertTrue(renewed["is_renewal"])
        self.assertEqual(renewed["natural_items_count"], 5)
        self.assertEqual(renewed["revision"], 2)
        self.assertNotIn("review", renewed)
        self.assertEqual(db.proposals[proposal_id("rejected-q")]["status"], "REJECTED")


class FakeProposalDatabase:
    """Minimal `scraper_keywords` and `keyword_proposals` stand-in for `propose_keywords`."""

    def __init__(self, crawled: set[str], keyword_rows: list[dict] | None = None,
                 existing_proposals: dict[str, dict] | None = None) -> None:
        """Store the crawled queries and an optional set of existing keywords and proposals."""

        self.crawled = crawled
        self.keyword_rows = keyword_rows if keyword_rows is not None else [{"query": q, "is_active": True} for q in crawled]
        self.proposals: dict[str, dict] = dict(existing_proposals or {})

    def __getitem__(self, name: str) -> SimpleNamespace:
        """Return the fake collection of one name."""

        if name == SCRAPER_KEYWORDS:
            return SimpleNamespace(find=lambda query, projection: [r for r in self.keyword_rows if r["query"] in query["query"]["$in"]])
        if name == KEYWORD_PROPOSALS:
            return SimpleNamespace(update_one=self._update)
        raise KeyError(name)

    def _update(self, query: dict, update: dict, upsert: bool = False) -> SimpleNamespace:
        """Emulate Mongo `$set`/`$unset`/`$inc` updates and `$setOnInsert` upserts."""

        pid = query["_id"]
        existing = self.proposals.get(pid)
        if not upsert:
            if existing is None or (query.get("status") and existing.get("status") != query["status"]):
                return SimpleNamespace(modified_count=0, upserted_id=None)
            existing.update(update.get("$set", {}))
            for field in update.get("$unset", {}):
                existing.pop(field, None)
            for field, delta in update.get("$inc", {}).items():
                existing[field] = existing.get(field, 0) + delta
            return SimpleNamespace(modified_count=1, upserted_id=None)
        if existing is not None:
            return SimpleNamespace(modified_count=0, upserted_id=None)
        self.proposals[pid] = dict(update["$setOnInsert"])
        return SimpleNamespace(modified_count=0, upserted_id=pid)


if __name__ == "__main__":
    unittest.main()
