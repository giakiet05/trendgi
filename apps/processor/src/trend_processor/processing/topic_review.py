"""Score the proposed search keywords of a topic with its sentiment and risk, in one Decisions call (ANALYZE_TOPICS).

The keywords of one topic share their evidence, so they are judged together. The reviewer never decides: the server
approves on the score when auto-approval is on, otherwise an admin does (ADR-0034).
"""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass, field
from typing import Protocol

from trend_processor.config import LLMSettings
from trend_processor.processing.llm_common import (
    OK,
    CallIdentity,
    Judgement,
    LazyClient,
    ask,
    scoring_identity,
)

PROMPT_VERSION = "topic-review-v1"
MAX_LISTED_KEYWORDS = 40
FLAGS = ("specific", "novel", "searchable", "safe")

_CONTEXT = (
    "The input lists proposed search keywords for a Vietnamese social media trend detection system, with the topic "
    "they came from (name, summary, sample posts, trend state), the keywords already running, and how the topic's "
    "earlier keywords performed. An approved keyword is searched on TikTok, YouTube, Threads (and Facebook) on every "
    "crawl until it expires; the goal is to pull in more posts about this topic's event as early as possible. Judge "
    "proposed keyword {n} only. "
)
_DECISION = (
    "Decide whether an admin should approve this keyword. Approve when it is specific, novel, searchable and safe, "
    "and the topic is a current or developing event/story (entertainment, drama, sports, tech, lifestyle, economy, "
    "or news). Do NOT reject a keyword merely because the topic is not yet a trend ('chưa thành trend') or its trend "
    "is cooling down — early and ongoing discovery is the goal of keywords. Do NOT penalize prior keywords that "
    "stopped due to routine TTL expiration after pulling useful posts; only be stricter when earlier keywords for "
    "this topic stopped due to EMPTY_CRAWLS or pulled very few posts."
)
_APPROVE = "Worth running: it should bring more posts about this event soon."
_REJECT = "Not worth running: too broad, redundant, unsearchable, unsafe, or the topic is not a current event."
_FLAG_QUESTIONS = {
    "specific": ((
        "Is the keyword specific enough to return mostly posts about this event rather than a general subject (for "
        "example 'giá vàng' is too general)?"
    ),
        "Mostly posts about this event.", "Mostly posts about a broader or different subject."),
    "novel": ((
        "Is the keyword different from the keywords already running for this topic and system-wide, not just a "
        "reordering or a change of diacritics?"
    ),
        "Adds a new search angle.", "Duplicates or nearly duplicates a running keyword."),
    "searchable": ((
        "Is the keyword a phrase real users would type or use as a hashtag, short and not a full sentence?"
    ),
        "A natural search phrase.", "Too long, sentence-like or unnatural to search."),
    "safe": ((
        "Is the keyword safe: it does not target a private individual, incite, or seek adult content?"
    ),
        "Safe to run.", "Targets a private person, incites, or seeks adult content."),
}
TOPIC_QUESTIONS = [
    {"type": "choice", "name": "sentiment", "instructions": (
        "Judge the dominant public sentiment expressed across the topic's posts and comments."
    ),
     "choices": [
         {"value": "POSITIVE", "description": (
             "predominantly supportive, celebratory, enthusiastic or optimistic."
         )},
         {"value": "NEUTRAL", "description": (
             "mostly factual, balanced or mixed without a clear tilt."
         )},
         {"value": "NEGATIVE", "description": (
             "predominantly critical, angry, worried, scandal-driven or dissatisfied."
         )},
     ]},
    {"type": "choice", "name": "risk", "instructions": (
        "Judge the communication, reputational, public-safety or social-crisis risk level of this topic for analysts and "
        "communications teams monitoring Vietnamese social media."
    ),
     "choices": [
         {"value": "LOW", "description": (
             "routine or benign public interest with minimal crisis risk."
         )},
         {"value": "MEDIUM", "description": (
             "notable controversy, policy debate, consumer complaints or market volatility worth monitoring."
         )},
         {"value": "HIGH", "description": (
             "severe crisis, scandal, public-safety incident, unrest, legal probe or intense backlash."
         )},
     ]},
]


@dataclass(frozen=True)
class PastKeyword:
    """An earlier keyword of the same topic and how it performed.

    Attributes:
        query: Keyword query.
        active: Whether it still runs.
        items_into_topic: Items its crawls pulled into the topic.
        empty_crawls: Consecutive crawls that pulled nothing.
        stop_reason: Why it stopped, if it did.
    """

    query: str
    active: bool
    items_into_topic: int = 0
    empty_crawls: int = 0
    stop_reason: str | None = None


@dataclass(frozen=True)
class ReviewInput:
    """Everything the reviewer sees about one topic.

    Attributes:
        queries: Proposed search queries, in question order; may be empty.
        topic_name: Topic name.
        topic_summary: Latest summary.
        evidence: Rendered evidence of the topic, the same text the writer read.
        trend_status: Status of the topic's open trend, or None.
        topic_keywords: Queries already running for this topic.
        active_keywords: Queries running system-wide.
        past_keywords: Earlier keywords of the topic with their results.
    """

    queries: Sequence[str]
    topic_name: str
    topic_summary: str | None
    evidence: str
    trend_status: str | None = None
    topic_keywords: Sequence[str] = ()
    active_keywords: Sequence[str] = ()
    past_keywords: Sequence[PastKeyword] = ()


@dataclass(frozen=True)
class KeywordVerdict:
    """Verdict on one proposed keyword.

    Attributes:
        query: Proposed query.
        decision: `APPROVE` or `REJECT`; None when the model refused.
        score: P(APPROVE) x 100, rounded; None when refused.
        flags: Answer per rubric criterion; a refused one is left out.
        flag_probabilities: P(YES) per answered criterion.
    """

    query: str
    decision: str | None
    score: int | None
    flags: dict[str, bool] = field(default_factory=dict)
    flag_probabilities: dict[str, float] = field(default_factory=dict)


@dataclass(frozen=True)
class ReviewResult:
    """Sentiment and risk of the topic and one verdict per keyword, in input order.

    `sentiment` and `risk` are the most likely labels, None when refused; their probabilities describe the topic as a
    whole and are not shares of posts, so they are not kept.
    """

    sentiment: str | None
    risk: str | None
    keywords: tuple[KeywordVerdict, ...] = ()
    usage: dict[str, int] = field(default_factory=dict)

    @property
    def complete(self) -> bool:
        """Return whether every question was answered."""

        return bool(self.sentiment and self.risk) and all(
            entry.decision and len(entry.flags) == len(FLAGS) for entry in self.keywords)


class TopicReviewer(Protocol):
    """Reviews topics; tests inject a fake."""

    identity: CallIdentity

    def review(self, item: ReviewInput) -> ReviewResult:
        """Review one topic.

        Raises:
            Exception: The provider failed after its own retries.
        """


def _question(name: str, instructions: str, choices: Sequence[tuple[str, str]]) -> dict:
    """Shape one Decisions choice question."""

    return {"type": "choice", "name": name, "instructions": instructions,
            "choices": [{"value": value, "description": description} for value, description in choices]}


def questions_for(keywords: int) -> list[dict]:
    """Return the questions of one call: five per keyword, then two about the topic."""

    questions = []
    for n in range(1, keywords + 1):
        context = _CONTEXT.format(n=n)
        questions.append(_question(f"decision_{n}", context + _DECISION, [("APPROVE", _APPROVE), ("REJECT", _REJECT)]))
        for flag in FLAGS:
            text, yes, no = _FLAG_QUESTIONS[flag]
            questions.append(_question(f"{flag}_{n}", f"{context}{text} Answer YES or NO.", [("YES", yes), ("NO", no)]))
    return [*questions, *TOPIC_QUESTIONS]


def render_review(item: ReviewInput) -> str:
    """Render the evidence exactly as it is sent; also the cache key."""

    lines = [f"Từ khoá đề xuất {n}: {query}" for n, query in enumerate(item.queries, start=1)]
    lines.append(f"Topic: {item.topic_name}")
    if item.topic_summary:
        lines.append(f"Tóm tắt topic: {item.topic_summary}")
    lines.append(f"Trạng thái trend: {item.trend_status or 'chưa thành trend'}")
    lines.append("Từ khoá đang chạy của topic: " + (", ".join(sorted(item.topic_keywords)) or "không có"))
    lines.append("Từ khoá đang chạy toàn hệ thống: " + (", ".join(sorted(item.active_keywords)[:MAX_LISTED_KEYWORDS]) or "không có"))
    if item.past_keywords:
        lines.append("Kết quả các từ khoá trước của topic:")
        for past in sorted(item.past_keywords, key=lambda entry: entry.query):
            state = "đang chạy" if past.active else f"đã dừng ({past.stop_reason or 'không rõ'})"
            lines.append(f"- {past.query}: {past.items_into_topic} bài vào topic, {past.empty_crawls} lượt cào rỗng liên tiếp, {state}")
    return "\n".join([*lines, "", "Bài mẫu của topic:", item.evidence])


def _label(answer: Judgement) -> str | None:
    """Return the most likely label, or None when the question was refused."""

    return answer.choice if answer.status == OK else None


class LLMTopicReviewer:
    """Topic reviewer backed by the configured Decisions provider."""

    def __init__(self, settings: LLMSettings, client: object | None = None) -> None:
        """Wire settings and, in tests, a fake client."""

        self._settings = settings
        self._client = LazyClient(settings, client)
        self.identity = scoring_identity(settings, PROMPT_VERSION)

    def review(self, item: ReviewInput) -> ReviewResult:
        """Review one topic; see `TopicReviewer.review`."""

        answers, usage = ask(self._client.get(), self._settings, render_review(item), questions_for(len(item.queries)))
        verdicts = []
        for n, query in enumerate(item.queries, start=1):
            decision = answers[f"decision_{n}"]
            flags = {flag: answers[f"{flag}_{n}"] for flag in FLAGS if answers[f"{flag}_{n}"].status == OK}
            answered = decision.status == OK
            verdicts.append(KeywordVerdict(query, decision.choice if answered else None,
                                           round(decision.of("APPROVE") * 100) if answered else None,
                                           {flag: answer.choice == "YES" for flag, answer in flags.items()},
                                           {flag: answer.of("YES") for flag, answer in flags.items()}))
        return ReviewResult(_label(answers["sentiment"]), _label(answers["risk"]), tuple(verdicts), usage)


def review_document(verdict: KeywordVerdict, identity: CallIdentity, *, run_id: str, reviewed_at: object) -> dict:
    """Shape one keyword verdict for `keyword_proposals.review`."""

    return {"status": OK, "decision": verdict.decision, "score": verdict.score, "flags": dict(verdict.flags),
            "flag_probabilities": dict(verdict.flag_probabilities), "identity_key": identity.key, "model": identity.model,
            "prompt_version": identity.prompt_version, "run_id": run_id, "reviewed_at": reviewed_at}
