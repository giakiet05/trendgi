"""Read Kafka partition watermarks for sealing ingest input, and offsets at a point in time for read-point resets."""

from __future__ import annotations

from datetime import datetime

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

    def offsets_at(self, topics: tuple[str, ...], target: datetime | str) -> dict[tuple[str, int], int]:
        """Return, per partition, the offset a read point set to `target` starts at.

        Args:
            topics: Topics to inspect.
            target: "earliest" (low watermark), "latest" (high watermark) or an aware time: the first offset whose
                Kafka timestamp is at or after it, or the high watermark when no event is that recent.

        Returns:
            Offset keyed by `(topic, partition)`.

        Raises:
            ValueError: `target` is a naive time or an unknown position.
            RuntimeError: A topic is missing or reports a metadata error.
            confluent_kafka.KafkaException: The broker could not be queried.
        """

        if isinstance(target, str) and target not in ("earliest", "latest"):
            raise ValueError(f"unknown read position {target}")
        if isinstance(target, datetime) and target.tzinfo is None:
            raise ValueError("read point time must carry a time zone")
        marks = self.watermarks(topics)
        if target == "earliest":
            return {key: low for key, (low, _) in marks.items()}
        if target == "latest":
            return {key: high for key, (_, high) in marks.items()}
        millis = int(target.timestamp() * 1000)
        consumer = Consumer({"bootstrap.servers": self._bootstrap, "group.id": "trend-processor-watermarks",
                             "enable.auto.commit": False})
        try:
            found = consumer.offsets_for_times([TopicPartition(topic, partition, millis) for topic, partition in sorted(marks)],
                                               timeout=self._timeout)
        finally:
            consumer.close()
        return resolve_offsets(marks, {(item.topic, item.partition): item.offset for item in found})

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


def resolve_offsets(marks: dict[tuple[str, int], tuple[int, int]], found: dict[tuple[str, int], int]) -> dict[tuple[str, int], int]:
    """Clamp `offsets_for_times` answers into each partition's retained range.

    Kafka answers -1 when no event is at or after the time; the read point is then the high watermark.

    Args:
        marks: `(low, high)` per partition.
        found: Offset per partition answered by Kafka.

    Returns:
        Offset per partition within `[low, high]`.
    """

    result = {}
    for key, (low, high) in marks.items():
        offset = found.get(key, -1)
        result[key] = high if offset < 0 else min(max(offset, low), high)
    return result
