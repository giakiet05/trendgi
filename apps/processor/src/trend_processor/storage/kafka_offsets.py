"""Read Kafka partition watermarks for sealing ingest input."""

from __future__ import annotations

from confluent_kafka import Consumer, TopicPartition


class KafkaWatermarks:
    """Query low/high watermarks without joining a consumer group or committing offsets."""

    def __init__(self, bootstrap_servers: str, timeout_seconds: float = 10.0) -> None:
        """Configure the broker connection.

        Args:
            bootstrap_servers: Kafka bootstrap list.
            timeout_seconds: Metadata and watermark request timeout.
        """

        self._bootstrap = bootstrap_servers
        self._timeout = timeout_seconds

    def watermarks(self, topics: tuple[str, ...]) -> dict[tuple[str, int], tuple[int, int]]:
        """Return `(low, high)` watermarks of every partition of the given topics.

        Args:
            topics: Topics to inspect.

        Returns:
            Watermarks keyed by `(topic, partition)`.

        Raises:
            RuntimeError: A topic is missing or reports a metadata error.
            confluent_kafka.KafkaException: The broker could not be queried.
        """

        # group.id is required by the client but no group operation or commit is performed.
        consumer = Consumer({"bootstrap.servers": self._bootstrap, "group.id": "trend-processor-watermarks",
                             "enable.auto.commit": False})
        try:
            metadata = consumer.list_topics(timeout=self._timeout)
            result: dict[tuple[str, int], tuple[int, int]] = {}
            for topic in topics:
                topic_metadata = metadata.topics.get(topic)
                if topic_metadata is None or topic_metadata.error is not None:
                    raise RuntimeError(f"Kafka topic {topic} is unavailable")
                for partition in sorted(topic_metadata.partitions):
                    low, high = consumer.get_watermark_offsets(
                        TopicPartition(topic, partition), timeout=self._timeout, cached=False)
                    result[(topic, partition)] = (low, high)
            return result
        finally:
            consumer.close()

    def ping(self) -> None:
        """Fetch cluster metadata once to prove the broker is reachable.

        Raises:
            confluent_kafka.KafkaException: The broker could not be reached in time.
        """

        consumer = Consumer({"bootstrap.servers": self._bootstrap, "group.id": "trend-processor-watermarks",
                             "enable.auto.commit": False})
        try:
            consumer.list_topics(timeout=self._timeout)
        finally:
            consumer.close()
