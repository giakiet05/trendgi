"""Analyze open trends with an LLM: score sentiment and risk (Decisions API), write briefing (Responses API).

Mirrors `topic_analysis.py`: both calls share one deterministic evidence block for prompt caching,
the Decisions API returns calibrated probabilities without free text, and the Responses API writes
the Vietnamese trend briefing under a strict JSON schema.
"""

from __future__ import annotations

import re
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from datetime import datetime, timezone
from typing import Protocol

from pydantic import BaseModel, ConfigDict

from trend_processor.config import LLMSettings
from trend_processor.processing.topic_analysis import (
    AnalyzerIdentity,
    Judgement,
    clip_text,
    judgement_from,
    sum_usage,
)

# Retries of one LLM call on connection errors, timeouts, 429 and 5xx; a backtest series once stopped on one drop.
LLM_MAX_RETRIES = 6
# v3: a trend keeps the story it was named after when it opened (ADR-0027).
# v4 (ADR-0039): whether the evidence still follows the locked story is the Decisions question `on_story`,
# no longer a sentence the Responses call writes into `summary`.
# v5 (plan v0.9 3.10, 3.17): calibrated `on_story` threshold, evolving trend headline gated on `ON_STORY`,
# and clearer event-progression criteria so follow-up stages of the same event stay `ON_STORY`.
# v6 (plan v0.9 3.20): Decisions judges `marketing_stance` (RIDE/CAUTIOUS/AVOID) and `social_management_stance`
# (MONITOR/WATCH/INTERVENE); Responses writes separate rationale and concrete actions per audience.
# v7 (plan v0.9.1 3.17): a trend is named by its topic; the model writes `development`, one sentence on the latest
# development, instead of a headline.
# v8 (plan v0.9.1 3.18): the input lists the story events already recorded on the trend and the model returns only
# `new_events`, each dated, so the trend page shows one merged development timeline instead of rewritten lists.
# v9: Vietnamese journalistic instructions; forbid meta-reporting ("Các bài đăng cho biết...", "Một video trên YouTube...").
# v10: add `major` boolean on StoryEvent so Responses API flags pivotal daily events for UI highlighting.
# v11 (plan v0.9.18): add `selected_evidence` (`post_index`, `display_title`) so the LLM curates up to 5 on-topic
# representative posts (preferring 1 per platform) and supplies Vietnamese titles for titleless social posts.
PROMPT_VERSION = "trend-analysis-v11"
SCHEMA_VERSION = 5
ON_STORY_LEVELS = ("ON_STORY", "DRIFTED", "ABSORBED")
OFF_STORY_LEVELS = frozenset({"DRIFTED", "ABSORBED"})
# Minimum combined P(DRIFTED) + P(ABSORBED) to classify a trend analysis as off-story; below this, stay ON_STORY.
ON_STORY_DRIFT_MIN = 0.70
# High-confidence single-run threshold to end an open trend as STORY_DRIFTED; otherwise require a streak.
ON_STORY_END_MIN = 0.85
ON_STORY_END_STREAK = 2
SENTIMENT_LEVELS = ("POSITIVE", "NEUTRAL", "NEGATIVE")
RISK_LEVELS = ("LOW", "MEDIUM", "HIGH")
MARKETING_STANCES = ("RIDE", "CAUTIOUS", "AVOID")
SOCIAL_MANAGEMENT_STANCES = ("MONITOR", "WATCH", "INTERVENE")
KEYWORDS_SHOWN = 10
POST_CHARS = 600
COMMENT_CHARS = 200
MAX_PROMPT_COMMENTS = 30
DEVELOPMENT_MAX_CHARS = 200
SUMMARY_MAX_CHARS = 1500
RATIONALE_MAX_CHARS = 500
ITEM_MAX_CHARS = 300
ENTITY_MAX_CHARS = 80
MAX_KEY_EVENTS = 6
MAX_NEW_EVENTS = 5
# Recorded story events sent back to the model; older ones beyond this stay stored but are not shown to it.
STORY_EVENTS_SHOWN = 40
MAX_ENTITIES = 10
MAX_GUIDANCE_ACTIONS = 4
MAX_RECOMMENDATIONS = 8
MAX_SELECTED_EVIDENCE = 5
EVIDENCE_TITLE_MAX_CHARS = 160

TREND_QUESTIONS = [
    {
        "type": "choice",
        "name": "sentiment",
        "instructions": (
            "The input describes a Vietnamese social media trend: its topic context, surge metrics, "
            "and representative posts. Judge the dominant public sentiment expressed across the posts."
        ),
        "choices": [
            {"value": "POSITIVE", "description": "Predominantly supportive, celebratory, enthusiastic or optimistic."},
            {"value": "NEUTRAL", "description": "Mostly factual reporting, announcements, balanced discussion or mixed without a clear tilt."},
            {"value": "NEGATIVE", "description": "Predominantly critical, angry, worried, scandal-driven or expressing dissatisfaction."},
        ],
    },
    {
        "type": "choice",
        "name": "risk",
        "instructions": (
            "Judge the communication, reputational, public-safety or social-crisis risk level of this trend "
            "for analysts and communications teams monitoring Vietnamese social media."
        ),
        "choices": [
            {"value": "LOW", "description": "Routine entertainment, cultural, sports or benign public interest with minimal crisis risk."},
            {"value": "MEDIUM", "description": "Notable controversy, policy debate, consumer complaints or market volatility worth monitoring."},
            {"value": "HIGH", "description": "Severe crisis, scandal, public-safety incident, unrest, legal/regulatory probe or intense backlash."},
        ],
    },
    {
        "type": "choice",
        "name": "marketing_stance",
        "instructions": (
            "Judge whether Vietnamese marketing and brand communications teams should engage with this trend "
            "(considering brand safety, audience sentiment, and commercial relevance)."
        ),
        "choices": [
            {"value": "RIDE", "description": (
                "Safe, upbeat, cultural, sports, entertainment, or product trend that brands can actively ride with creative content.")},
            {"value": "CAUTIOUS", "description": (
                "Mixed sentiment, consumer issue, or mild debate; only careful, indirect, or strictly vetted brand messaging is appropriate.")},
            {"value": "AVOID", "description": (
                "Tragedy, crime, public-safety incident, political/legal controversy, or severe crisis where brands should stay away for brand safety.")},
        ],
    },
    {
        "type": "choice",
        "name": "social_management_stance",
        "instructions": (
            "Judge what level of attention Vietnamese public-opinion analysts, community moderators, or social "
            "management teams should give this trend."
        ),
        "choices": [
            {"value": "MONITOR", "description": (
                "Routine entertainment, sports, or benign public interest with minimal social risk; passive monitoring is enough.")},
            {"value": "WATCH", "description": (
                "Notable consumer complaints, rumors, policy debate, or localized incident requiring closer tracking and fact-checking.")},
            {"value": "INTERVENE", "description": (
                "Public-safety threat, active scam/misinformation, intense public backlash, or major legal/policy crisis requiring warnings or official response.")},
        ],
    },
]

# Asked only when the trend has a locked story (ADR-0027); before that there is no story to follow.
ON_STORY_QUESTION = {
    "type": "choice",
    "name": "on_story",
    "instructions": (
        "The input describes a Vietnamese social media trend with a locked trend story: the story it was named after "
        "when it opened. Judge whether the current evidence posts still follow that locked story. New developments, "
        "outcomes, next stages, reactions, and follow-ups of the same overarching event, competition, or incident "
        "(for example, moving from qualifiers/finalists to the final match and winner) still count as ON_STORY, "
        "even when the locked opening title named an earlier stage."
    ),
    "choices": [
        {"value": "ON_STORY", "description": (
            "Most evidence posts are about the locked story, its next stages, outcomes, reactions, or direct follow-ups.")},
        {"value": "DRIFTED", "description": (
            "The posts are now mainly about a different, unrelated story or incident; the locked story is barely present.")},
        {"value": "ABSORBED", "description": (
            "The locked story is still present but only as a minor part of a broader subject, as if it was merged into a "
            "wider topic of the same kind.")},
    ],
}

TREND_INSTRUCTIONS = (
    "Bạn là biên tập viên phân tích xu hướng mạng xã hội Việt Nam cho đội ngũ truyền thông/marketing và quản lý dư luận. "
    "Hãy đọc ngữ cảnh chủ đề, số liệu bùng phát, các bài đăng bằng chứng theo trình tự thời gian và đánh giá lập trường "
    "(khi có ở cuối dữ liệu đầu vào), sau đó viết các trường sau bằng tiếng Việt tự nhiên, trực diện như tin tức:\n"
    "- `development`: đúng 1 câu tiếng Việt ngắn gọn (khoảng 8 đến 20 âm tiết, không hashtag, không ngoặc kép) nêu diễn biến "
    "mới đáng chú ý nhất của câu chuyện. Câu này hiển thị ngay dưới tên chủ đề nên không lặp lại tên chủ đề "
    "(ví dụ chủ đề 'ECCO Việt Nam giải thể nhà máy Bàu Bàng' -> 'Hơn 1.600 lao động bị ảnh hưởng').\n"
    "- `summary`: 2 đến 4 câu tóm tắt trực tiếp chuyện gì đang diễn ra và vì sao thu hút sự chú ý.\n"
    "- `key_events`: 3 đến 5 gạch đầu dòng ngắn gọn, không trùng lặp, theo trình tự thời gian nêu các mốc/chi tiết chính.\n"
    "- `new_events`: 0 đến 5 diễn biến mới của câu chuyện CHƯA có trong danh sách `Story events already recorded` ở cuối đầu vào "
    "(cùng một sự kiện nhưng diễn đạt khác vẫn tính là đã ghi nhận, chỉ trả về khi có tình tiết thực sự mới). Mỗi mục gồm "
    "`date` là ngày xảy ra theo định dạng YYYY-MM-DD (để chuỗi rỗng nếu không rõ ngày), `text` là đúng 1 câu tiếng Việt ngắn gọn "
    "(dưới 25 từ), và `major` (true/false): chỉ đặt `major: true` cho 1 đến 2 sự kiện bước ngoặt, có ý nghĩa lớn nhất trong ngày "
    "(ví dụ kết quả chính, khởi tố, sự cố lớn, tuyên bố quan trọng); các chi tiết bên lề, phản ứng phụ, cổ vũ đặt `major: false`. "
    "Trả về danh sách rỗng nếu chưa có diễn biến mới.\n"
    "- `entities`: tối đa 8 nhân vật, tổ chức, thương hiệu hoặc địa danh quan trọng xuất hiện trong dữ liệu.\n"
    "- `marketing_rationale`: 1 đến 2 câu tiếng Việt tự nhiên giải thích vì sao đội ngũ marketing/thương hiệu nên theo lập trường "
    "đã chấm (ví dụ 'Nên khai thác bắt trend vì...', 'Nên cẩn trọng vì...', 'Nên tránh tham gia vì...'). Tuyệt đối không nhắc "
    "mã tiếng Anh nội bộ như RIDE, CAUTIOUS, AVOID.\n"
    "- `marketing_actions`: 2 đến 4 hành động cụ thể cho đội ngũ marketing phù hợp với lập trường đó (góc nội dung, định dạng, "
    "nền tảng ưu tiên nếu nên khai thác; nguyên tắc an toàn thương hiệu và điều cần tránh nếu cẩn trọng/tránh).\n"
    "- `social_management_rationale`: 1 đến 2 câu tiếng Việt tự nhiên giải thích mức độ ưu tiên cho đội ngũ quản lý dư luận "
    "(ví dụ 'Chỉ cần theo dõi thông thường vì...', 'Nên theo dõi sát vì...', 'Cần cảnh báo và can thiệp sớm vì...'). Tuyệt đối "
    "không nhắc mã tiếng Anh nội bộ như MONITOR, WATCH, INTERVENE.\n"
    "- `social_management_actions`: 2 đến 4 hành động cụ thể cho đội ngũ quản lý dư luận (kiểm chứng tin đồn, cảnh báo an toàn "
    "công cộng, điểm cần phản hồi chính sách/khách hàng hoặc theo dõi điểm nóng cụ thể — không viết câu chung chung như "
    "'tiếp tục theo dõi diễn biến').\n"
    "- `selected_evidence`: chọn 0 đến 5 bài tiêu biểu nhất, BÁM SÁT 100% câu chuyện xu hướng từ danh sách `Evidence posts` "
    "(tham chiếu bằng số thứ tự `post_index` tương ứng `[1]`, `[2]`...). Ưu tiên chọn tối đa 1 bài đại diện cho mỗi nền tảng "
    "(news, youtube, tiktok, facebook, threads) nếu nền tảng đó có bài liên quan chất lượng; TUYỆT ĐỐI KHÔNG chọn bài lạc đề, "
    "clickbait hoặc spam chỉ để cho đủ 5 bài. Với mỗi bài đã chọn, viết `display_title` là tiêu đề tiếng Việt ngắn gọn, trực diện "
    "(8 đến 22 từ, không hashtag, không ngoặc kép) phản ánh đúng nội dung bài đó (đặc biệt để gắn tiêu đề rõ ràng cho bài "
    "Facebook, TikTok, Threads vốn không có tiêu đề gốc).\n"
    "QUY TẮC VĂN PHONG BẮT BUỘC:\n"
    "- Kể thẳng sự kiện theo góc nhìn biên tập viên tin tức; TUYỆT ĐỐI KHÔNG dùng văn phong báo cáo dữ liệu như "
    "'Các bài đăng cho biết...', 'Một video trên YouTube cho biết...', 'Một bài đăng nêu...', 'Bài viết trên Facebook nhắc...', "
    "'Thông tin cho biết...'.\n"
    "- Chỉ dùng cách nói dè dặt ('trên mạng xã hội lan truyền thông tin...', 'chưa có xác nhận chính thức') khi đó thực sự là "
    "tin đồn chưa kiểm chứng hoặc gây tranh cãi.\n"
    "- Không liệt kê tên các nền tảng kiểu máy móc ('trên TikTok, Threads, Facebook và YouTube') -> viết tự nhiên 'trên mạng xã hội'.\n"
    "- Không viết các mệnh đề rào đón thừa thãi như 'nhưng không xác nhận nguyên nhân mắc bệnh' hay 'nhưng không nêu cụ thể...'.\n"
    "- Ví dụ Xấu -> Tốt:\n"
    "  * Xấu: 'Một video trên YouTube cho biết Đan Thy qua đời lúc 13 giờ 27 phút ngày 6/12.' -> Tốt: 'Đan Thy qua đời lúc 13h27 ngày 6/12.'\n"
    "  * Xấu: 'Các bài đăng ngày 6/12 cho biết cô điều trị ung thư máu khoảng 7 tháng và Trấn Thành viết lời tiễn biệt.' "
    "-> Tốt: 'Đan Thy qua đời sau khoảng 7 tháng điều trị ung thư máu; Trấn Thành cùng đông đảo người theo dõi gửi lời tiễn biệt.'\n"
    "Khi có câu chuyện đã khóa (locked trend story), viết `development`, `summary` và `key_events` xoay quanh tiến triển của "
    "câu chuyện đó; việc bằng chứng còn bám sát câu chuyện hay không được chấm riêng. Khi có `Public reactions (top comments)`, "
    "dùng để nắm cảm xúc và mối quan tâm của cộng đồng, nhưng không coi tin đồn chưa kiểm chứng trong bình luận là sự thật. "
    "Bám sát tuyệt đối dữ liệu bằng chứng được cung cấp, không bịa đặt sự kiện, ngày tháng hay tên riêng."
)


# Pydantic sends this docstring to the model as the schema description, so it addresses the model.
class StoryEvent(BaseModel):
    """One dated development of the trend's story; `date` is YYYY-MM-DD (or empty), `major` flags pivotal events."""

    model_config = ConfigDict(extra="forbid")

    date: str
    text: str
    major: bool


class SelectedEvidence(BaseModel):
    """One evidence post curated for public display, referenced by its 1-based `[index]` in Evidence posts."""

    model_config = ConfigDict(extra="forbid")

    post_index: int
    display_title: str


# Pydantic sends this docstring to the model as the schema description, so it addresses the model.
# Length and count limits are applied after parsing: strict schemas do not support length keywords.
class TrendDescription(BaseModel):
    """Vietnamese briefing and audience-specific action guidance of one open social media trend."""

    model_config = ConfigDict(extra="forbid")

    development: str
    summary: str
    key_events: list[str]
    new_events: list[StoryEvent]
    entities: list[str]
    marketing_rationale: str
    marketing_actions: list[str]
    social_management_rationale: str
    social_management_actions: list[str]
    selected_evidence: list[SelectedEvidence]


@dataclass(frozen=True)
class TrendEvidencePost:
    """One evidence post attached to a trend, carrying time, platform and optional document ID."""

    published_at: datetime | None
    source: str
    text: str
    document_id: str | None = None


@dataclass(frozen=True)
class TrendComment:
    """One anonymized top comment sampled from a trend's evidence posts (plan v0.9.8 3.9)."""

    source: str
    text: str
    likes: int | None = None


@dataclass(frozen=True)
class TrendInput:
    """Evidence about one open trend sent to both OpenAI calls.

    Attributes:
        trend_id: Trend ID (not sent to the model).
        topic_name: Analyzed topic name when available, otherwise topic keywords.
        topic_summary: Analyzed topic summary, or None.
        topic_scope: Analyzed topic scope (`EVENT`, `GENERAL`, ...), or None.
        keywords: Top `(term, weight)` pairs of the underlying topic.
        status: Current trend lifecycle status (`CANDIDATE`, `RISING`, ...).
        created_at: Timestamp when the trend episode first opened.
        detection: Latest `detection` document (z, items, expected, channels, window_hours), or None.
        sources: Post count per platform in the latest trend observation.
        posts: Representative and sampled posts ordered chronologically.
        wave: Current wave number (lifecycle v2), or None.
        waves: Earlier and current waves with start, peak time and peak share (lifecycle v2).
        dynamics: Spread numbers from EVALUATE_TRENDS (`processing.dynamics`), or None.
        identity: Story locked at the analysis that opened the trend (`title`: the topic name then, `summary`), or
            None before the first complete analysis (ADR-0027).
        story_events: Events already recorded on the trend (`date`, `text`), oldest first (plan v0.9.1 3.18).
    """

    trend_id: str
    topic_name: str
    topic_summary: str | None
    topic_scope: str | None
    keywords: Sequence[tuple[str, float]]
    status: str
    created_at: datetime | None
    detection: Mapping[str, object] | None
    sources: Mapping[str, int]
    posts: Sequence[TrendEvidencePost]
    wave: int | None = None
    waves: Sequence[Mapping[str, object]] = ()
    dynamics: Mapping[str, object] | None = None
    identity: Mapping[str, object] | None = None
    story_events: Sequence[Mapping[str, object]] = ()
    comments: Sequence[TrendComment] = ()


@dataclass(frozen=True)
class TrendAnalyzerResult:
    """Outcome of analyzing one open trend."""

    description_status: str
    development: str | None
    summary: str | None
    key_events: tuple[str, ...]
    entities: tuple[str, ...]
    recommendations: tuple[str, ...]
    incomplete_reason: str | None
    sentiment: Judgement
    risk: Judgement
    usage: dict[str, int]
    # None when the trend had no locked story, so the question was not asked.
    on_story: Judgement | None = None
    marketing_stance: Judgement | None = None
    social_management_stance: Judgement | None = None
    marketing_rationale: str | None = None
    marketing_actions: tuple[str, ...] = ()
    social_management_rationale: str | None = None
    social_management_actions: tuple[str, ...] = ()
    # Developments not yet recorded on the trend, as `{"date": "YYYY-MM-DD" | None, "text": ...}` (plan v0.9.1 3.18).
    new_events: tuple[dict, ...] = ()
    # Curated representative posts for public display: `{"document_id": ..., "source": ..., "display_title": ...}` (plan v0.9.18).
    selected_evidence: tuple[dict, ...] = ()


class TrendAnalyzer(Protocol):
    """Analyzes open trends; tests inject a fake."""

    identity: AnalyzerIdentity

    def analyze(self, trend: TrendInput) -> TrendAnalyzerResult:
        """Analyze one open trend.

        Args:
            trend: Evidence about the trend.

        Returns:
            Briefing, sentiment/risk judgements and summed token usage.

        Raises:
            openai.APIError: The provider failed after the SDK's own retries.
        """


def off_story_probability(probabilities: Mapping[str, float] | None) -> float:
    """Return the combined probability that a trend analysis has drifted or been absorbed (`P(DRIFTED) + P(ABSORBED)`).

    Args:
        probabilities: Choice probabilities from the `on_story` Decisions answer, or None.

    Returns:
        Sum in `[0, 1]`, or `0.0` when probabilities are missing.
    """

    if not probabilities:
        return 0.0
    return float(probabilities.get("DRIFTED", 0.0)) + float(probabilities.get("ABSORBED", 0.0))


def resolve_on_story(judgement: Judgement | None, *, drift_min: float = ON_STORY_DRIFT_MIN) -> str | None:
    """Apply the calibrated off-story probability threshold to an `on_story` Decisions judgement.

    Raw argmax labels borderline follow-ups (e.g. P(DRIFTED)=0.47 vs P(ON_STORY)=0.43) as DRIFTED.
    Requiring combined P(DRIFTED) + P(ABSORBED) >= `drift_min` keeps uncertain cases ON_STORY while
    still catching split off-story probability mass.

    Args:
        judgement: `on_story` judgement, or None when the question was not asked.
        drift_min: Minimum combined off-story probability required to return `DRIFTED` or `ABSORBED`.

    Returns:
        `ON_STORY`, `DRIFTED`, `ABSORBED`, or None when not asked or refused.
    """

    if judgement is None or judgement.status != "OK":
        return None
    if not judgement.probabilities:
        return judgement.choice
    p_drifted = float(judgement.probabilities.get("DRIFTED", 0.0))
    p_absorbed = float(judgement.probabilities.get("ABSORBED", 0.0))
    if p_drifted + p_absorbed < drift_min:
        return "ON_STORY"
    return "ABSORBED" if p_absorbed > p_drifted else "DRIFTED"


def trend_identity_of(settings: LLMSettings) -> AnalyzerIdentity:
    """Build the trend analyzer identity from LLM settings without contacting the provider."""

    return AnalyzerIdentity(settings.effective_provider, settings.effective_model, settings.reasoning_effort,
                            prompt_version=PROMPT_VERSION, schema_version=SCHEMA_VERSION)


def render_trend_evidence(trend: TrendInput) -> str:
    """Render deterministic plain-text evidence shared by Decisions and Responses calls."""

    lines = [f"Topic: {trend.topic_name}"]
    if trend.topic_scope:
        lines.append(f"Topic scope: {trend.topic_scope}")
    if trend.topic_summary:
        lines.append(f"Topic summary: {clip_text(trend.topic_summary, SUMMARY_MAX_CHARS)}")
    if trend.keywords:
        lines.append("Keywords: " + ", ".join(term for term, _ in trend.keywords[:KEYWORDS_SHOWN]))
    opened = trend.created_at.astimezone(timezone.utc).strftime("%Y-%m-%d %H:%M UTC") if trend.created_at else "unknown"
    lines.append(f"Trend episode: status={trend.status}, opened_at={opened}")
    if trend.identity:
        lines.append(f"Locked trend story (named when the trend opened): {trend.identity.get('title')}")
        if trend.identity.get("summary"):
            lines.append(f"Locked story summary: {clip_text(str(trend.identity['summary']), SUMMARY_MAX_CHARS)}")
    lines.extend(lifecycle_lines(trend))
    if trend.detection:
        z = trend.detection.get("z")
        expected = trend.detection.get("expected")
        z_text = f"{float(z):.2f}" if isinstance(z, (int, float)) else "unknown"
        expected_text = f"{float(expected):.1f}" if isinstance(expected, (int, float)) else "unknown"
        window_hours = trend.detection.get("window_hours", 6)
        lines.append(
            f"Latest {window_hours}h surge: {trend.detection.get('items', 0)} posts (usual {expected_text}, "
            f"z={z_text}), {trend.detection.get('channels', 0)} independent channels"
        )
    if trend.sources:
        lines.append("Sources in latest window: " + ", ".join(f"{src}: {cnt}" for src, cnt in sorted(trend.sources.items())))
    lines.append("Evidence posts:")
    for index, post in enumerate(trend.posts, start=1):
        when = post.published_at.astimezone(timezone.utc).strftime("%Y-%m-%d %H:%M UTC") if post.published_at else "undated"
        lines.append(f"[{index}] ({post.source}, {when}) {clip_text(post.text, POST_CHARS)}")
    if trend.comments:
        lines.append("Public reactions (top comments):")
        for index, comment in enumerate(trend.comments[:MAX_PROMPT_COMMENTS], start=1):
            likes = f", {comment.likes} likes" if comment.likes is not None else ""
            lines.append(f"[C{index}] ({comment.source}{likes}) {clip_text(comment.text, COMMENT_CHARS)}")
    # Last, so the evidence prefix stays the same for the provider's prompt cache.
    lines.append("Story events already recorded:")
    recorded = list(trend.story_events)[-STORY_EVENTS_SHOWN:]
    if not recorded:
        lines.append("(none yet)")
    for event in recorded:
        lines.append(f"- [{event.get('date') or 'undated'}] {event.get('text')}")
    return "\n".join(lines)


DATE_PATTERN = re.compile(r"^\d{4}-\d{2}-\d{2}$")


def clean_new_events(events: Sequence[object], *, limit: int = MAX_NEW_EVENTS, max_chars: int = ITEM_MAX_CHARS) -> tuple[dict, ...]:
    """Normalize the model's `new_events`: bound the text, keep only ISO dates, drop empty and repeated entries.

    Args:
        events: Parsed `StoryEvent` objects (anything with `date` and `text`).
        limit: Maximum events kept.
        max_chars: Maximum characters per event text.

    Returns:
        Events as `{"date": "YYYY-MM-DD" | None, "text": str}`, in the model's order.
    """

    cleaned: list[dict] = []
    seen: set[str] = set()
    for event in events:
        text = clip_text(str(getattr(event, "text", "") or ""), max_chars)
        if not text or text.casefold() in seen:
            continue
        seen.add(text.casefold())
        day = str(getattr(event, "date", "") or "").strip()
        cleaned.append({
            "date": day if DATE_PATTERN.match(day) else None,
            "text": text,
            "major": bool(getattr(event, "major", False)),
        })
        if len(cleaned) >= limit:
            break
    return tuple(cleaned)


def clean_items(items: Sequence[str], *, limit: int, max_chars: int) -> tuple[str, ...]:
    """Normalize, deduplicate and bound string lists returned by the model."""

    cleaned: list[str] = []
    seen: set[str] = set()
    for raw in items:
        text = clip_text(raw, max_chars)
        if not text:
            continue
        key = text.casefold()
        if key in seen:
            continue
        seen.add(key)
        cleaned.append(text)
        if len(cleaned) >= limit:
            break
    return tuple(cleaned)


def clean_selected_evidence(
    items: Sequence[object],
    posts: Sequence[TrendEvidencePost],
    *,
    limit: int = MAX_SELECTED_EVIDENCE,
    max_chars: int = EVIDENCE_TITLE_MAX_CHARS,
) -> tuple[dict, ...]:
    """Resolve 1-based `post_index` selections to document IDs, deduplicating and capping at `limit` (plan v0.9.18).

    Out-of-range indices, posts without a `document_id`, and empty titles are dropped safely.

    Args:
        items: Parsed `SelectedEvidence` entries with `post_index` and `display_title`.
        posts: Exact chronological `TrendEvidencePost` sequence sent to the model.
        limit: Maximum curated posts kept.
        max_chars: Maximum characters per `display_title`.

    Returns:
        Tuple of `{"document_id": str, "source": str, "display_title": str}` dicts.
    """

    cleaned: list[dict] = []
    seen_ids: set[str] = set()
    for item in items:
        idx = getattr(item, "post_index", None)
        if not isinstance(idx, int) or idx < 1 or idx > len(posts):
            continue
        post = posts[idx - 1]
        if not post.document_id or post.document_id in seen_ids:
            continue
        title = clip_text(str(getattr(item, "display_title", "") or ""), max_chars)
        if not title:
            continue
        seen_ids.add(post.document_id)
        cleaned.append({"document_id": post.document_id, "source": post.source, "display_title": title})
        if len(cleaned) >= limit:
            break
    return tuple(cleaned)


class OpenAITrendAnalyzer:
    """Trend analyzer backed by the OpenAI Decisions and Responses APIs."""

    def __init__(self, settings: LLMSettings, client: object | None = None) -> None:
        """Wire the client.

        Args:
            settings: LLM settings.
            client: OpenAI client; built lazily from `OPENAI_API_KEY` when None.
        """

        self._settings = settings
        self._client = client
        self.identity = trend_identity_of(settings)

    def analyze(self, trend: TrendInput) -> TrendAnalyzerResult:
        """Score sentiment and risk, then write the Vietnamese trend briefing.

        Args:
            trend: Evidence about the trend.

        Returns:
            Briefing, judgements and summed token usage.

        Raises:
            openai.APIError: A call failed after the SDK's own retries.
        """

        client = self._get_client()
        evidence = render_trend_evidence(trend)
        questions = [*TREND_QUESTIONS, ON_STORY_QUESTION] if trend.identity else TREND_QUESTIONS
        decision = client.decisions.create(model=self._settings.resolved_decision_model, input=evidence, questions=questions)
        answers = {answer.name: answer for answer in decision.answers}
        marketing_j = judgement_from(answers.get("marketing_stance"))
        social_j = judgement_from(answers.get("social_management_stance"))
        # Append the Decisions verdicts after the shared evidence prefix (ADR-0039), keeping prompt-cache prefix intact.
        briefing_input = evidence
        stance_parts = []
        if marketing_j.choice:
            stance_parts.append(f"marketing_stance={marketing_j.choice}")
        if social_j.choice:
            stance_parts.append(f"social_management_stance={social_j.choice}")
        if stance_parts:
            briefing_input = f"{evidence}\nScored audience stances: {'; '.join(stance_parts)}"
        # Sampling parameters are rejected unless the effort is `none`, so temperature is never sent.
        parse_kwargs = {
            "model": self._settings.resolved_response_model,
            "instructions": TREND_INSTRUCTIONS,
            "input": briefing_input,
            "text_format": TrendDescription,
            "reasoning": {"effort": self._settings.reasoning_effort},
            "max_output_tokens": self._settings.max_output_tokens,
            "store": False,
        }
        if self._settings.service_tier and self._settings.response_provider == "openai":
            parse_kwargs["service_tier"] = self._settings.service_tier
        response = client.responses.parse(**parse_kwargs)
        (status, development, summary, key_events, entities, m_rat, m_act, s_rat, s_act, reason) = self._briefing(response)
        parsed = response.output_parsed if status == "OK" else None
        new_events = clean_new_events(parsed.new_events) if parsed is not None else ()
        selected_evidence = clean_selected_evidence(getattr(parsed, "selected_evidence", ()), trend.posts) if parsed is not None else ()
        # Keep flat `recommendations` populated for backwards compatibility with older consumers.
        recommendations = clean_items(
            [*(f"[Marketing] {item}" for item in m_act), *(f"[Quản lý xã hội] {item}" for item in s_act)],
            limit=MAX_RECOMMENDATIONS,
            max_chars=ITEM_MAX_CHARS,
        )
        return TrendAnalyzerResult(
            description_status=status,
            development=development,
            summary=summary,
            key_events=key_events,
            entities=entities,
            recommendations=recommendations,
            incomplete_reason=reason,
            sentiment=judgement_from(answers.get("sentiment")),
            risk=judgement_from(answers.get("risk")),
            usage=sum_usage(decision.usage, response.usage),
            on_story=judgement_from(answers.get("on_story")) if trend.identity else None,
            marketing_stance=marketing_j,
            social_management_stance=social_j,
            marketing_rationale=m_rat,
            marketing_actions=m_act,
            social_management_rationale=s_rat,
            social_management_actions=s_act,
            new_events=new_events,
            selected_evidence=selected_evidence,
        )

    @staticmethod
    def _briefing(
        response: object,
    ) -> tuple[
        str, str | None, str | None, tuple[str, ...], tuple[str, ...],
        str | None, tuple[str, ...], str | None, tuple[str, ...], str | None,
    ]:
        """Read the parsed briefing, a refusal, or an incomplete response."""

        for output in response.output:
            if output.type != "message":
                continue
            for item in output.content:
                if item.type == "refusal":
                    return "REFUSED", None, None, (), (), None, (), None, (), None
        if response.status == "incomplete":
            details = response.incomplete_details
            return "INCOMPLETE", None, None, (), (), None, (), None, (), (details.reason if details else None)
        parsed = response.output_parsed
        if parsed is None or not parsed.summary.strip():
            return "INCOMPLETE", None, None, (), (), None, (), None, (), "empty_output"
        development = clip_text(parsed.development, DEVELOPMENT_MAX_CHARS) if parsed.development.strip() else None
        summary = clip_text(parsed.summary, SUMMARY_MAX_CHARS)
        key_events = clean_items(parsed.key_events, limit=MAX_KEY_EVENTS, max_chars=ITEM_MAX_CHARS)
        entities = clean_items(parsed.entities, limit=MAX_ENTITIES, max_chars=ENTITY_MAX_CHARS)
        m_rat = clip_text(parsed.marketing_rationale, RATIONALE_MAX_CHARS) if parsed.marketing_rationale.strip() else None
        m_act = clean_items(parsed.marketing_actions, limit=MAX_GUIDANCE_ACTIONS, max_chars=ITEM_MAX_CHARS)
        s_rat = clip_text(parsed.social_management_rationale, RATIONALE_MAX_CHARS) if parsed.social_management_rationale.strip() else None
        s_act = clean_items(parsed.social_management_actions, limit=MAX_GUIDANCE_ACTIONS, max_chars=ITEM_MAX_CHARS)
        return "OK", development, summary, key_events, entities, m_rat, m_act, s_rat, s_act, None

    def _get_client(self) -> object:
        """Create the configured Decisions + Responses client on first use."""

        if self._client is None:
            from trend_processor.processing.llm_clients import build_llm_client

            self._client = build_llm_client(self._settings, max_retries=LLM_MAX_RETRIES)
        return self._client


def build_trend_analyzer(settings: LLMSettings) -> TrendAnalyzer:
    """Choose the trend analyzer for the configured LLM provider."""

    if settings.provider in ("openai", "split"):
        return OpenAITrendAnalyzer(settings)
    raise ValueError(f"unknown LLM provider {settings.provider}")


def _when(value: object) -> str:
    """Format a stored datetime for the prompt, or `unknown`."""

    return value.astimezone(timezone.utc).strftime("%Y-%m-%d %H:%M UTC") if isinstance(value, datetime) else "unknown"


def lifecycle_lines(trend: TrendInput) -> list[str]:
    """Describe waves and spread so the model knows where the trend is in its lifecycle (prompt v2).

    Args:
        trend: Trend input with optional wave, waves and dynamics.

    Returns:
        Prompt lines; empty when the trend has no lifecycle data (v1 lifecycle or older trends).
    """

    lines: list[str] = []
    if trend.waves:
        parts = [f"wave {w.get('wave')}: started {_when(w.get('started_at'))}, peaked {_when(w.get('peak_at'))}" for w in trend.waves]
        lines.append(f"Waves (current wave {trend.wave}): " + "; ".join(parts))
    dynamics = trend.dynamics or {}
    if dynamics:
        windows = dynamics.get("windows") or []
        counts = ", ".join(str(window.get("posts", 0)) for window in windows)
        lines.append(f"Posts per {dynamics.get('window_hours')}h window, oldest to newest: {counts}")
        shares = dynamics.get("source_shares") or {}
        lines.append(f"First post: {_when(dynamics.get('first_post_at'))} on {dynamics.get('first_source')}; platforms: "
                     + ", ".join(f"{source} {share:.0%}" for source, share in shares.items()))
        top = dynamics.get("top_channels_share")
        if isinstance(top, (int, float)):
            lines.append(f"Top 3 channels hold {top:.0%} of posts across {dynamics.get('channels')} channels")
    return lines
