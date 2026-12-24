"""All twelve steps in order: Kafka to MongoDB over the worker's HTTP API, then topics and trends on the same data."""

from __future__ import annotations

import json
import os
import sys
import unittest
from dataclasses import replace
from datetime import datetime, timezone
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "unit"))

from fixtures import raw_event  # noqa: E402
from harness import WorkerHarness, ingest_input  # noqa: E402
from scenario import Scenario  # noqa: E402

NOW = datetime(2026, 12, 1, 5, tzinfo=timezone.utc)
DATABASE = "processor_twelve_steps_it"


@unittest.skipUnless(os.getenv("PROCESSOR_INTEGRATION"), "Run via apps/processor/docker-compose.test.yml")
class TwelveStepsTests(unittest.TestCase):
    """One INGEST run from raw events to an open trend."""

    def test_ingest_run(self) -> None:
        """45 crawled posts of one story end as one topic with one trend, and the crawl times travel with the run."""

        from confluent_kafka import Producer
        from confluent_kafka.admin import AdminClient, NewTopic

        world = Scenario(DATABASE)
        self.addCleanup(world.close)
        admin = AdminClient({"bootstrap.servers": world.settings.kafka_bootstrap_servers})
        for future in admin.create_topics([NewTopic(f"raw-{source}", 1, 1) for source in ("threads", "tiktok", "youtube", "facebook")]
                                          + [NewTopic("raw-news", 2, 1)]).values():
            try:
                future.result(timeout=30)
            except Exception as error:
                if "TOPIC_ALREADY_EXISTS" not in str(error):
                    raise
        producer = Producer({"bootstrap.servers": world.settings.kafka_bootstrap_servers, "acks": "all"})
        worker = WorkerHarness(DATABASE)
        self.addCleanup(worker.close)
        # Skip what other test classes published before.
        before = worker.run("11111111-1111-4111-8111-111111111111", "SEAL_INPUT", {"kind": "INGEST", "previous_offsets": []})["result"]["output"]["offsets"]
        for index in range(45):
            source = ("youtube", "tiktok", "threads")[index % 3]
            event = raw_event(source=source, external_id=f"twelve-{index}", url=f"https://example.com/{index}", published_at="2026-12-01T01:00:00Z",
                              collected_at="2026-12-01T02:00:00Z",
                              content={**raw_event()["content"], "title": None, "tags": None, "text": f"vang đây là bài đăng số {index} kể về giá vàng hôm nay tăng"},
                              author={**raw_event()["author"], "external_id": f"kenh-{index % 12}", "username": f"kenh-{index % 12}"})
            producer.produce(f"raw-{source}", value=json.dumps(event).encode(), partition=0)
        producer.flush(30)

        run_id = "22222222-2222-4222-8222-222222222222"
        health = {source: "2026-12-01T02:00:00Z" for source in ("threads", "tiktok", "youtube")}
        sealed = worker.run(run_id, "SEAL_INPUT", {"kind": "INGEST", "previous_offsets": before, "source_last_success": health})["result"]["output"]
        self.assertEqual(sealed["source_last_success"], health)
        for step in ("STORE_OBSERVATIONS", "EXTRACT_OCR", "BUILD_DOCUMENTS"):
            snapshot = worker.run(run_id, step, ingest_input(step, sealed["offsets"]))
            self.assertEqual(snapshot["state"], "COMPLETED", snapshot)
        self.assertEqual(snapshot["result"]["counts"]["documents_written"], 45)

        world.settings = replace(world.settings, mongo=replace(world.settings.mongo, database=DATABASE))
        outcome = world.run(NOW, run_id=run_id, last_success={source: NOW for source in health})
        self.assertEqual(list(outcome.steps), ["SELECT_DOCUMENTS", "EMBED_DOCUMENTS", "FILTER_OFF_QUERY", "CLUSTER_DOCUMENTS", "MATCH_TOPICS",
                                               "REVIEW_TOPICS", "ANALYZE_TOPICS", "DETECT_TRENDS", "UPDATE_TRENDS"])
        topic = world.topic("vang")
        trend = world.trends(topic["_id"])[0]
        self.assertEqual((topic["size"], topic["matter"], trend["status"], trend["posts_24h"], trend["channels_24h"], len(trend["sources_24h"])),
                         (45, "Chuyện vang", "EMERGING", 45, 12, 3))


if __name__ == "__main__":
    unittest.main()
