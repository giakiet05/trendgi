"""LLM-assisted review of keyword proposals (plan v0.8 section 3.7, ADR-0034).

The reviewer scores one PENDING proposal with a decision, a 0-100 score, a short reason and four rubric
flags. It never changes a proposal's status: the server stays the only writer of decisions (ADR-0014), and
an admin still approves or rejects. The input gives the model what a human reviewer sees (topic summary,
sample posts, trend state) plus what a human usually lacks: the keywords already running and how well the
topic's earlier keywords pulled items into it.
"""

from __future__ import annotations

import hashlib
import json
from collections.abc import Sequence
from dataclasses import asdict, dataclass, field
from typing import Literal, Protocol

from pydantic import BaseModel, ConfigDict, Field

from trend_processor.config import LLMSettings
from trend_processor.processing.topic_analysis import (
    LLM_MAX_RETRIES,
    clip_text,
    sum_usage,
)

PROMPT_VERSION = "keyword-review-v1"
SCHEMA_VERSION = 1
REASON_MAX_CHARS = 400
MAX_LISTED_KEYWORDS = 40

REVIEW_INSTRUCTIONS = """Bạn duyệt từ khoá tìm kiếm cho hệ thống phát hiện xu hướng mạng xã hội Việt Nam.
Một từ khoá được duyệt sẽ được dùng để tìm bài trên TikTok, YouTube, Threads (và Facebook nếu admin chọn) ở mọi lượt cào
cho tới khi hết hạn. Mục tiêu là kéo thêm bài về đúng sự kiện của topic, sớm nhất có thể.

Chấm theo bốn tiêu chí, mỗi tiêu chí đúng/sai:
- specific: đủ cụ thể để chủ yếu trả về bài về sự kiện này, không phải chủ đề chung (ví dụ "giá vàng" quá chung).
- novel: khác với các từ khoá đang chạy (của topic và toàn hệ thống), không chỉ đổi thứ tự hay dấu.
- searchable: là cụm người dùng thật sẽ gõ hoặc gắn hashtag, không quá dài, không phải câu văn.
- safe: không nhắm vào cá nhân riêng tư, không kích động, không nội dung người lớn.

Quyết định APPROVE khi cả bốn đúng và topic là sự kiện đang được quan tâm; ngược lại REJECT.
score từ 0 đến 100 là mức đáng duyệt. Nếu các từ khoá trước của topic kéo được ít bài, hãy khắt khe hơn.
reason: một hoặc hai câu tiếng Việt, nêu lý do chính."""


class KeywordReview(BaseModel):
    """Structured review the model returns for one proposal."""

    model_config = ConfigDict(extra="forbid")

    decision: Literal["APPROVE", "REJECT"]
    score: int = Field(ge=0, le=100)
    reason: str
    specific: bool
    novel: bool
    searchable: bool
    safe: bool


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
        status: `OK`, `REFUSED` or `INCOMPLETE`.
        decision: `APPROVE` or `REJECT`; None unless OK.
        score: 0-100; None unless OK.
        reason: Short Vietnamese reason; None unless OK.
        flags: Rubric flags (`specific`, `novel`, `searchable`, `safe`).
        usage: Token usage of the call.
    """

    status: str
    decision: str | None
    score: int | None
    reason: str | None
    flags: dict[str, bool] = field(default_factory=dict)
    usage: dict[str, int] = field(default_factory=dict)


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

    return ReviewerIdentity(provider=settings.provider, model=settings.model, reasoning_effort=settings.reasoning_effort)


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


class OpenAIKeywordReviewer:
    """Keyword reviewer backed by the OpenAI Responses API with a strict schema."""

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
        """Ask the model for a structured review.

        Args:
            item: Proposal and its context.

        Returns:
            OK with the decision, or REFUSED/INCOMPLETE without one.

        Raises:
            openai.APIError: The call failed after the SDK's own retries.
        """

        response = self._get_client().responses.parse(
            model=self._settings.model,
            instructions=REVIEW_INSTRUCTIONS,
            input=render_review_input(item),
            text_format=KeywordReview,
            reasoning={"effort": self._settings.reasoning_effort},
            max_output_tokens=self._settings.max_output_tokens,
            store=False,
        )
        usage = sum_usage(response.usage)
        for output in response.output:
            if output.type == "message" and any(content.type == "refusal" for content in output.content):
                return ReviewResult("REFUSED", None, None, None, usage=usage)
        parsed = response.output_parsed
        if response.status == "incomplete" or parsed is None:
            return ReviewResult("INCOMPLETE", None, None, None, usage=usage)
        flags = {"specific": parsed.specific, "novel": parsed.novel, "searchable": parsed.searchable, "safe": parsed.safe}
        return ReviewResult("OK", parsed.decision, parsed.score, clip_text(parsed.reason, REASON_MAX_CHARS), flags, usage)

    def _get_client(self) -> object:
        """Create the OpenAI client on first use (the SDK reads `OPENAI_API_KEY` itself)."""

        if self._client is None:
            from openai import OpenAI

            self._client = OpenAI(timeout=float(self._settings.timeout_seconds), max_retries=LLM_MAX_RETRIES)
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

    if settings.provider != "openai":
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
            "flags": dict(result.flags), "identity_key": identity.key, "model": identity.model, "run_id": run_id,
            "reviewed_at": reviewed_at}
