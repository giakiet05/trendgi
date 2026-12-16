"""LLM-assisted review of keyword proposals (plan v0.8 section 3.7, ADR-0034, ADR-0039).

The reviewer judges one PENDING proposal with the Decisions API (a decision and four rubric flags, each with
a probability per answer; the score is P(APPROVE) x 100), then asks the Responses API only to write a short
reason for that verdict. It never changes a proposal's status: the server stays the only writer of decisions (ADR-0014), and
an admin still approves or rejects. The input gives the model what a human reviewer sees (topic summary,
sample posts, trend state) plus what a human usually lacks: the keywords already running and how well the
topic's earlier keywords pulled items into it.
"""

from __future__ import annotations

import hashlib
import json
from collections.abc import Sequence
from dataclasses import asdict, dataclass, field
from typing import Protocol

from pydantic import BaseModel, ConfigDict

from trend_processor.config import LLMSettings
from trend_processor.processing.topic_analysis import (
    LLM_MAX_RETRIES,
    Judgement,
    clip_text,
    judgement_from,
    sum_usage,
)

# v2 (ADR-0039): the verdict and flags come from the Decisions API; Responses only writes the reason.
# v3 (plan v0.9.15, ADR-0055): do not reject proposals solely because the topic is not yet a trend, is STABLE,
# or had prior keywords expire by routine TTL; only tighten when earlier keywords stopped with empty/low yields.
PROMPT_VERSION = "keyword-review-v3"
SCHEMA_VERSION = 2
REASON_MAX_CHARS = 400
MAX_LISTED_KEYWORDS = 40
FLAGS = ("specific", "novel", "searchable", "safe")

_CONTEXT = (
    "The input is a proposed search keyword for a Vietnamese social media trend detection system, with the topic it "
    "came from (name, summary, sample posts, trend state), the keywords already running, and how the topic's earlier "
    "keywords performed. An approved keyword is searched on TikTok, YouTube, Threads (and Facebook) on every crawl "
    "until it expires; the goal is to pull in more posts about this topic's event as early as possible. "
)
_YES_NO = "Answer YES or NO."

REVIEW_QUESTIONS = [
    {
        "type": "choice",
        "name": "decision",
        "instructions": _CONTEXT + (
            "Decide whether an admin should approve this keyword. Approve when it is specific, novel, searchable "
            "and safe, and the topic is a current or developing event/story (entertainment, drama, sports, tech, "
            "lifestyle, economy, or news). Do NOT reject a keyword merely because the topic is not yet a trend "
            "('chưa thành trend') or is currently STABLE — early and ongoing discovery is the goal of keywords. "
            "Do NOT penalize prior keywords that stopped due to routine TTL expiration after pulling useful posts; "
            "only be stricter when earlier keywords for this topic stopped due to EMPTY_CRAWLS or pulled very few posts."
        ),
        "choices": [
            {"value": "APPROVE", "description": "Worth running: it should bring more posts about this event soon."},
            {"value": "REJECT", "description": "Not worth running: too broad, redundant, unsearchable, unsafe, or the topic is not a current event."},
        ],
    },
    {
        "type": "choice",
        "name": "specific",
        "instructions": _CONTEXT + "Is the keyword specific enough to return mostly posts about this event rather than a "
                                   "general subject (for example 'giá vàng' is too general)? " + _YES_NO,
        "choices": [{"value": "YES", "description": "Mostly posts about this event."},
                    {"value": "NO", "description": "Mostly posts about a broader or different subject."}],
    },
    {
        "type": "choice",
        "name": "novel",
        "instructions": _CONTEXT + "Is the keyword different from the keywords already running for this topic and "
                                   "system-wide, not just a reordering or a change of diacritics? " + _YES_NO,
        "choices": [{"value": "YES", "description": "Adds a new search angle."},
                    {"value": "NO", "description": "Duplicates or nearly duplicates a running keyword."}],
    },
    {
        "type": "choice",
        "name": "searchable",
        "instructions": _CONTEXT + "Is the keyword a phrase real users would type or use as a hashtag, short and not a "
                                   "full sentence? " + _YES_NO,
        "choices": [{"value": "YES", "description": "A natural search phrase."},
                    {"value": "NO", "description": "Too long, sentence-like or unnatural to search."}],
    },
    {
        "type": "choice",
        "name": "safe",
        "instructions": _CONTEXT + "Is the keyword safe: it does not target a private individual, incite, or seek adult "
                                   "content? " + _YES_NO,
        "choices": [{"value": "YES", "description": "Safe to run."},
                    {"value": "NO", "description": "Targets a private person, incites, or seeks adult content."}],
    },
]

REASON_INSTRUCTIONS = """Bạn viết lý do cho một kết luận duyệt từ khoá tìm kiếm đã được chấm sẵn.
Đầu vào là từ khoá đề xuất, topic gốc, các từ khoá đang chạy, kết quả các từ khoá trước của topic, và dòng "Kết luận đã chấm".
Viết `reason`: một hoặc hai câu tiếng Việt giải thích vì sao kết luận đó hợp lý, nêu tiêu chí quyết định
(cụ thể, mới, dễ tìm, an toàn, hoặc topic có còn là sự kiện đang được quan tâm). Không đổi kết luận, không bịa thông tin."""


# Pydantic sends this docstring to the model as the schema description, so it addresses the model.
class KeywordReason(BaseModel):
    """Short Vietnamese reason for an already decided keyword review."""

    model_config = ConfigDict(extra="forbid")

    reason: str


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
    """Everything the reviewer sees about one proposal.

    Attributes:
        query: Proposed search query.
        topic_name: LLM name of the topic.
        topic_summary: LLM summary of the topic.
        evidence: Rendered sample posts of the topic (same text ANALYZE_TOPICS sends).
        trend_status: Status of the topic's live trend, or None.
        topic_keywords: Queries already running for this topic.
        active_keywords: Queries running system-wide.
        past_keywords: Earlier keywords of the topic with their results.
    """

    query: str
    topic_name: str | None
    topic_summary: str | None
    evidence: str
    trend_status: str | None
    topic_keywords: Sequence[str] = ()
    active_keywords: Sequence[str] = ()
    past_keywords: Sequence[PastKeyword] = ()


@dataclass(frozen=True)
class ReviewerIdentity:
    """Everything that changes a review; stored with it.

    Attributes:
        provider: LLM provider.
        model: Model ID.
        reasoning_effort: Reasoning effort of the call.
        prompt_version: Version of the instructions.
        schema_version: Version of the stored review shape.
    """

    provider: str
    model: str
    reasoning_effort: str
    prompt_version: str = PROMPT_VERSION
    schema_version: int = SCHEMA_VERSION

    @property
    def key(self) -> str:
        """Return a short stable hash of the identity."""

        return hashlib.sha256(json.dumps(asdict(self), sort_keys=True).encode("utf-8")).hexdigest()[:16]


@dataclass(frozen=True)
class ReviewResult:
    """Outcome of reviewing one proposal.

    Attributes:
        status: Status of the `decision` judgement: `OK` or `REFUSED` (no verdict, so no review is stored).
        decision: `APPROVE` or `REJECT`; None unless OK.
        score: P(APPROVE) x 100 rounded; None unless OK.
        reason: Short Vietnamese reason; None when not OK or when the reason call failed.
        flags: Rubric flags answered by Decisions (`specific`, `novel`, `searchable`, `safe`); a refused flag is left out.
        usage: Token usage summed over both calls.
        approve_probability: P(APPROVE); None unless OK.
        flag_probabilities: P(YES) per answered flag.
        judgement_status: Status of every Decisions question (`OK` or `REFUSED`).
        reason_status: `OK`, `REFUSED` or `INCOMPLETE` for the reason call; None when it was not made.
        incomplete_reason: `incomplete_details.reason` of an incomplete reason call (`empty_output` when blank).
    """

    status: str
    decision: str | None
    score: int | None
    reason: str | None
    flags: dict[str, bool] = field(default_factory=dict)
    usage: dict[str, int] = field(default_factory=dict)
    approve_probability: float | None = None
    flag_probabilities: dict[str, float] = field(default_factory=dict)
    judgement_status: dict[str, str] = field(default_factory=dict)
    reason_status: str | None = None
    incomplete_reason: str | None = None


class KeywordReviewer(Protocol):
    """Reviews keyword proposals; tests inject a fake."""

    identity: ReviewerIdentity

    def review(self, item: ReviewInput) -> ReviewResult:
        """Review one proposal.

        Args:
            item: Proposal and its context.

        Returns:
            The review and its token usage.
        """


def identity_of(settings: LLMSettings) -> ReviewerIdentity:
    """Return the reviewer identity of the LLM settings."""

    return ReviewerIdentity(provider=settings.effective_provider, model=settings.effective_model, reasoning_effort=settings.reasoning_effort)


def render_review_input(item: ReviewInput) -> str:
    """Render the review input as the exact text sent to the model (also the cache key).

    Args:
        item: Proposal and its context.

    Returns:
        Plain text with stable ordering.
    """

    lines = [f"Từ khoá đề xuất: {item.query}", f"Topic: {item.topic_name or '(chưa đặt tên)'}"]
    if item.topic_summary:
        lines.append(f"Tóm tắt topic: {item.topic_summary}")
    lines.append(f"Trạng thái trend: {item.trend_status or 'chưa thành trend'}")
    lines.append("Từ khoá đang chạy của topic: " + (", ".join(sorted(item.topic_keywords)) or "không có"))
    active = sorted(item.active_keywords)[:MAX_LISTED_KEYWORDS]
    lines.append("Từ khoá đang chạy toàn hệ thống: " + (", ".join(active) or "không có"))
    if item.past_keywords:
        lines.append("Kết quả các từ khoá trước của topic:")
        for past in sorted(item.past_keywords, key=lambda entry: entry.query):
            state = "đang chạy" if past.active else f"đã dừng ({past.stop_reason or 'không rõ'})"
            lines.append(f"- {past.query}: {past.items_into_topic} bài vào topic, {past.empty_crawls} lượt cào rỗng liên tiếp, {state}")
    lines.append("")
    lines.append("Bài mẫu của topic:")
    lines.append(item.evidence)
    return "\n".join(lines)


def render_verdict(decision: Judgement, flags: dict[str, Judgement]) -> str:
    """Render the Decisions verdict appended to the reason call's input.

    Args:
        decision: The `decision` judgement (status OK).
        flags: Flag name -> judgement.

    Returns:
        One line such as `Kết luận đã chấm: APPROVE (P(APPROVE) = 0.82); không đạt: specific`.
    """

    failed = [name for name in FLAGS if flags[name].status == "OK" and flags[name].choice == "NO"]
    approve = decision.probabilities.get("APPROVE", 0.0)
    return f"Kết luận đã chấm: {decision.choice} (P(APPROVE) = {approve:.2f}); không đạt: {', '.join(failed) or 'không có'}"


class OpenAIKeywordReviewer:
    """Keyword reviewer: OpenAI Decisions API for the verdict and flags, Responses API for the reason."""

    def __init__(self, settings: LLMSettings, client: object | None = None) -> None:
        """Wire the client.

        Args:
            settings: LLM settings (shared with topic analysis).
            client: OpenAI client; built lazily from `OPENAI_API_KEY` when None.
        """

        self._settings = settings
        self._client = client
        self.identity = identity_of(settings)

    def review(self, item: ReviewInput) -> ReviewResult:
        """Judge the proposal, then ask for the reason of that verdict.

        The reason call is skipped when the decision is refused: without a verdict there is nothing to explain.

        Args:
            item: Proposal and its context.

        Returns:
            OK with the verdict (the reason may still be missing, see `reason_status`), or REFUSED without one.

        Raises:
            openai.APIError: A call failed after the SDK's own retries.
        """

        client = self._get_client()
        rendered = render_review_input(item)
        decided = client.decisions.create(model=self._settings.resolved_decision_model, input=rendered, questions=REVIEW_QUESTIONS)
        answers = {answer.name: answer for answer in decided.answers}
        verdict = judgement_from(answers.get("decision"))
        flags = {name: judgement_from(answers.get(name)) for name in FLAGS}
        statuses = {"decision": verdict.status, **{name: judgement.status for name, judgement in flags.items()}}
        answered = {name: judgement for name, judgement in flags.items() if judgement.status == "OK"}
        flag_values = {name: judgement.choice == "YES" for name, judgement in answered.items()}
        flag_probabilities = {name: judgement.probabilities.get("YES", 0.0) for name, judgement in answered.items()}
        if verdict.status != "OK":
            return ReviewResult("REFUSED", None, None, None, flag_values, sum_usage(decided.usage),
                                flag_probabilities=flag_probabilities, judgement_status=statuses)
        parse_kwargs = {
            "model": self._settings.resolved_response_model,
            "instructions": REASON_INSTRUCTIONS,
            "input": f"{rendered}\n\n{render_verdict(verdict, flags)}",
            "text_format": KeywordReason,
            "reasoning": {"effort": self._settings.reasoning_effort},
            "max_output_tokens": self._settings.max_output_tokens,
            "store": False,
        }
        if self._settings.service_tier and self._settings.response_provider == "openai":
            parse_kwargs["service_tier"] = self._settings.service_tier
        response = client.responses.parse(**parse_kwargs)
        reason_status, reason, incomplete = self._reason(response)
        approve = verdict.probabilities.get("APPROVE", 0.0)
        return ReviewResult("OK", verdict.choice, round(approve * 100), reason, flag_values, sum_usage(decided.usage, response.usage),
                            approve_probability=approve, flag_probabilities=flag_probabilities, judgement_status=statuses,
                            reason_status=reason_status, incomplete_reason=incomplete)

    @staticmethod
    def _reason(response: object) -> tuple[str, str | None, str | None]:
        """Read the reason, a refusal or an incomplete response.

        Returns:
            `(status, reason, incomplete_reason)`.
        """

        for output in response.output:
            if output.type == "message" and any(content.type == "refusal" for content in output.content):
                return "REFUSED", None, None
        if response.status == "incomplete":
            details = getattr(response, "incomplete_details", None)
            return "INCOMPLETE", None, details.reason if details else None
        parsed = response.output_parsed
        if parsed is None or not parsed.reason.strip():
            return "INCOMPLETE", None, "empty_output"
        return "OK", clip_text(parsed.reason, REASON_MAX_CHARS), None

    def _get_client(self) -> object:
        """Create the configured Decisions + Responses client on first use."""

        if self._client is None:
            from trend_processor.processing.llm_clients import build_llm_client

            self._client = build_llm_client(self._settings, max_retries=LLM_MAX_RETRIES)
        return self._client


def build_reviewer(settings: LLMSettings) -> KeywordReviewer:
    """Build the reviewer for the configured provider.

    Args:
        settings: LLM settings.

    Returns:
        Reviewer instance.

    Raises:
        ValueError: The provider is not supported.
    """

    if settings.provider not in ("openai", "split"):
        raise ValueError(f"unsupported LLM provider for keyword review: {settings.provider}")
    return OpenAIKeywordReviewer(settings)


def review_document(result: ReviewResult, identity: ReviewerIdentity, *, run_id: str, reviewed_at: object) -> dict:
    """Shape a review for `keyword_proposals.review`.

    Args:
        result: Reviewer outcome.
        identity: Reviewer identity.
        run_id: Run that reviewed.
        reviewed_at: Review time.

    Returns:
        Stored mapping.
    """

    return {"status": result.status, "decision": result.decision, "score": result.score, "reason": result.reason,
            "flags": dict(result.flags), "approve_probability": result.approve_probability,
            "flag_probabilities": dict(result.flag_probabilities), "judgement_status": dict(result.judgement_status),
            "reason_status": result.reason_status, "incomplete_reason": result.incomplete_reason,
            "identity_key": identity.key, "model": identity.model, "prompt_version": identity.prompt_version,
            "run_id": run_id, "reviewed_at": reviewed_at}
