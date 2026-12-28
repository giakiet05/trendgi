"""The language model calls: what is sent, how answers are cleaned, and what the cache keeps."""

from __future__ import annotations

import math
import unittest
from datetime import datetime, timedelta, timezone
from types import SimpleNamespace

from pydantic import ValidationError
from trend_processor.config import LLMSettings
from trend_processor.processing.cluster_judge import (
    ClusterInput,
    ExistingTopic,
    LLMClusterJudge,
    render_cluster,
)
from trend_processor.processing.event_filter import (
    EventVerdicts,
    LLMEventFilter,
    render_events,
    worth_recording,
)
from trend_processor.processing.llm_cache import (
    CLUSTER_KIND,
    AnalysisCache,
    cache_key,
    decode_events,
    decode_facet_sorting,
    decode_facet_summaries,
    decode_picks,
    decode_review,
    decode_writing,
    encode_events,
    encode_facet_sorting,
    encode_facet_summaries,
    encode_judge,
    encode_picks,
    encode_review,
    encode_writing,
    judge_decoder,
)
from trend_processor.processing.llm_clients import (
    ChoiceProbability,
    DecisionAnswer,
    DecisionResponse,
    LLMUsage,
    LogprobDecisionsClient,
    TokenInputDetails,
)
from trend_processor.processing.llm_common import (
    INCOMPLETE,
    OK,
    REFUSED,
    scoring_identity,
    writing_identity,
)
from trend_processor.processing.post_picker import (
    CANDIDATES_PER_PLATFORM,
    PICKS_PER_PLATFORM,
    Candidate,
    LLMPostPicker,
    PickedPost,
    PlatformPicks,
    arrange_picks,
    choose_candidates,
    rank_members,
    render_candidates,
)
from trend_processor.processing.topic_facets import (
    FacetName,
    FacetPlan,
    FacetProposal,
    FacetSummaries,
    LLMFacetAnalyst,
    PlanInput,
    ProposedFacet,
    SortInput,
    SummaryInput,
    WrittenSummaries,
    WrittenSummary,
    choose_facets,
    choose_more_facets,
    count_places,
    facet_id,
    render_summaries,
    settle_kind,
)
from trend_processor.processing.topic_review import (
    LLMTopicReviewer,
    PastKeyword,
    ReviewInput,
    questions_for,
    render_review,
)
from trend_processor.processing.topic_writer import (
    MAX_COMMENTS,
    Comment,
    EvidencePost,
    Identity,
    LLMTopicWriter,
    MarketingAdvice,
    NewEvent,
    SocialAdvice,
    TopicBirth,
    TopicEvidence,
    TopicUpdate,
    drop_english,
    render_evidence,
)

ENV = {"LLM_PROVIDER": "openai", "LLM_MODEL": "gpt-6-luna", "LLM_REASONING_EFFORT": "low", "LLM_MAX_OUTPUT_TOKENS": "4000",
       "LLM_TIMEOUT_SECONDS": "120", "LLM_REANALYZE_JACCARD": "0.7"}
SETTINGS = LLMSettings.from_env(ENV)
IDENTITY = Identity("Đội tuyển Việt Nam", "Hành trình tại ASEAN Cup 2026", "ASEAN Cup 2026", "SPORTS")


class FakeDecisions:
    """Answer every question from a mapping of question name to probability of its first choice; None refuses.

    The remainder goes to the second choice. A mapping instead of a number sets every choice by value.
    """

    def __init__(self, first: dict[str, float | dict[str, float] | None], default: float = 0.9) -> None:
        """Set the answers."""

        self.first, self.default, self.calls = first, default, []

    def create(self, *, model: str, input: str, questions: list[dict]) -> DecisionResponse:
        """Return one answer per question."""

        self.calls.append({"model": model, "input": input, "questions": questions})
        answers = []
        for question in questions:
            top = self.first.get(question["name"], self.default)
            if top is None:
                answers.append(DecisionAnswer(name=question["name"], type="refusal"))
                continue
            values = [choice["value"] for choice in question["choices"]]
            given = top if isinstance(top, dict) else {values[0]: top, values[1]: 1 - top}
            pairs = [(value, given.get(value, 0.0)) for value in values]
            best = max(pairs, key=lambda pair: pair[1])
            answers.append(DecisionAnswer(question["name"], "choice", best[0], best[1], tuple(ChoiceProbability(*pair) for pair in pairs)))
        return DecisionResponse(tuple(answers), LLMUsage(100, len(questions), TokenInputDetails(0)))


class FakeResponses:
    """Return one prepared parsed answer."""

    def __init__(self, parsed: object, status: str = "completed", refusal: bool = False) -> None:
        """Set the answer."""

        self.parsed, self.status, self.refusal, self.calls = parsed, status, refusal, []

    def parse(self, **arguments: object) -> SimpleNamespace:
        """Record the request and return the answer."""

        self.calls.append(arguments)
        output = [SimpleNamespace(type="message", content=[SimpleNamespace(type="refusal")])] if self.refusal else []
        details = SimpleNamespace(reason="max_output_tokens") if self.status == "incomplete" else None
        return SimpleNamespace(output=output, output_parsed=self.parsed, status=self.status, incomplete_details=details,
                               usage=SimpleNamespace(input_tokens=500, output_tokens=200, input_tokens_details=SimpleNamespace(cached_tokens=10),
                                                     output_tokens_details=SimpleNamespace(reasoning_tokens=5)))


def client(decisions: FakeDecisions | None = None, responses: FakeResponses | None = None) -> SimpleNamespace:
    """Bundle fakes the way the real client does."""

    return SimpleNamespace(decisions=decisions, responses=responses)


ACTIONS = {f"action_{n}": f"Làm việc {n}" for n in range(1, 6)}


def content(**changes: object) -> dict:
    """Return valid fields of one written answer."""

    return {"summary": "Việt Nam vào chung kết.", "search_queries": ["asean cup 2026"], "new_events": [],
            "entities": ["Việt Nam"], "marketing": MarketingAdvice(stance="RIDE", rationale="r", actions=ACTIONS),
            "social_management": SocialAdvice(stance="MONITOR", rationale="r", actions=ACTIONS), "risk_reason": "Không có tranh cãi.", **changes}


def evidence(**changes: object) -> TopicEvidence:
    """Return evidence with two posts."""

    posts = [EvidencePost("d1", "Bài một", "news", "10/12", "representative"), EvidencePost("d2", "Bài hai", "tiktok", None, "recent")]
    return TopicEvidence(**{"size": 4, "sources": {"tiktok": 1, "news": 3}, "posts": posts, **changes})


class ClusterJudgeTests(unittest.TestCase):
    """One call per cluster with one question per existing topic."""

    CLUSTER = ClusterInput(120, ["bài  một\nxuống dòng", "x" * 500], [ExistingTopic("t-a", "Hậu Hoàng", "Ly hôn", ["neo 1", "neo 2", "neo 3"]),
                                                                  ExistingTopic("t-b", "Tên tạm")])

    def test_rendering(self) -> None:
        """Posts are flattened and clipped; two anchors are shown; IDs are never sent."""

        text = render_cluster(self.CLUSTER)
        self.assertIn("1. bài một xuống dòng", text)
        self.assertIn('"neo 1" | "neo 2"', text)
        self.assertNotIn("neo 3", text)
        self.assertIn("  Matter: (not described yet)\n  Anchor posts: (none)", text)
        self.assertNotIn("t-a", text)
        self.assertLessEqual(max(len(line) for line in text.splitlines()), 404)

    def test_names_of_merged_topics(self) -> None:
        """A topic others were merged into lists their names, and only its own question says that they belong to it."""

        merged = ClusterInput(9, ["bài"], [ExistingTopic("a", "Ngoại hạng Anh", "Mùa giải", (), ["Manchester United", "Arsenal"]), ExistingTopic("b", "s", "m")])
        self.assertIn("  Matter: Mùa giải\n  Also covers: Manchester United; Arsenal\n  Anchor posts: (none)", render_cluster(merged))
        fake = FakeDecisions({"kind": {"ONE_STORY": 0.8}, "advertising": 0.1, "same_1": 0.9, "same_2": 0.1})
        LLMClusterJudge(SETTINGS, client(fake)).judge(merged)
        self.assertEqual(["Also covers" in question["instructions"] for question in fake.calls[0]["questions"][2:]], [True, False])

    def test_answers_map_to_topics(self) -> None:
        """Each `same_n` answer belongs to the n-th topic."""

        fake = FakeDecisions({"kind": {"ONE_STORY": 0.8, "ONE_FIELD": 0.2}, "advertising": 0.1, "same_1": 0.95, "same_2": 0.05})
        result = LLMClusterJudge(SETTINGS, client(fake)).judge(self.CLUSTER)
        self.assertEqual((result.verdict.one_story, result.verdict.advertising), (0.8, 0.1))
        self.assertEqual(result.verdict.same, {"t-a": 0.95, "t-b": 0.05})
        self.assertEqual([question["name"] for question in fake.calls[0]["questions"]], ["kind", "advertising", "same_1", "same_2"])
        self.assertEqual(result.usage["input_tokens"], 100)

    def test_named_occasion_counts_as_one_story(self) -> None:
        """One story and one named occasion add up; a general field does not count."""

        def one_story(**kind: float) -> float:
            """Return the probability kept for one answer to the kind question."""

            return LLMClusterJudge(SETTINGS, client(FakeDecisions({"kind": kind}))).judge(self.CLUSTER).verdict.one_story

        self.assertAlmostEqual(one_story(ONE_STORY=0.4, NAMED_OCCASION=0.35, ONE_FIELD=0.25), 0.75)
        self.assertAlmostEqual(one_story(ONE_STORY=0.1, NAMED_OCCASION=0.1, ONE_FIELD=0.8), 0.2)
        self.assertEqual(one_story(ONE_STORY=0.6, NAMED_OCCASION=0.4000001), 1.0)

    def test_any_refusal_is_a_failed_call(self) -> None:
        """A half-answered cluster gives no verdict and is not cached."""

        result = LLMClusterJudge(SETTINGS, client(FakeDecisions({"same_2": None}))).judge(self.CLUSTER)
        self.assertIsNone(result.verdict)
        self.assertIsNone(encode_judge(result))


class TopicWriterTests(unittest.TestCase):
    """The first call writes the identity; later calls cannot."""

    def test_schemas(self) -> None:
        """Only the first schema has identity fields, and they come first; unknown stances are rejected."""

        self.assertEqual(list(TopicBirth.model_fields)[:4], ["subject", "matter", "name", "domain"])
        self.assertFalse({"subject", "matter", "name", "domain"} & set(TopicUpdate.model_fields))
        with self.assertRaises(ValidationError):
            MarketingAdvice(stance="MONITOR", rationale="", actions=ACTIONS)

    def test_first_call_returns_identity(self) -> None:
        """Without an identity the birth schema is used and the four fields come back."""

        fake = FakeResponses(TopicBirth(subject="Đội tuyển Việt Nam", matter="ASEAN Cup", name="ASEAN Cup 2026", domain="SPORTS", **content()))
        result = LLMTopicWriter(SETTINGS, client(responses=fake)).write(evidence())
        self.assertEqual((result.status, result.identity.name, result.identity.domain), (OK, "ASEAN Cup 2026", "SPORTS"))
        self.assertIs(fake.calls[0]["text_format"], TopicBirth)
        self.assertNotIn("temperature", fake.calls[0])

    def test_update_never_returns_identity(self) -> None:
        """With an identity the update schema is used; the evidence shows the permanent name and matter."""

        fake = FakeResponses(TopicUpdate(**content()))
        result = LLMTopicWriter(SETTINGS, client(responses=fake)).write(evidence(identity=IDENTITY))
        self.assertIsNone(result.identity)
        self.assertIs(fake.calls[0]["text_format"], TopicUpdate)
        self.assertIn("Topic matter: Hành trình tại ASEAN Cup 2026", fake.calls[0]["input"])

    def test_hole_in_the_identity_is_incomplete(self) -> None:
        """A blank permanent field can never be repaired, so nothing is saved."""

        for changes in ({"matter": " "}, {"name": ""}, {"summary": ""}):
            with self.subTest(changes=changes):
                parsed = TopicBirth(**{"subject": "s", "matter": "m", "name": "n", "domain": "OTHER", **content(), **changes})
                result = LLMTopicWriter(SETTINGS, client(responses=FakeResponses(parsed))).write(evidence())
                self.assertEqual((result.status, result.incomplete_reason, encode_writing(result)), (INCOMPLETE, "empty_field", None))

    def test_five_actions(self) -> None:
        """The schema asks for five; an answer with fewer or with a stray word keeps the real ones instead of failing."""

        schema = TopicUpdate.model_json_schema()["$defs"]["Actions"]
        self.assertEqual(schema["required"], list(ACTIONS))
        for actions, expected in ((ACTIONS, list(ACTIONS.values())), ({"action_1": "- Đăng bài mới", "action_2": " ", "action_3": "đăng bài mới", "action_4": "GHI"}, ["Đăng bài mới"])):
            with self.subTest(actions=actions):
                parsed = TopicUpdate(**content(marketing=MarketingAdvice(stance="RIDE", rationale="r", actions=actions)))
                written = LLMTopicWriter(SETTINGS, client(responses=FakeResponses(parsed))).write(evidence(identity=IDENTITY)).content
                self.assertEqual(written["marketing"]["actions"], expected)
        self.assertEqual(written["risk_reason"], "Không có tranh cãi.")

    def test_refused_and_cut_answers(self) -> None:
        """Both keep their usage, because the tokens were paid for."""

        refused = LLMTopicWriter(SETTINGS, client(responses=FakeResponses(None, refusal=True))).write(evidence())
        cut = LLMTopicWriter(SETTINGS, client(responses=FakeResponses(None, status="incomplete"))).write(evidence())
        self.assertEqual((refused.status, cut.status, cut.incomplete_reason), (REFUSED, INCOMPLETE, "max_output_tokens"))
        self.assertEqual((refused.usage["input_tokens"], cut.usage["output_tokens"]), (500, 200))

    def test_content_is_bounded(self) -> None:
        """Lists are cut, repeats and invalid entries go, dates must be ISO."""

        parsed = TopicUpdate(**content(
            entities=["- Một", "một", "", *(f"ý {n}" for n in range(9))], search_queries=["  ASEAN  Cup ", "asean cup", "a", "b", "c"],
            new_events=[NewEvent(date="2026-12-10", text="A", major=True), NewEvent(date="hôm qua", text="B", major=False),
                        NewEvent(date="", text="a", major=False)]))
        written = LLMTopicWriter(SETTINGS, client(responses=FakeResponses(parsed))).write(evidence(identity=IDENTITY)).content
        self.assertEqual(written["entities"], ["Một", *(f"ý {n}" for n in range(7))])
        self.assertNotIn("key_points", written)
        self.assertEqual(written["search_queries"], ["asean cup", "a", "b"])
        self.assertEqual(written["new_events"], [{"date": "2026-12-10", "text": "A", "major": True}, {"date": None, "text": "B", "major": False}])

    def test_only_the_first_prompt_has_identity_rules(self) -> None:
        """The first call reads the rules and examples of a lasting name once; an update cannot change the name, so it does not."""

        prompts = []
        for identity, parsed in ((None, TopicBirth(subject="s", matter="m", name="n", domain="OTHER", **content())), (IDENTITY, TopicUpdate(**content()))):
            fake = FakeResponses(parsed)
            LLMTopicWriter(SETTINGS, client(responses=fake)).write(evidence(identity=identity))
            prompts.append(fake.calls[0]["instructions"])
        for field in ("- `subject`: ", "- `matter`: ", "- `name`: ", "- `domain`: ", "- `summary`: ", "| SEA Games 33 |"):
            self.assertEqual(prompts[0].count(field), 1, field)
        self.assertNotIn("SEA Games 33", prompts[1])

    def test_english_sentences_are_dropped(self) -> None:
        """Only whole English sentences go; names, quotes, fixtures and Vietnamese without accents stay."""

        leak = 'U17 Ý gặp "lời nguyền World Cup". The article only mentions the phrase "lời nguyền World Cup" and does not explain it. I will not add details.'
        self.assertEqual(drop_english(leak), 'U17 Ý gặp "lời nguyền World Cup".')
        self.assertEqual(drop_english("The post is about a football match."), "")
        for text in ("FW vs FPL, EA vs ANK, BRU vs FS.", "Anh cùng DJ Lost Frequencies trình diễn bản remix ca khúc Come My Way.",
                     "The Voice of Vietnam trở lại.  Khán giả chờ đợi.", "Touliver và SlimV mở màn KOSMIK Live Concert in Hanoi.", ""):
            with self.subTest(text=text):
                self.assertEqual(drop_english(text), text)

    def test_english_never_reaches_readers(self) -> None:
        """Every written field is filtered; an English development disappears and an English summary is an incomplete answer."""

        remark = "I will not add details to this."
        parsed = TopicUpdate(**content(
            summary=f"Việt Nam vào chung kết. {remark}", risk_reason=f"Không có tranh cãi. {remark}",
            new_events=[NewEvent(date="", text=remark, major=False), NewEvent(date="", text=f"Việt Nam thắng. {remark}", major=False)],
            marketing=MarketingAdvice(stance="RIDE", rationale=f"An toàn. {remark}", actions={**ACTIONS, "action_5": remark})))
        written = LLMTopicWriter(SETTINGS, client(responses=FakeResponses(parsed))).write(evidence(identity=IDENTITY)).content
        self.assertNotIn("details", str(written))
        self.assertEqual([event["text"] for event in written["new_events"]], ["Việt Nam thắng."])
        self.assertEqual(len(written["marketing"]["actions"]), 4)
        only = LLMTopicWriter(SETTINGS, client(responses=FakeResponses(TopicUpdate(**content(summary=remark))))).write(evidence(identity=IDENTITY))
        self.assertEqual((only.status, only.incomplete_reason), (INCOMPLETE, "empty_field"))

    def test_rendering(self) -> None:
        """Counts, shares, numbered posts, at most 30 comments and recorded events appear; document IDs do not."""

        text = render_evidence(evidence(channels=2, top_channels=[3, 1], posts_per_day=[("09/12", 1), ("10/12", 3)],
                                        comments=[Comment("youtube", "hay " * 100, 5)] * 40, events=[{"date": None, "text": "Khởi đầu"}]))
        self.assertIn("Cluster size: 4 posts (news: 3, tiktok: 1)", text)
        self.assertIn("Channels: 2 distinct; largest channels: 3 (75%), 1 (25%)", text)
        self.assertIn("[2] (recent | tiktok) Bài hai", text)
        self.assertIn(f"[C{MAX_COMMENTS}] (youtube, 5 likes)", text)
        self.assertNotIn(f"[C{MAX_COMMENTS + 1}]", text)
        self.assertTrue(text.endswith("Recorded events:\n- [undated] Khởi đầu"))
        self.assertNotIn("d1", text)
        self.assertTrue(render_evidence(evidence()).endswith("(none yet)"))
        self.assertIn("Latest post: 2026-12-10\nCluster size", render_evidence(evidence(latest_day="2026-12-10")))


class TopicReviewTests(unittest.TestCase):
    """Sentiment, risk and one question per keyword in one call."""

    def test_question_count(self) -> None:
        """Three keywords ask five questions, none asks two."""

        self.assertEqual((len(questions_for(3)), len(questions_for(0))), (5, 2))

    def test_verdicts(self) -> None:
        """The score is P(APPROVE) in percent; sentiment and risk are labels only."""

        fake = FakeDecisions({"decision_1": 0.85, "decision_2": 0.3, "sentiment": 0.9, "risk": 0.4})
        result = LLMTopicReviewer(SETTINGS, client(fake)).review(ReviewInput(["a b", "c d"], "Tên", "Tóm tắt", "bài"))
        first, second = result.keywords
        self.assertEqual((first.query, first.decision, first.score), ("a b", "APPROVE", 85))
        self.assertEqual((second.decision, second.score), ("REJECT", 30))
        self.assertEqual((result.sentiment, result.risk, result.complete), ("POSITIVE", "MEDIUM", True))

    def test_partial_refusal(self) -> None:
        """A refused question leaves its own answer empty and keeps the result out of the cache."""

        for name in ("risk", "decision_1"):
            with self.subTest(name=name):
                result = LLMTopicReviewer(SETTINGS, client(FakeDecisions({name: None}))).review(ReviewInput(["a"], "Tên", None, "bài"))
                self.assertFalse(result.complete)
                self.assertIsNone(encode_review(result))

    def test_rendering(self) -> None:
        """Order of keywords does not matter except for the proposed ones; empty parts say so."""

        item = ReviewInput(["mới"], "Tên", None, "BÀI", topic_keywords=["b", "a"], past_keywords=[PastKeyword("cũ", False, 3, 2, "EMPTY")])
        text = render_review(item)
        self.assertTrue(text.startswith("Từ khoá đề xuất 1: mới\nTopic: Tên\nTrạng thái trend: chưa thành trend\nTừ khoá đang chạy của topic: a, b"))
        self.assertIn("- cũ: 3 bài vào topic, 2 lượt cào rỗng liên tiếp, đã dừng (EMPTY)", text)
        self.assertTrue(text.endswith("Bài mẫu của topic:\nBÀI"))


class MemoryStore:
    """Dict-backed cache store."""

    def __init__(self) -> None:
        """Start empty."""

        self.rows: dict[str, dict] = {}

    def find_one(self, filter: dict) -> dict | None:
        """Return the row with the ID."""

        return self.rows.get(filter["_id"])

    def replace_one(self, filter: dict, replacement: dict, upsert: bool = False) -> None:
        """Store the row."""

        self.rows[filter["_id"]] = dict(replacement)


class EventFilterTests(unittest.TestCase):
    """One call per writing with two questions per new event and one about the summary."""

    RECORDED = [{"date": "2026-12-10", "text": "Fed tăng lãi suất\n0,25 điểm"}]
    NEW = [{"date": "2026-12-10", "text": "Fed nâng lãi suất"}, {"date": None, "text": "Dư luận chờ đợi"}, {"date": "2026-12-11", "text": "Vàng giảm"}]

    def check(self, answers: dict[str, float | None]) -> tuple[EventVerdicts, FakeDecisions]:
        """Check the new events with prepared answers, 0.1 for the rest."""

        fake = FakeDecisions(answers, default=0.1)
        return LLMEventFilter(SETTINGS, client(fake)).check("Fed", "Lãi suất tháng 12", self.RECORDED, self.NEW, "Fed tăng lãi suất."), fake

    def test_repeats_and_views_are_dropped(self) -> None:
        """Either answer at the threshold drops an event; an unsure one keeps it."""

        result, fake = self.check({"repeat_1": 0.9, "view_2": 0.7, "repeat_3": 0.69})
        self.assertEqual([event["text"] for event in worth_recording(self.NEW, result.verdicts, 0.7)], ["Vàng giảm"])
        self.assertEqual([question["name"] for question in fake.calls[0]["questions"]], [f"{kind}_{n}" for n in (1, 2, 3) for kind in ("repeat", "view")] + ["missing"])
        self.assertEqual(len(fake.calls), 1)

    def test_rendering(self) -> None:
        """Recorded and new events are flattened, dated and listed apart."""

        text = render_events("Fed", "m", self.RECORDED, self.NEW, "Fed tăng lãi suất.")
        self.assertIn("Recorded events:\n- [2026-12-10] Fed tăng lãi suất 0,25 điểm\nNew events:\n1. [2026-12-10] Fed nâng lãi suất\n2. [undated]", text)
        self.assertIn("Recorded events:\n(none yet)", render_events("Fed", "m", [], self.NEW, "s"))
        self.assertTrue(text.endswith("\nWritten summary: Fed tăng lãi suất."))

    def test_any_refusal_keeps_everything(self) -> None:
        """A half-answered call is a failed one: nothing is dropped and nothing is cached."""

        for refused in ("view_3", "missing"):
            with self.subTest(refused=refused):
                result, _fake = self.check({"repeat_1": 0.9, refused: None})
                self.assertEqual((result.verdicts, result.missing, encode_events(result)), ((), 0.0, None))
                self.assertEqual(worth_recording(self.NEW, result.verdicts, 0.7), self.NEW)

    def test_cached_answer(self) -> None:
        """A stored answer gives the same verdicts and costs nothing."""

        result, _fake = self.check({"repeat_1": 0.9, "missing": 0.8})
        again = decode_events(encode_events(result))
        self.assertEqual((again.verdicts, again.missing, again.usage["input_tokens"]), (result.verdicts, 0.8, 0))


class FacetTests(unittest.TestCase):
    """The model proposes the parts of a topic and sorts posts; the code picks the list and counts."""

    TEAMS = (FacetName("Arsenal", "Bài về Arsenal"), FacetName("Chelsea", "Bài về Chelsea"))

    def plan(self, *names: str, kind: str = "EVENT") -> FacetPlan:
        """Return a complete proposal."""

        return FacetPlan("OK", kind, tuple(FacetName(name, f"Bài về {name}") for name in names))

    def names(self, facets: list[FacetName]) -> list[str]:
        """Return the names of facets."""

        return [facet.name for facet in facets]

    def test_most_answers_must_call_it_an_event(self) -> None:
        """Two of three do; one of two does not, and an event with a single part has none."""

        event, incident = self.plan("Arsenal", "Chelsea"), self.plan(kind="INCIDENT")
        self.assertEqual(self.names(choose_facets([incident, event, event], 8)), ["Arsenal", "Chelsea"])
        self.assertEqual((choose_facets([incident, event], 8), choose_facets([self.plan("Arsenal")] * 3, 8), choose_facets([], 8)), ([], [], []))

    def test_the_outcome_is_explained(self) -> None:
        """A divided topic is an event, a majority for a single story an incident, and anything else is not settled."""

        event, incident = self.plan("Arsenal", "Chelsea"), self.plan(kind="INCIDENT")
        for plans, kind in (([incident, event, event], "EVENT"), ([incident, incident, event], "INCIDENT"), ([incident, event], "UNSETTLED"),
                            ([self.plan("Arsenal")] * 3, "UNSETTLED")):
            with self.subTest(kind=kind):
                self.assertEqual(settle_kind(plans, choose_facets(plans, 8)), kind)

    def test_broken_names_are_never_kept(self) -> None:
        """The list with the fewest wins; a phase, a result or an empty heading never becomes a permanent name."""

        plans = [self.plan("Vòng 12", "Arsenal", "Chelsea"), self.plan("Manchester United", "Các đội khác"), self.plan("Chung kết", "Khai mạc", "Arsenal")]
        self.assertEqual(self.names(choose_facets(plans, 8)), ["Manchester United", "Các đội khác"])
        self.assertEqual(self.names(choose_facets(plans[:1], 8)), ["Arsenal", "Chelsea"])
        self.assertEqual(choose_facets(plans[2:], 8), [])
        self.assertEqual(len(choose_facets([self.plan(*(f"Đội {n}" for n in range(12)))], 8)), 8)

    def test_more_facets(self) -> None:
        """Added ones go through the same filter and never repeat a facet the topic has."""

        plans = [self.plan("Bình luận về chương trình", "arsenal", "Everton"), self.plan()]
        self.assertEqual(self.names(choose_more_facets(plans, self.TEAMS, 6)), ["Everton"])
        self.assertEqual(choose_more_facets([self.plan()], self.TEAMS, 6), [])

    def test_planning_call(self) -> None:
        """A topic with facets is only asked for new ones, and the names of merged topics are hints."""

        parsed = FacetProposal(kind="EVENT", basis="theo đội", facets=[ProposedFacet(name=" Everton ", description="Bài về  Everton")])
        fake = FakeResponses(parsed)
        analyst = LLMFacetAnalyst(SETTINGS, client(responses=fake))
        plan = analyst.plan(PlanInput("Ngoại hạng Anh", "Mùa giải", ["x" * 900], 8, merged=("Manchester United",)))
        self.assertEqual((plan.status, plan.kind, plan.facets), ("OK", "EVENT", (FacetName("Everton", "Bài về Everton"),)))
        analyst.plan(PlanInput("Ngoại hạng Anh", "Mùa giải", ["bài"], 6, existing=self.TEAMS))
        first, more = fake.calls
        self.assertIn("tối đa 8", first["instructions"])
        self.assertNotIn("CHƯA hợp mảng nào", first["instructions"])
        self.assertIn("Manchester United", first["input"])
        self.assertLess(len(first["input"]), 500)
        self.assertIn("CHƯA hợp mảng nào", more["instructions"])
        self.assertIn("- Arsenal: Bài về Arsenal", more["input"])
        self.assertEqual(LLMFacetAnalyst(SETTINGS, client(responses=FakeResponses(None, refusal=True))).plan(PlanInput("s", "m", ["b"], 8)).status, REFUSED)

    def test_sorting_call(self) -> None:
        """One question per post with every facet, none of them, and off the topic as choices; a refused post is in none."""

        fake = FakeDecisions({"post_1": {"PART_2": 0.7, "PART_1": 0.2}, "post_2": {"OFF_TOPIC": 0.9}, "post_3": None, "post_4": {"OTHER": 0.6}})
        result = LLMFacetAnalyst(SETTINGS, client(fake)).sort(SortInput("s", "m", self.TEAMS, ["a", "b", "c", "d"]))
        self.assertEqual(result.places, (1, "OFF_TOPIC", "OTHER", "OTHER"))
        self.assertEqual([choice["value"] for choice in fake.calls[0]["questions"][0]["choices"]], ["PART_1", "PART_2", "OTHER", "OFF_TOPIC"])
        self.assertEqual(decode_facet_sorting(encode_facet_sorting(result)).places, result.places)

    def test_summaries(self) -> None:
        """Numbers out of range and repeats are dropped; positions survive the cache, whose keys would become text."""

        parsed = WrittenSummaries(facets=[WrittenSummary(facet_index=2, summary="Chelsea thắng."), WrittenSummary(facet_index=2, summary="Lặp."),
                                          WrittenSummary(facet_index=3, summary="Thừa."), WrittenSummary(facet_index=1, summary=" ")])
        item = SummaryInput("s", "m", "2026-12-24", [(facet, [("2026-12-23", "bài")]) for facet in self.TEAMS])
        self.assertIn("- [2026-12-23] bài", render_summaries(item))
        result = LLMFacetAnalyst(SETTINGS, client(responses=FakeResponses(parsed))).summarize(item)
        self.assertEqual(result.summaries, {1: "Chelsea thắng."})
        self.assertEqual(decode_facet_summaries(encode_facet_summaries(result)).summaries, result.summaries)
        self.assertIsNone(encode_facet_summaries(FacetSummaries(REFUSED)))

    def test_posts_of_another_topic_are_sorted_again(self) -> None:
        """Only a facet of the topic, or its own marks for posts in none, count as sorted."""

        places = {"a": "f1", "b": "t:OTHER", "c": "t:OFF_TOPIC", "d": "", "e": "f9", "f": "other-topic:OTHER"}
        self.assertEqual(count_places(places, "t", ["f1", "f2"]), ({"f1": ["a"], "f2": []}, ["b"], ["c"], ["d", "e", "f"]))
        self.assertEqual((facet_id("r", "t", 0), len({facet_id("r", "t", 0), facet_id("r", "t", 1), facet_id("r", "u", 0)})), (facet_id("r", "t", 0), 3))


class PostPickerTests(unittest.TestCase):
    """The code ranks the posts of every platform; the model picks up to three that are about the story."""

    CANDIDATES = [Candidate("n1", "news", "Báo một"), Candidate("t1", "tiktok", "Clip lạc đề"), Candidate("t2", "tiktok", "Clip đúng chuyện")]

    def choose(self, candidates: list[Candidate] = CANDIDATES, **picks: list[tuple[int, str]]):
        """Return the picks of one prepared answer; platforms left out have no post."""

        parsed = PlatformPicks(**{source: [PickedPost(post_index=index, display_title=title) for index, title in picks.get(source, [])]
                                  for source in PlatformPicks.model_fields})
        fake = FakeResponses(parsed)
        return LLMPostPicker(SETTINGS, client(responses=fake)).choose(IDENTITY, candidates), fake

    def test_ranking(self) -> None:
        """Most interactions first; the press reports none, so its newest post leads."""

        day = datetime(2026, 12, 10, tzinfo=timezone.utc)
        rows = [{"document_id": f"d{n}", "content_item_id": f"i{n}", "source": source, "published_at": day + timedelta(hours=hour)}
                for n, (source, hour) in enumerate([("tiktok", 1), ("tiktok", 2), ("tiktok", 3), ("news", 1), ("news", 2)])]
        self.assertEqual(rank_members(rows, {"i0": 5.0, "i1": 90.0}), {"news": ["d4", "d3"], "tiktok": ["d1", "d0", "d2"]})

    def test_candidates(self) -> None:
        """Every platform gives its first posts; blank ones and copies do not use up a place."""

        ids = [f"d{n}" for n in range(14)]
        texts = {**{document_id: f"Bài {document_id}" for document_id in ids}, "d0": " ", "d2": "bài  D1"}
        chosen = choose_candidates({"news": ["x"], "tiktok": ids}, texts)
        self.assertEqual([candidate.document_id for candidate in chosen], ["d1", *ids[3:12]])
        self.assertEqual(len(chosen), CANDIDATES_PER_PLATFORM)

    def test_rendering(self) -> None:
        """Posts are numbered through all platforms and grouped by platform; IDs are never sent."""

        text = render_candidates(IDENTITY, self.CANDIDATES)
        self.assertTrue(text.endswith("Posts on news:\n[1] Báo một\nPosts on tiktok:\n[2] Clip lạc đề\n[3] Clip đúng chuyện"))
        self.assertIn(f"Topic matter: {IDENTITY.matter}", text)
        self.assertNotIn("t1", text)

    def test_only_posts_of_their_own_platform_count(self) -> None:
        """A number of another platform or out of range is dropped; a missing title falls back to the post."""

        result, fake = self.choose(tiktok=[(3, "Tiêu đề"), (1, "Sai nền tảng"), (3, "Lặp")], news=[(1, " "), (0, "Không có")], youtube=[(2, "Sai nền tảng")],
                                   facebook=[(9, "Không có")])
        self.assertEqual((result.status, result.picks), (OK, ((0, "Báo một"), (2, "Tiêu đề"))))
        self.assertIs(fake.calls[0]["text_format"], PlatformPicks)
        again = decode_picks(encode_picks(result))
        self.assertEqual((again.picks, again.usage["input_tokens"]), (result.picks, 0))

    def test_a_platform_never_gives_more_than_its_share(self) -> None:
        """An answer with too many posts keeps the first ones."""

        candidates = [Candidate(f"t{n}", "tiktok", f"Clip {n}") for n in range(6)]
        result, _fake = self.choose(candidates, tiktok=[(n, f"Tiêu đề {n}") for n in (2, 1, 4, 5, 6)])
        self.assertEqual([position for position, _title in result.picks], [1, 0, 3])
        self.assertEqual(len(result.picks), PICKS_PER_PLATFORM)

    def test_posts_of_one_platform_stay_together(self) -> None:
        """The platform with the most popular post leads; the press, without counts, comes last."""

        candidates = [Candidate("n1", "news", "a"), Candidate("t1", "tiktok", "b"), Candidate("t2", "tiktok", "c"), Candidate("y1", "youtube", "d")]
        posts = arrange_picks([(0, "A"), (1, "B"), (2, "C"), (3, "D")], candidates, {"n1": -1.0, "t1": 5.0, "t2": 90.0, "y1": 40.0})
        self.assertEqual([post["document_id"] for post in posts], ["t2", "t1", "y1", "n1"])
        self.assertEqual(posts[0], {"document_id": "t2", "source": "tiktok", "display_title": "C"})

    def test_no_fitting_post_is_an_answer(self) -> None:
        """An empty answer is complete and kept; a refused or cut one is not."""

        self.assertEqual(encode_picks(self.choose()[0]), {"picks": []})
        for fake, status in ((FakeResponses(None, refusal=True), REFUSED), (FakeResponses(None, status="incomplete"), INCOMPLETE)):
            result = LLMPostPicker(SETTINGS, client(responses=fake)).choose(IDENTITY, self.CANDIDATES)
            self.assertEqual((result.status, encode_picks(result), result.usage["input_tokens"]), (status, None, 500))


class CacheTests(unittest.TestCase):
    """Equal evidence is paid for once."""

    def judge(self, cache: AnalysisCache, topic_ids: list[str], calls: list[int], *, fresh: bool = False):
        """Judge one cluster through the cache, counting real calls."""

        judge = LLMClusterJudge(SETTINGS, client(FakeDecisions({"same_1": 0.9, "same_2": 0.2})))
        cluster = ClusterInput(9, ["bài"], [ExistingTopic(topic_id, "s", "m") for topic_id in topic_ids])

        def call():
            calls.append(1)
            return judge.judge(cluster)

        return cache.analyze(CLUSTER_KIND, judge.identity.key, render_cluster(cluster), call, encode_judge, judge_decoder(topic_ids), fresh=fresh)

    def test_a_second_series_reuses_answers_under_its_own_topic_ids(self) -> None:
        """Topic IDs differ between series; a hit maps the stored answers to the current ones and costs nothing."""

        cache, calls = AnalysisCache(MemoryStore(), enabled=True), []
        self.judge(cache, ["a1", "a2"], calls)
        result, hit = self.judge(cache, ["b1", "b2"], calls)
        self.assertEqual((hit, len(calls), result.verdict.same, result.usage["input_tokens"]), (True, 1, {"b1": 0.9, "b2": 0.2}, 0))
        self.judge(cache, ["b1", "b2"], calls, fresh=True)
        self.assertEqual(len(calls), 2)

    def test_disabled_cache_always_calls(self) -> None:
        """LLM_CACHE=false measures the model itself."""

        store, calls = MemoryStore(), []
        cache = AnalysisCache(store, enabled=False)
        self.judge(cache, ["a", "b"], calls)
        self.judge(cache, ["a", "b"], calls)
        self.assertEqual((len(calls), store.rows), (2, {}))

    def test_round_trips(self) -> None:
        """Written content and reviews survive storage."""

        parsed = TopicBirth(subject="s", matter="m", name="n", domain="TECH", **content())
        written = LLMTopicWriter(SETTINGS, client(responses=FakeResponses(parsed))).write(evidence())
        decoded = decode_writing(encode_writing(written))
        self.assertEqual((decoded.identity, decoded.content), (written.identity, written.content))
        review = LLMTopicReviewer(SETTINGS, client(FakeDecisions({}))).review(ReviewInput(["a"], "n", None, "e"))
        again = decode_review(encode_review(review))
        self.assertEqual((again.sentiment, again.risk, again.keywords), (review.sentiment, review.risk, review.keywords))

    def test_run_chooses_the_effort(self) -> None:
        """A run overrides the environment, reasoning gets a larger budget, and no choice changes nothing."""

        self.assertIs(SETTINGS.with_effort(None), SETTINGS)
        found = [(chosen.reasoning_effort, chosen.max_output_tokens) for chosen in map(SETTINGS.with_effort, ("none", "medium"))]
        self.assertEqual(found, [("none", 4000), ("medium", 12000)])

    def test_models_never_share_answers(self) -> None:
        """Another model, prompt or call kind has another key; reasoning effort only matters for written calls."""

        other = LLMSettings.from_env({**ENV, "LLM_MODEL": "gpt-6-terra"})
        effort = LLMSettings.from_env({**ENV, "LLM_REASONING_EFFORT": "high"})
        self.assertNotEqual(scoring_identity(SETTINGS, "v1").key, scoring_identity(other, "v1").key)
        self.assertNotEqual(scoring_identity(SETTINGS, "v1").key, scoring_identity(SETTINGS, "v2").key)
        self.assertEqual(scoring_identity(SETTINGS, "v1").key, scoring_identity(effort, "v1").key)
        self.assertNotEqual(writing_identity(SETTINGS, "v1").key, writing_identity(effort, "v1").key)
        self.assertNotEqual(cache_key("cluster", "k", "e"), cache_key("topic_review", "k", "e"))


class LogprobDecisionsTests(unittest.TestCase):
    """Decisions on a server that only has chat completions."""

    QUESTION = {"name": "kind", "instructions": "Pick.", "choices": [{"value": "ONE", "description": "d1"}, {"value": "TWO", "description": "d2"}]}

    def ask(self, tokens: dict[str, float]):
        """Answer one question with the given token probabilities."""

        requests: list[dict] = []

        def create(**arguments: object) -> SimpleNamespace:
            requests.append(arguments)
            top = [SimpleNamespace(token=token, logprob=math.log(share)) for token, share in tokens.items()]
            return SimpleNamespace(choices=[SimpleNamespace(logprobs=SimpleNamespace(content=[SimpleNamespace(top_logprobs=top)]))],
                                   usage=SimpleNamespace(prompt_tokens=50, completion_tokens=1))

        sdk = SimpleNamespace(chat=SimpleNamespace(completions=SimpleNamespace(create=create)))
        response = LogprobDecisionsClient(api_key="k", base_url="http://x/v1", sdk_client=sdk).create(model="m", input="TEXT", questions=[self.QUESTION])
        return response, requests

    def test_probabilities_are_normalized_over_the_letters(self) -> None:
        """Variants of a letter add up; other tokens are left out."""

        response, requests = self.ask({"A": 0.5, " A": 0.1, "B": 0.2, "The": 0.2})
        answer = response.answers[0]
        self.assertEqual((answer.choice, [round(entry.probability, 6) for entry in answer.probabilities]), ("ONE", [0.75, 0.25]))
        self.assertTrue(requests[0]["messages"][0]["content"].startswith("TEXT\n\nQuestion: Pick.\nA. ONE: d1\nB. TWO: d2"))
        self.assertEqual((requests[0]["max_tokens"], requests[0]["temperature"], response.usage.input_tokens), (1, 0, 50))

    def test_an_answer_that_is_not_a_letter_is_a_refusal(self) -> None:
        """Too little probability on the letters means the model said something else."""

        self.assertEqual(self.ask({"A": 0.3, "B": 0.1, "Sorry": 0.6})[0].answers[0].type, "refusal")


if __name__ == "__main__":
    unittest.main()
