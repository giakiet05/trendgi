"""End-to-end Kafka -> Spark -> MongoDB tests against isolated brokers (docker-compose.test.yml)."""

from __future__ import annotations

import json
import os
import sys
import unittest
from datetime import datetime, timedelta, timezone
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "unit"))

from fixtures import news_event, raw_event, transcript  # noqa: E402
from trend_processor.app import build_application  # noqa: E402
from trend_processor.config import Settings  # noqa: E402
from trend_processor.execution.models import RunInProgressError, RunKind  # noqa: E402
from trend_processor.preprocessing.compose import PREPROCESSING_VERSION  # noqa: E402
from trend_processor.preprocessing.identity import content_item_id  # noqa: E402

PARTITIONS = {"raw-threads": 1, "raw-tiktok": 1, "raw-youtube": 1, "raw-news": 2}


@unittest.skipUnless(os.getenv("PROCESSOR_INTEGRATION"), "Run via apps/processor/docker-compose.test.yml")
class PipelineIntegrationTests(unittest.TestCase):
    """Exercise ingest, replay, incremental runs, reprocess, the lock and the CLI on real infrastructure."""

    @classmethod
    def setUpClass(cls) -> None:
        """Create topics, a clean database and the wired application."""

        from confluent_kafka import Producer
        from confluent_kafka.admin import AdminClient, NewTopic

        cls.settings = Settings.from_env()
        admin = AdminClient({"bootstrap.servers": cls.settings.kafka_bootstrap_servers})
        futures = admin.create_topics([NewTopic(topic, count, 1) for topic, count in PARTITIONS.items()])
        for future in futures.values():
            try:
                future.result(timeout=30)
            except Exception as error:
                if "TOPIC_ALREADY_EXISTS" not in str(error):
                    raise
        cls.producer = Producer({"bootstrap.servers": cls.settings.kafka_bootstrap_servers, "acks": "all"})
        cls.app = build_application(cls.settings)
        cls.db = cls.app.client[cls.settings.mongo.database]
        for name in ("item_observations", "content_items", "item_documents", "processing_runs"):
            cls.db[name].delete_many({})

    @classmethod
    def tearDownClass(cls) -> None:
        """Release Spark and MongoDB resources."""

        cls.app.close()

    def send(self, topic: str, value: bytes, partition: int = 0) -> None:
        """Publish one record and wait for broker acknowledgment."""

        errors: list[object] = []
        self.producer.produce(topic, value=value, partition=partition, on_delivery=lambda err, _msg: errors.append(err))
        self.producer.flush(30)
        self.assertEqual(errors, [None])

    def ingest(self) -> dict:
        """Create and execute one ingest run."""

        run_id = self.app.service.create_run(RunKind.INGEST, version=PREPROCESSING_VERSION)
        return self.app.service.execute(run_id)

    def test_pipeline_end_to_end(self) -> None:
        """Run the full scenario in order; later stages depend on earlier state."""

        content = raw_event()["content"]
        video_old = raw_event(external_id="vid-1", collected_at="2026-11-10T10:00:00Z",
                              content={**content, "transcript": transcript()})
        video_new = raw_event(external_id="vid-1", collected_at="2026-11-10T11:00:00Z",
                              content={**content, "transcript": transcript("FAILED")},
                              metrics={**raw_event()["metrics"], "views": 300000})
        news_b = news_event(external_id="https://vnexpress.net/b", url="https://vnexpress.net/b",
                            collected_at="2026-11-10T10:30:00Z")
        news_c = news_event(external_id="https://vnexpress.net/c", url="https://vnexpress.net/c",
                            collected_at="2026-11-10T10:40:00Z")
        broken_contract = raw_event(source="threads", external_id="t-1", content_type="post",
                                    url="https://www.threads.net/@a/post/t-1")
        del broken_contract["discovery"]

        self.send("raw-youtube", json.dumps(video_old).encode())
        self.send("raw-youtube", json.dumps(video_new).encode())
        self.send("raw-news", json.dumps(news_b).encode(), partition=0)
        self.send("raw-news", json.dumps(news_c).encode(), partition=1)
        self.send("raw-news", json.dumps(news_b).encode(), partition=0)  # producer retry: same event_id
        self.send("raw-tiktok", b"{broken json")
        self.send("raw-threads", json.dumps(broken_contract).encode())
        self.send("raw-youtube", json.dumps(news_event(external_id="misrouted")).encode())

        # Stage 1: first ingest stores valid observations, counts replays and rejections.
        run1 = self.ingest()
        self.assertEqual(run1["status"], "COMPLETED")
        ingest = run1["counts"]["INGEST"]
        self.assertEqual((ingest["records_read"], ingest["accepted"], ingest["replayed"]), (8, 4, 1))
        self.assertEqual((ingest["rejected_INVALID_JSON"], ingest["rejected_INVALID_CONTRACT"],
                          ingest["rejected_TOPIC_SOURCE_MISMATCH"]), (1, 1, 1))
        self.assertEqual(ingest["items_written"], 3)
        build = run1["counts"]["BUILD_DOCUMENTS"]
        self.assertEqual((build["items_selected"], build["documents_written"], build["transcript_borrowed"]), (3, 3, 1))
        self.assertEqual(self.db.item_observations.count_documents({}), 4)
        self.assertEqual(self.db.content_items.count_documents({}), 3)
        self.assertEqual(self.db.item_documents.count_documents({}), 3)

        video_id = content_item_id("youtube", "vid-1")
        item = self.db.content_items.find_one({"_id": video_id})
        self.assertEqual((item["observation_count"], item["latest_observation_id"]), (2, video_new["event_id"]))
        self.assertIsNone(item["topic_membership"])
        stored = self.db.item_observations.find_one({"_id": video_new["event_id"]})
        self.assertEqual(stored["metrics"]["views"], 300000)
        self.assertEqual(stored["content"]["transcript"]["status"], "FAILED")
        document = self.db.item_documents.find_one({"content_item_id": video_id})
        self.assertIn("Giá vàng hôm nay giảm mạnh.", document["analysis_text"])
        self.assertIn({"part": "transcript", "observation_id": video_old["event_id"]}, document["text_parts"])
        sealed = {(r["topic"], r["partition"]): (r["start_offset"], r["end_offset"]) for r in run1["input"]["offsets"]}
        self.assertEqual(sealed[("raw-news", 0)], (0, 2))
        self.assertEqual(sealed[("raw-youtube", 0)], (0, 3))

        # Stage 2: nothing new -> empty ranges, nothing rewritten.
        run2 = self.ingest()
        self.assertEqual(run2["counts"]["INGEST"]["records_read"], 0)
        self.assertEqual(run2["counts"]["BUILD_DOCUMENTS"]["items_selected"], 0)
        self.assertTrue(all(r["start_offset"] == r["end_offset"] for r in run2["input"]["offsets"]))

        # Stage 3: incremental run rebuilds only the touched item.
        news_b2 = news_event(external_id="https://vnexpress.net/b", url="https://vnexpress.net/b",
                             collected_at="2026-11-10T12:00:00Z")
        news_b2["content"] = {**news_b2["content"], "title": "Bão số 9 suy yếu"}
        self.send("raw-news", json.dumps(news_b2).encode(), partition=0)
        run3 = self.ingest()
        self.assertEqual(run3["counts"]["INGEST"]["accepted"], 1)
        self.assertEqual(run3["counts"]["BUILD_DOCUMENTS"]["items_selected"], 1)
        news_doc = self.db.item_documents.find_one({"content_item_id": content_item_id("news", "https://vnexpress.net/b")})
        self.assertEqual(news_doc["built_by_run_id"], run3["_id"])
        self.assertTrue(news_doc["analysis_text"].startswith("Bão số 9 suy yếu"))
        self.assertEqual(self.db.item_documents.find_one({"content_item_id": video_id})["built_by_run_id"], run1["_id"])

        # Stage 4: the lock rejects a concurrent run.
        pending = self.app.service.create_run(RunKind.INGEST, version=PREPROCESSING_VERSION)
        with self.assertRaises(RunInProgressError):
            self.app.service.create_run(RunKind.INGEST, version=PREPROCESSING_VERSION)
        self.app.service.execute(pending)

        # Stage 5: reprocess rebuilds the window from MongoDB without new documents.
        now = datetime.now(timezone.utc)
        reprocess_id = self.app.service.create_run(RunKind.REPROCESS, version=PREPROCESSING_VERSION, criteria={
            "sources": None, "last_seen_from": now - timedelta(days=365), "last_seen_until": now + timedelta(days=1)})
        reprocess = self.app.service.execute(reprocess_id)
        self.assertEqual(reprocess["counts"]["BUILD_DOCUMENTS"]["documents_written"], 3)
        self.assertEqual(self.db.item_documents.count_documents({}), 3)
        self.assertEqual(self.db.item_observations.count_documents({}), 5)

        # Stage 6: the CLI performs an ingest run end to end and exits cleanly.
        from trend_processor.__main__ import main

        self.assertEqual(main(["ingest"]), 0)
        self.assertEqual(self.db.processing_runs.count_documents({"status": "COMPLETED"}), 6)
