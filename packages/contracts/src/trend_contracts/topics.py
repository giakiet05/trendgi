"""Define Kafka topic names shared by ingestion producers and consumers."""

from trend_contracts.contracts import Source

RAW_TOPIC_BY_SOURCE = {
    Source.THREADS: "raw-threads",
    Source.TIKTOK: "raw-tiktok",
    Source.YOUTUBE: "raw-youtube",
    Source.NEWS: "raw-news",
    Source.FACEBOOK: "raw-facebook",
}
RAW_TOPICS = tuple(RAW_TOPIC_BY_SOURCE.values())
SOURCE_HEALTH_TOPIC = "source-health"
