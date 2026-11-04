"""Expose the shared ingestion contracts used by producers and consumers."""

from trend_contracts.contracts import (
    Author,
    Content,
    ContentType,
    Discovery,
    DiscoveryMethod,
    DiscoveryScope,
    HealthStatus,
    MetricMethod,
    MetricsSnapshot,
    MediaReference,
    MediaStorage,
    RAW_POST_SCHEMA_VERSION,
    RawPostEvent,
    Source,
    SOURCE_HEALTH_SCHEMA_VERSION,
    SourceHealthEvent,
)
from trend_contracts.topics import RAW_TOPIC_BY_SOURCE, RAW_TOPICS, SOURCE_HEALTH_TOPIC

__all__ = [
    "Author",
    "Content",
    "ContentType",
    "Discovery",
    "DiscoveryMethod",
    "DiscoveryScope",
    "HealthStatus",
    "MetricMethod",
    "MetricsSnapshot",
    "MediaReference",
    "MediaStorage",
    "RAW_POST_SCHEMA_VERSION",
    "RAW_TOPIC_BY_SOURCE",
    "RAW_TOPICS",
    "RawPostEvent",
    "Source",
    "SOURCE_HEALTH_SCHEMA_VERSION",
    "SOURCE_HEALTH_TOPIC",
    "SourceHealthEvent",
]
