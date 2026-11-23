"""Kafka read-point offsets against the isolated broker of docker-compose.test.yml (v0.4 round 4)."""

from __future__ import annotations

import os
import unittest
from datetime import datetime, timedelta, timezone

from trend_processor.config import Settings
from trend_processor.storage.kafka_offsets import KafkaWatermarks

TOPIC = "offsets-it"
BASE = datetime(2026, 11, 1, tzinfo=timezone.utc)


@unittest.skipUnless(os.getenv("PROCESSOR_INTEGRATION"), "Run via apps/processor/docker-compose.test.yml")
class KafkaOffsetsIntegrationTests(unittest.TestCase):
    """Times map to the first offset at or after them; positions map to the watermarks."""

    @classmethod
    def setUpClass(cls) -> None:
        """Create a one-partition topic holding three records one hour apart."""

        from confluent_kafka import Producer
        from confluent_kafka.admin import AdminClient, NewTopic

        bootstrap = Settings.from_env().kafka_bootstrap_servers
        # Keep the admin client referenced until the futures resolve, or its handle is destroyed first.
        admin = AdminClient({"bootstrap.servers": bootstrap})
        for future in admin.create_topics([NewTopic(TOPIC, 1, 1)]).values():
            try:
                future.result(timeout=30)
            except Exception as error:
                if "TOPIC_ALREADY_EXISTS" not in str(error):
                    raise
        producer = Producer({"bootstrap.servers": bootstrap, "acks": "all"})
        for hour in range(3):
            producer.produce(TOPIC, value=b"{}", partition=0, timestamp=int((BASE + timedelta(hours=hour)).timestamp() * 1000))
        producer.flush(30)
        cls.kafka = KafkaWatermarks(bootstrap)

    def test_offsets_at(self) -> None:
        """earliest/latest are the watermarks; a time picks the first record at or after it, or the high watermark."""

        key = (TOPIC, 0)
        low, high = self.kafka.watermarks((TOPIC,))[key]
        self.assertEqual(high - low, 3)
        self.assertEqual(self.kafka.offsets_at((TOPIC,), "earliest")[key], low)
        self.assertEqual(self.kafka.offsets_at((TOPIC,), "latest")[key], high)
        self.assertEqual(self.kafka.offsets_at((TOPIC,), BASE + timedelta(minutes=30))[key], low + 1)
        self.assertEqual(self.kafka.offsets_at((TOPIC,), BASE - timedelta(days=1))[key], low)
        self.assertEqual(self.kafka.offsets_at((TOPIC,), BASE + timedelta(days=1))[key], high)
        with self.assertRaises(ValueError):
            self.kafka.offsets_at((TOPIC,), datetime(2026, 11, 1))


if __name__ == "__main__":
    unittest.main()
