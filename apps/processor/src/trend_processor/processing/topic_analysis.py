"""Analyze topics with an LLM: score coherence, scope and domain (Decisions API), write a name and summary (Responses API).

The two calls share the same evidence but are independent: the Decisions API returns a probability
per choice, which a threshold can be calibrated on, and never writes free text; the Responses API
writes the Vietnamese name and summary under a strict JSON schema.
"""

from __future__ import annotations

import hashlib
import json
import re
from collections.abc import Mapping, Sequence
from dataclasses import asdict, dataclass, field
from typing import Protocol

from pydantic import BaseModel, ConfigDict

from trend_processor.config import LLMSettings

# Retries of one LLM call on connection errors, timeouts, 429 and 5xx; a backtest series once stopped on one drop.
LLM_MAX_RETRIES = 6
# v6 (ADR-0039): the description no longer judges whether the posts share a subject; code empties
# `key_points` and `search_queries` of flagged topics from the Decisions answers instead.
# v7 (plan v0.9 3.17): umbrella-subject topic naming with `previous_name` stability and natural Vietnamese length.
# v8 (plan v0.9.1 3.17): the topic name is also its trends' name; per-scope naming rules with bad -> good examples,
# and the scored scope is passed to the description call. 66% of v7 names broke the mechanical rules.
# v9 (plan v0.9.1 3.13, ADR-0047): a `domain` choice question joins the Decisions call; naming rules unchanged from v8.
# v10: Vietnamese journalistic instructions; forbid meta-reporting ("Các bài đăng cho biết...", "Một video...").
# v11: broaden EVENT topic names to the overarching event instead of early sub-aspects (tickets) or a single venue.
PROMPT_VERSION = "topic-analysis-v11"
# Prompt versions whose names follow the current naming rules, so a stored name may be sent as `previous_name`.
NAMING_COMPATIBLE_VERSIONS = frozenset({"topic-analysis-v8", "topic-analysis-v9", "topic-analysis-v10", PROMPT_VERSION})
SCHEMA_VERSION = 3
COHERENCE_LEVELS = ("COHERENT", "MIXED", "INCOHERENT")
SCOPES = ("EVENT", "GENERAL", "NOISE")
# Domains of plan v0.9.1 3.13 (Kiet, 06/12/2026): seven subject areas plus OTHER; codes match apps/web/src/lib/text.ts.
DOMAINS = ("NEWS", "DRAMA", "ECONOMY", "TECH", "ENTERTAINMENT", "SPORTS", "LIFESTYLE", "OTHER")
KEYWORDS_SHOWN = 10
# v5: the subject sits in the title and first lines; long tails (transcripts, hashtags) mostly add noise.
POST_CHARS = 400
# Largest channels whose share of the cluster is shown to the model.
TOP_CHANNELS_SHOWN = 3
NAME_MAX_CHARS = 120
SUMMARY_MAX_CHARS = 2400
MAX_KEY_POINTS = 5
KEY_POINT_MAX_CHARS = 320
MAX_SEARCH_QUERIES = 3
# Same bounds as the server's keyword normalization, so a proposed query can become a scraper keyword unchanged.
QUERY_MAX_RUNES = 200
# Plan v0.9 3.18: deterministic non-Vietnamese cluster filter (0 LLM tokens).
# Characters distinctive to Vietnamese (excluding accents shared with French/Spanish like é, è, ê, à, ô).
_VI_DISTINCTIVE_RE = re.compile(
    r"[ăâđơưĂÂĐƠƯảãạẳẵặẩẫậẻẽẹểễệỉĩịỏõọổỗộởỡợủũụửữựỷỹỵẢÃẠẲẴẶẨẪẬẺẼẸỂỄỆỈĨỊỎÕỌỔỖỘỞỠỢỦŨỤỬỮỰỶỸỴ]"
)
# Verified on bt-66k-v09-prompt-v7-v5: foreign clusters scored 0.029-0.125; lowest Vietnamese cluster scored 0.724.
NON_VIETNAMESE_MIN_RATIO = 0.30
NON_VIETNAMESE_MIN_SAMPLE = 5

QUESTIONS = [
    {
        "type": "choice",
        "name": "coherence",
        "instructions": (
            "The input describes one cluster of Vietnamese social media posts produced by automatic topic clustering: "
            "its top keywords, its size, and sample posts. Judge whether the posts discuss one shared subject."
        ),
        "choices": [
            {"value": "COHERENT", "description": "Nearly all posts discuss the same event, issue or subject."},
            {"value": "MIXED", "description": "A clear main subject exists, but a noticeable share of posts is about something else."},
            {"value": "INCOHERENT", "description": "No shared subject: unrelated posts, generic chit-chat or unrelated ads grouped together."},
        ],
    },
    {
        "type": "choice",
        "name": "scope",
        # v4: "without a specific event" let clusters of many separate incidents (police cases, conflicts,
        # construction projects) and routine price updates pass as EVENT, since each post is itself specific.
        # v5: COMMERCIAL and CHITCHAT merged into NOISE (handled the same way); channel and day counts added
        # because single-creator series and evenly spread beats were otherwise invisible to the model.
        "instructions": (
            "Classify what kind of subject the main body of posts in this cluster is about. Ask whether most posts refer "
            "to one and the same story. If the posts cover several distinct stories of the same kind, choose GENERAL "
            "even when each story is specific. The channel counts and posts per day are hints: posts packed into one or "
            "two days lean towards EVENT, posts spread evenly over the period lean towards GENERAL, and one channel "
            "producing most posts leans towards NOISE."
        ),
        "choices": [
            {"value": "EVENT", "description": (
                "One specific story that most posts refer to: a single incident, announcement, product launch, "
                "competition, policy draft or occasion, happening at a particular time. Posts may discuss it from "
                "different angles.")},
            {"value": "GENERAL", "description": (
                "A recurring category or ongoing beat rather than one story: many separate incidents, cases, matches, "
                "projects or conflicts of the same kind, or routine updates and forecasts on an ongoing subject.")},
            {"value": "NOISE", "description": (
                "Not a public subject: sales, shop or service advertising; personal chit-chat or greetings; personal or "
                "entertainment content such as vlogs, cooking or daily-life clips, or a series from a single creator.")},
        ],
    },
    {
        "type": "choice",
        "name": "domain",
        # v9 (plan v0.9.1 3.13): the tie-break rules are applied in order; a public figure facing the authorities is
        # NEWS, their personal life or conflicts are DRAMA, their works or results are ENTERTAINMENT or SPORTS.
        "instructions": (
            "Classify the subject area of the main body of posts in this cluster, judged by what is happening rather "
            "than by who is involved. When several areas fit, apply these rules in order: (1) if authorities act "
            "(arrest, prosecution, trial, fine), choose NEWS, even for a celebrity; (2) if the focus is the personal "
            "life or a conflict of a public figure (statements, romance, quarrels, boycotts, leaked clips), choose "
            "DRAMA; (3) if the focus is a work or an achievement, choose ENTERTAINMENT or SPORTS; (4) otherwise choose "
            "the area of the happening itself. Foreign news that belongs to a specialised area goes to that area "
            "(European football is SPORTS, a Fed rate rise is ECONOMY)."
        ),
        "choices": [
            {"value": "NEWS", "description": (
                "Current affairs: accidents, disasters, crimes and police or court cases, policies and laws, "
                "education, environment, politics and foreign affairs.")},
            {"value": "DRAMA", "description": (
                "Controversies, scandals, conflicts and the private life of public figures: artists, KOLs, streamers, "
                "athletes.")},
            {"value": "ECONOMY", "description": (
                "Economy and finance: prices, gold, stocks, banks, real estate, crypto, companies and markets.")},
            {"value": "TECH", "description": "Technology: devices and products, AI, apps, digital platforms."},
            {"value": "ENTERTAINMENT", "description": (
                "Entertainment works and professional activity: music videos, films, concerts, game shows, "
                "online trends and memes.")},
            {"value": "SPORTS", "description": "Sports: matches, tournaments, transfers, results."},
            {"value": "LIFESTYLE", "description": (
                "Everyday life and health: medicine and health care, food, travel, shopping, lifestyle.")},
            {"value": "OTHER", "description": "Scattered posts that fit none of the areas above."},
        ],
    },
]

DESCRIBE_INSTRUCTIONS = (
    "Bạn là biên tập viên phân tích các cụm bài đăng mạng xã hội và báo chí Việt Nam được gom nhóm tự động. "
    "Hãy đọc từ khóa, phân bố nền tảng và các bài đăng mẫu, sau đó viết bằng tiếng Việt tự nhiên, trực diện như tin tức:\n"
    "- `name`: tên chủ đề bằng tiếng Việt. Tên này đồng thời là tên của mọi xu hướng thuộc chủ đề (còn diễn biến chi tiết nằm ở phần tóm tắt), "
    "nên phải giữ được tính bao quát suốt vòng đời câu chuyện.\n"
    "  * Khi `Scored scope` là EVENT (một sự kiện cụ thể): nêu rõ chủ thể chính và sự việc cốt lõi, ví dụ 'Concert BIGBANG tại Hà Nội'. "
    "Giữ đầy đủ tên chính thức của giải đấu, chương trình, giải thưởng, đạo luật, sản phẩm (viết 'Chung kết Đường lên đỉnh Olympia 2026', "
    "không viết tắt); tên ngắn gọn nhờ bỏ chi tiết thừa chứ không cắt xén tên riêng.\n"
    "  * Luôn gọi tên theo sự kiện gốc bao quát cả vòng đời, KHÔNG thu hẹp theo khía cạnh phụ hay giai đoạn chuẩn bị "
    "(ví dụ các bài đang bàn mua/bán vé, lịch diễn, dự đoán, hậu trường của một concert -> vẫn gọi 'Concert BIGBANG tại Hà Nội', "
    "không gọi 'Vé concert BIGBANG tại Hà Nội').\n"
    "  * KHÔNG thu hẹp tên sự kiện/lễ hội theo một địa điểm đơn lẻ khi các bài đăng trải rộng nhiều địa điểm hoặc nhiều khía cạnh "
    "(ví dụ vừa có phố Bùi Viện, phố đi bộ Nguyễn Huệ, Hà Nội, hóa trang chung -> gọi 'Lễ hội Halloween', "
    "chỉ gắn tên một địa điểm cụ thể khi đại đa số bài đăng xoay quanh riêng địa điểm đó).\n"
    "  * Khi `Scored scope` là GENERAL hoặc NOISE (nhiều sự việc rời rạc cùng loại, hoặc không phải chủ đề công chúng): đặt nhãn ngắn 1 đến 4 từ, "
    "ví dụ 'Giá vàng', 'Bóng đá', 'Showbiz'. Nếu không có `Scored scope`, tự phán đoán từ bài đăng.\n"
    "  * Mỗi tên chỉ gọi đúng một chủ thể/sự việc: không nối hai chủ đề bằng 'và', không liệt kê bằng dấu phẩy, không dùng dấu ':'. "
    "Không bắt đầu bằng 'Vụ', 'Các', 'Tin', 'Tin tức', 'Diễn biến', 'Không khí' hay 'Nghi vấn'; gọi thẳng sự việc. "
    "Không đưa diễn biến phụ, con số thương vong/thiệt hại hay nhận định ('sức nóng', 'gây chú ý', '9 người chết') vào tên. Không hashtag, không ngoặc kép.\n"
    "  * Ví dụ Xấu -> Tốt: 'Concert BIGBANG tại Hà Nội và sức nóng ngày diễn' -> 'Concert BIGBANG tại Hà Nội'; "
    "'Vé concert BIGBANG tại Hà Nội' -> 'Concert BIGBANG tại Hà Nội'; "
    "'Lễ hội Halloween tại phố Bùi Viện' -> 'Lễ hội Halloween'; "
    "'iPhone Duo màn hình gập và đợt mở bán tại Việt Nam' -> 'iPhone Duo mở bán tại Việt Nam'; "
    "'Vụ rơi máy bay Learjet 60 khiến 9 người chết ở Florida' -> 'Máy bay Learjet 60 rơi ở Florida'; "
    "'Nghi vấn tấn công mạng Binance và biến động thị trường tiền số' -> 'Binance bị tấn công mạng'; "
    "'Chuyến thăm chính thức Việt Nam của Chủ tịch Quốc hội Lào' -> 'Chủ tịch Quốc hội Lào thăm Việt Nam'; "
    "'Phiên tòa xét xử vụ án Mr Pips Phó Đức Nam' -> 'Xét xử Mr Pips Phó Đức Nam'; "
    "GENERAL: 'Diễn biến giá vàng trong nước và thế giới cuối tháng 10' -> 'Giá vàng'; "
    "'Tin tức đời tư và hoạt động của nghệ sĩ giải trí' -> 'Showbiz'; "
    "'Các vụ tai nạn, hành hung và vụ việc được công an xác minh' -> 'An ninh trật tự'.\n"
    "  * Khi có `Current topic name` ở cuối đầu vào, giữ nguyên nếu tên đó vẫn bao quát đúng chủ đề chính và tuân thủ các quy tắc trên; ngược lại hãy đặt lại.\n"
    "- `summary`: 4 đến 6 câu cụ thể, giàu thông tin, giải thích trực tiếp chuyện gì đang xảy ra hoặc chủ đề nào đang được bàn luận. "
    "Tập trung vào chủ đề chính (bỏ qua các bài nhiễu không liên quan). Nêu rõ nhân vật, tổ chức, địa điểm, con số, ngày tháng có trong dữ liệu "
    "và tóm lược các góc nhìn, tranh luận, phản ứng nổi bật của công chúng.\n"
    "- `key_points`: 3 đến 5 gạch đầu dòng tiếng Việt ngắn gọn, không trùng lặp, nắm bắt các sự kiện, tình tiết hoặc góc nhìn cộng đồng quan trọng nhất.\n"
    "- `search_queries`: 1 đến 3 từ khóa tìm kiếm tiếng Việt ngắn (2 đến 6 từ mỗi cụm, không hashtag) để tìm thêm bài đăng về cùng chủ đề trên mạng xã hội.\n"
    "QUY TẮC VĂN PHONG BẮT BUỘC:\n"
    "- Viết trực tiếp về sự việc như biên tập viên tin tức; TUYỆT ĐỐI KHÔNG mở đầu hay chèn kiểu báo cáo dữ liệu như "
    "'Các bài đăng xoay quanh...', 'Nhóm bài viết nói về...', 'Các bài đăng cho biết...', 'Một video trên YouTube cho biết...', 'Thông tin cho biết...'.\n"
    "- Không liệt kê tên nền tảng kiểu máy móc ('trên TikTok, Threads, Facebook và YouTube') -> viết tự nhiên 'trên mạng xã hội'.\n"
    "- Không viết mệnh đề rào đón thừa thãi ('nhưng không xác nhận nguyên nhân...', 'nhưng không nêu cụ thể...'). Chỉ ghi chú chưa xác thực khi thực sự là tin đồn gây tranh cãi.\n"
    "Mọi thông tin phải bám sát tuyệt đối dữ liệu được cung cấp, không tự bịa sự kiện hay con số. Luôn điền đầy đủ mọi trường."
)


# Pydantic sends this docstring to the model as the schema description, so it addresses the model.
# Length and count limits are applied after parsing: strict schemas do not support length keywords.
class TopicDescription(BaseModel):
    """Vietnamese name, detailed summary, key points and search queries of one cluster of posts."""

    model_config = ConfigDict(extra="forbid")

    name: str
    summary: str
    key_points: list[str]
    search_queries: list[str]


@dataclass(frozen=True)
class TopicEvidencePost:
    """One evidence post sent to the topic analyzer with source, timestamp, and selection role.

    Attributes:
        text: Post analysis text.
        source: Origin platform (e.g. `news`, `threads`, `tiktok`, `youtube`), or None.
        published_at: Short UTC+7 date label (e.g. `03/11`), or None.
        role: How the post was selected (`representative`, `recent`, `sample`), or None.
    """

    text: str
    source: str | None = None
    published_at: str | None = None
    role: str | None = None


@dataclass(frozen=True)
class TopicInput:
    """Evidence about one topic sent to both calls.

    Attributes:
        topic_id: Topic ID (not sent to the model).
        keywords: `(term, weight)` pairs, best first.
        size: Number of member documents in this run.
        sources: Member count per platform.
        posts: Representative, recent, and sampled posts (plain strings or `TopicEvidencePost`).
        channels: Distinct channels among members with a known author, or None when unknown.
        top_channel_counts: Member counts of the largest channels, largest first.
        posts_per_day: `(dd/mm, count)` of members by UTC+7 publication day, oldest first.
        previous_name: Existing topic name from the prior analysis, or None for a new topic.
    """

    topic_id: str
    keywords: Sequence[tuple[str, float]]
    size: int
    sources: Mapping[str, int]
    posts: Sequence[str | TopicEvidencePost]
    channels: int | None = None
    top_channel_counts: Sequence[int] = ()
    posts_per_day: Sequence[tuple[str, int]] = ()
    previous_name: str | None = None


@dataclass(frozen=True)
class AnalyzerIdentity:
    """Everything that changes an analysis; stored with it so stale analyses can be detected.

    Attributes:
        provider: LLM provider.
        model: Model ID.
        reasoning_effort: Reasoning effort of the Responses call.
        prompt_version: Version of the questions and instructions.
        schema_version: Version of the stored analysis shape.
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
class Judgement:
    """Answer of one Decisions question.

    Attributes:
        status: `OK` or `REFUSED`.
        choice: Selected value; None when refused.
        confidence: Model confidence; None when refused.
        probabilities: Probability per choice value.
    """

    status: str
    choice: str | None = None
    confidence: float | None = None
    probabilities: dict[str, float] = field(default_factory=dict)


@dataclass(frozen=True)
class AnalyzerResult:
    """Outcome of analyzing one topic.

    Attributes:
        description_status: `OK`, `REFUSED` or `INCOMPLETE`.
        name: Vietnamese topic name; None unless the description succeeded.
        summary: Vietnamese summary; None unless the description succeeded.
        incomplete_reason: `incomplete_details.reason` of an incomplete Responses call.
        coherence: Coherence judgement.
        scope: Scope judgement.
        usage: Token usage summed over both calls.
        search_queries: Normalized Vietnamese search queries (at most three); empty unless the description succeeded.
        key_points: Cleaned key points; empty unless the description succeeded.
        domain: Domain judgement (plan v0.9.1 3.13); `REFUSED` when the answer is missing.
    """

    description_status: str
    name: str | None
    summary: str | None
    incomplete_reason: str | None
    coherence: Judgement
    scope: Judgement
    usage: dict[str, int]
    search_queries: tuple[str, ...] = ()
    key_points: tuple[str, ...] = ()
    domain: Judgement = field(default_factory=lambda: Judgement("REFUSED"))


class TopicAnalyzer(Protocol):
    """Analyzes topics; tests inject a fake."""

    identity: AnalyzerIdentity

    def analyze(self, topic: TopicInput) -> AnalyzerResult:
        """Analyze one topic.

        Args:
            topic: Evidence about the topic.

        Returns:
            Judgements, description and usage.

        Raises:
            openai.APIError: The provider failed after the SDK's own retries.
        """


def vietnamese_char_ratio(texts: Sequence[str]) -> float:
    """Return the fraction of non-empty texts containing Vietnamese-distinctive characters.

    Args:
        texts: Sampled document texts belonging to one cluster.

    Returns:
        Fraction in `[0, 1]`, or `1.0` when no non-empty texts are provided.
    """

    non_empty = [text for text in texts if text and text.strip()]
    if not non_empty:
        return 1.0
    hits = sum(1 for text in non_empty if _VI_DISTINCTIVE_RE.search(text))
    return hits / len(non_empty)


def is_non_vietnamese_cluster(texts: Sequence[str], *, min_ratio: float = NON_VIETNAMESE_MIN_RATIO,
                              min_sample: int = NON_VIETNAMESE_MIN_SAMPLE) -> tuple[bool, float]:
    """Detect predominantly foreign-language clusters deterministically before calling the LLM (plan v0.9 3.18).

    Args:
        texts: Sampled document texts of the cluster.
        min_ratio: Minimum fraction of texts with Vietnamese-distinctive characters to treat as Vietnamese.
        min_sample: Minimum non-empty texts required before flagging a cluster as non-Vietnamese.

    Returns:
        `(is_non_vietnamese, vietnamese_char_ratio)`.
    """

    non_empty = [text for text in texts if text and text.strip()]
    ratio = vietnamese_char_ratio(non_empty)
    if len(non_empty) < min_sample:
        return False, ratio
    return ratio < min_ratio, ratio


def identity_of(settings: LLMSettings) -> AnalyzerIdentity:
    """Build the analyzer identity from settings without contacting the provider.

    Args:
        settings: LLM settings.

    Returns:
        Identity.
    """

    return AnalyzerIdentity(settings.effective_provider, settings.effective_model, settings.reasoning_effort)


def _format_evidence_post(index: int, post: str | TopicEvidencePost) -> str:
    """Format one evidence post line with optional role, source, and date metadata."""

    if isinstance(post, TopicEvidencePost):
        tags = [part for part in (post.role, post.source, post.published_at) if part]
        prefix = f"[{index}] ({' | '.join(tags)}) " if tags else f"[{index}] "
        return f"{prefix}{_clip(post.text, POST_CHARS)}"
    return f"[{index}] {_clip(post, POST_CHARS)}"


def render_evidence(topic: TopicInput) -> str:
    """Render the evidence shared by both calls; static parts come first for prompt caching.

    Args:
        topic: Evidence about the topic.

    Returns:
        Plain-text evidence.
    """

    keywords = ", ".join(term for term, _ in topic.keywords[:KEYWORDS_SHOWN])
    sources = ", ".join(f"{source}: {count}" for source, count in sorted(topic.sources.items()))
    lines = [f"Keywords: {keywords}", f"Cluster size: {topic.size} posts ({sources})"]
    if topic.channels is not None:
        # Shares, not channel IDs: the model needs the concentration, and raw author IDs mean nothing to it.
        shares = ", ".join(f"{count} ({count / topic.size:.0%})" for count in topic.top_channel_counts[:TOP_CHANNELS_SHOWN]) \
            if topic.size else ""
        lines.append(f"Channels: {topic.channels} distinct; largest channels: {shares or 'none'}")
    if topic.posts_per_day:
        lines.append("Posts per day: " + ", ".join(f"{day}: {count}" for day, count in topic.posts_per_day))
    posts = "\n".join(_format_evidence_post(index, post) for index, post in enumerate(topic.posts, start=1))
    return "\n".join([*lines, f"Sample posts:\n{posts}"])


def render_describe_input(topic: TopicInput, evidence: str | None = None, scope: str | None = None) -> str:
    """Render the Responses input, appending the scored scope and `previous_name` after the shared evidence prefix.

    Keeping both out of `render_evidence` leaves the Decisions call (`coherence`, `scope`, `domain`) unbiased by the earlier
    name while preserving the shared prefix for OpenAI prompt caching. The scope is derived from the same evidence,
    so the cache key (rendered without it) still identifies the answer.

    Args:
        topic: Evidence about the topic, including optional `previous_name`.
        evidence: Pre-rendered `render_evidence(topic)` to avoid rebuilding it; computed when None.
        scope: Scope chosen by the Decisions call (`EVENT`, `GENERAL`, `NOISE`), or None when not scored yet or refused.

    Returns:
        Plain-text input for the Responses call (and, without `scope`, the cache key).
    """

    lines = [render_evidence(topic) if evidence is None else evidence]
    if scope:
        lines.append(f"Scored scope: {scope}")
    previous = _clip(topic.previous_name, NAME_MAX_CHARS) if topic.previous_name and topic.previous_name.strip() else ""
    if previous:
        lines.append(f"Current topic name (keep unless inaccurate or breaking the naming rules): {previous}")
    return "\n".join(lines)


def judgement_from(answer: object | None) -> Judgement:
    """Convert one Decisions answer into a judgement.

    Args:
        answer: `AnswerAnswerResourceChoice`, `AnswerAnswerResourceRefusal` or None when missing.

    Returns:
        Judgement; a refusal or a missing answer becomes `REFUSED`.
    """

    if answer is None or getattr(answer, "type", None) != "choice":
        return Judgement("REFUSED")
    probabilities = {str(entry.value): round(float(entry.probability), 6) for entry in answer.probabilities}
    return Judgement("OK", str(answer.choice), round(float(answer.confidence), 6), probabilities)


def normalize_query(text: str) -> str | None:
    """Normalize a search query the way the server normalizes scraper keywords.

    Args:
        text: Raw query.

    Returns:
        Lowercased query with whitespace collapsed, or None when it is empty or longer than 200 characters.
    """

    query = " ".join(text.split()).lower()
    return query if 1 <= len(query) <= QUERY_MAX_RUNES else None


def clean_queries(queries: Sequence[str]) -> tuple[str, ...]:
    """Normalize, deduplicate and cap the model's search queries.

    Args:
        queries: Queries as returned by the model.

    Returns:
        At most `MAX_SEARCH_QUERIES` distinct valid queries in model order.
    """

    normalized = (normalize_query(query) for query in queries)
    return tuple(dict.fromkeys(query for query in normalized if query))[:MAX_SEARCH_QUERIES]


def clean_key_points(items: Sequence[str]) -> tuple[str, ...]:
    """Trim, deduplicate case-insensitively, clip, and cap topic key points.

    Args:
        items: Raw bullet strings returned by the model.

    Returns:
        At most `MAX_KEY_POINTS` clean bullet strings.
    """

    cleaned: list[str] = []
    seen: set[str] = set()
    for raw in items:
        text = _clip(raw.lstrip("-•* ").strip(), KEY_POINT_MAX_CHARS)
        if not text:
            continue
        key = text.casefold()
        if key in seen:
            continue
        seen.add(key)
        cleaned.append(text)
        if len(cleaned) >= MAX_KEY_POINTS:
            break
    return tuple(cleaned)


def clip_text(text: str, limit: int) -> str:
    """Collapse whitespace and cut text to `limit` characters."""

    flat = " ".join(text.split())
    return flat if len(flat) <= limit else flat[: limit - 1] + "…"


def sum_usage(*usages: object | None) -> dict[str, int]:
    """Sum token usage of several calls (Decisions and Responses share the usage shape)."""

    total = {"input_tokens": 0, "cached_tokens": 0, "output_tokens": 0, "reasoning_tokens": 0}
    for usage in usages:
        if usage is None:
            continue
        total["input_tokens"] += usage.input_tokens
        total["cached_tokens"] += usage.input_tokens_details.cached_tokens
        total["output_tokens"] += usage.output_tokens
        total["reasoning_tokens"] += usage.output_tokens_details.reasoning_tokens
    return total


_clip = clip_text
_usage = sum_usage


class OpenAITopicAnalyzer:
    """Topic analyzer backed by the OpenAI Decisions and Responses APIs."""

    def __init__(self, settings: LLMSettings, client: object | None = None) -> None:
        """Wire the client.

        Args:
            settings: LLM settings.
            client: OpenAI client; built lazily from `OPENAI_API_KEY` when None.
        """

        self._settings = settings
        self._client = client
        self.identity = identity_of(settings)

    def analyze(self, topic: TopicInput) -> AnalyzerResult:
        """Score coherence, scope and domain, then write the name and summary.

        Args:
            topic: Evidence about the topic.

        Returns:
            Judgements, description and summed usage.

        Raises:
            openai.APIError: A call failed after the SDK's own retries.
        """

        client = self._get_client()
        evidence = render_evidence(topic)
        decision = client.decisions.create(model=self._settings.resolved_decision_model, input=evidence, questions=QUESTIONS)
        answers = {answer.name: answer for answer in decision.answers}
        # The naming rules differ per scope (plan v0.9.1 3.17), so the description call sees the scored scope.
        describe_input = render_describe_input(topic, evidence, judgement_from(answers.get("scope")).choice)
        # Sampling parameters are rejected unless the effort is `none`, so temperature is never sent.
        parse_kwargs = {
            "model": self._settings.resolved_response_model,
            "instructions": DESCRIBE_INSTRUCTIONS,
            "input": describe_input,
            "text_format": TopicDescription,
            "reasoning": {"effort": self._settings.reasoning_effort},
            "max_output_tokens": self._settings.max_output_tokens,
            "store": False,
        }
        if self._settings.service_tier and self._settings.response_provider == "openai":
            parse_kwargs["service_tier"] = self._settings.service_tier
        response = client.responses.parse(**parse_kwargs)
        status, name, summary, reason = self._description(response)
        queries = clean_queries(response.output_parsed.search_queries) if status == "OK" else ()
        key_points = clean_key_points(response.output_parsed.key_points) if status == "OK" else ()
        return AnalyzerResult(status, name, summary, reason, judgement_from(answers.get("coherence")),
                              judgement_from(answers.get("scope")), _usage(decision.usage, response.usage),
                              queries, key_points, judgement_from(answers.get("domain")))

    @staticmethod
    def _description(response: object) -> tuple[str, str | None, str | None, str | None]:
        """Read the parsed description, a refusal or an incomplete response."""

        for output in response.output:
            if output.type != "message":
                continue
            for item in output.content:
                if item.type == "refusal":
                    return "REFUSED", None, None, None
        if response.status == "incomplete":
            details = response.incomplete_details
            return "INCOMPLETE", None, None, details.reason if details else None
        parsed = response.output_parsed
        if parsed is None or not parsed.name.strip():
            return "INCOMPLETE", None, None, "empty_output"
        return "OK", _clip(parsed.name, NAME_MAX_CHARS), _clip(parsed.summary, SUMMARY_MAX_CHARS), None

    def _get_client(self) -> object:
        """Create the configured Decisions + Responses client on first use."""

        if self._client is None:
            from trend_processor.processing.llm_clients import build_llm_client

            self._client = build_llm_client(self._settings, max_retries=LLM_MAX_RETRIES)
        return self._client


def build_analyzer(settings: LLMSettings) -> TopicAnalyzer:
    """Choose the analyzer for the configured provider.

    Args:
        settings: LLM settings.

    Returns:
        Analyzer.

    Raises:
        ValueError: The provider is unknown.
    """

    if settings.provider in ("openai", "split"):
        return OpenAITopicAnalyzer(settings)
    raise ValueError(f"unknown LLM provider {settings.provider}")
