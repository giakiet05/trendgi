"""Define shared payload contracts for the ingestion pipeline."""

from enum import StrEnum
from typing import NotRequired, TypedDict

RAW_POST_SCHEMA_VERSION = 2
SOURCE_HEALTH_SCHEMA_VERSION = 1


class Source(StrEnum):
    """Identify the external platform that produced an observation."""

    THREADS = "threads"
    TIKTOK = "tiktok"
    YOUTUBE = "youtube"
    NEWS = "news"
    FACEBOOK = "facebook"


class ContentType(StrEnum):
    """Classify the source content represented by a raw observation."""

    VIDEO = "video"
    POST = "post"
    QUOTE = "quote"
    REPOST = "repost"
    ARTICLE = "article"


class MetricMethod(StrEnum):
    """Identify how engagement metrics were observed."""

    OFFICIAL_API = "official_api"
    PUBLIC_WEB = "public_web"
    AUTHENTICATED_WEB = "authenticated_web"


class DiscoveryMethod(StrEnum):
    """Identify how the scraper discovered a source item."""

    TARGET_ACCOUNT = "target_account"
    KEYWORD_SEARCH = "keyword_search"
    HASHTAG_SEARCH = "hashtag_search"
    RSS = "rss"
    PUBLIC_PROFILE_WEB = "public_profile_web"
    AUTHENTICATED_PROFILE_WEB = "authenticated_profile_web"


class DiscoveryScope(StrEnum):
    """Identify whether discovery used configured seeds or expansion."""

    SEED = "seed"
    EXPANDED = "expanded"


class HealthStatus(StrEnum):
    """Describe the observed ability of a scraper to collect its source."""

    HEALTHY = "HEALTHY"
    DEGRADED = "DEGRADED"
    DOWN = "DOWN"


class MediaStorage(TypedDict):
    """Identify immutable image bytes independently of their storage endpoint."""

    bucket: str
    object_key: str
    sha256: str
    mime_type: str
    size_bytes: int
    stored_at: str


class MediaReference(TypedDict):
    """Link one observed image position to its source and archival outcome."""

    role: str
    position: int
    original_url: str
    status: str
    storage: MediaStorage | None
    error_code: str | None


class Transcript(TypedDict):
    """Record optional existing subtitles independently of original post text."""

    status: str
    language: str | None
    is_generated: bool | None
    provenance: str | None
    observed_at: str
    text: str | None
    error_code: str | None


class CommentItem(TypedDict):
    """Hold one anonymized comment sampled from a post (plan v0.9.8 3.4)."""

    external_id: str
    text: str
    likes: int | None
    published_at: str | None
    author_hash: str | None
    is_reply: bool


class CommentSample(TypedDict):
    """Record optional top comments sampled for one post without storing author identities."""

    status: str
    observed_at: str
    order: str | None
    items: list[CommentItem]
    error_code: str | None


class Content(TypedDict):
    """Hold source text and optional media fields; null means unobserved."""

    title: str | None
    text: str | None
    tags: list[str] | None
    language: str | None
    thumbnail_url: str | None
    duration_seconds: int | None
    media: list[MediaReference] | None
    media_completeness: str
    transcript: NotRequired[Transcript]
    comments: NotRequired[CommentSample]


class Author(TypedDict):
    """Hold observed author identity and profile attributes."""

    external_id: str | None
    username: str | None
    display_name: str | None
    followers: int | None
    verified: bool | None


class MetricsSnapshot(TypedDict):
    """Hold one observed metric snapshot without inventing missing counters."""

    observed_at: str
    method: MetricMethod
    views: int | None
    likes: int | None
    comments: int | None
    shares: int | None
    reposts: int | None
    quotes: int | None
    saves: int | None


class Discovery(TypedDict):
    """Record how an item was found and whether the search was expanded."""

    method: DiscoveryMethod
    scope: DiscoveryScope
    target: str | None
    query: str | None


class RawPostEvent(TypedDict):
    """Represent one source item observation sent to a raw Kafka topic."""

    schema_version: int
    event_id: str
    source: Source
    external_id: str
    content_type: ContentType
    url: str
    published_at: str | None
    collected_at: str
    content: Content
    author: Author
    metrics: MetricsSnapshot | None
    discovery: Discovery
    source_specific: dict[str, object]


class SourceHealthEvent(TypedDict):
    """Represent one observed poll outcome on the source-health topic."""

    schema_version: int
    event_id: str
    source: Source
    observed_at: str
    status: HealthStatus
    last_success_at: NotRequired[str]
