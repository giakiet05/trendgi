"""End-to-end Kafka -> worker HTTP -> Spark -> MongoDB tests against isolated brokers (docker-compose.test.yml)."""

from __future__ import annotations

import json
import os
import sys
import unittest
from datetime import datetime, timedelta, timezone
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "unit"))

from uuid import uuid7  # noqa: E402

from fixtures import news_event, raw_event, transcript  # noqa: E402
from harness import WorkerHarness, ingest_input  # noqa: E402
from pymongo import MongoClient  # noqa: E402
from trend_processor.preprocessing.compose import PREPROCESSING_VERSION  # noqa: E402
from trend_processor.preprocessing.identity import content_item_id  # noqa: E402

PARTITIONS = {"raw-threads": 1, "raw-tiktok": 1, "raw-youtube": 1, "raw-news": 2, "raw-facebook": 1}


@unittest.skipUnless(os.getenv("PROCESSOR_INTEGRATION"), "Run via apps/processor/docker-compose.test.yml")
class PipelineIntegrationTests(unittest.TestCase):
    """Exercise ingest, dropped posts, replay, incremental runs, reprocess and worker exclusivity over HTTP."""

    @classmethod
    def setUpClass(cls) -> None:
        """Create topics, a clean database and a running worker."""

        from confluent_kafka import Producer
        from confluent_kafka.admin import AdminClient, NewTopic

        cls.worker = WorkerHarness("processor_integration")
        cls.settings = cls.worker.settings
        admin = AdminClient({"bootstrap.servers": cls.settings.kafka_bootstrap_servers})
        futures = admin.create_topics([NewTopic(topic, count, 1) for topic, count in PARTITIONS.items()])
        for future in futures.values():
            try:
                future.result(timeout=30)
            except Exception as error:
                if "TOPIC_ALREADY_EXISTS" not in str(error):
                    raise
        cls.producer = Producer({"bootstrap.servers": cls.settings.kafka_bootstrap_servers, "acks": "all"})
        cls.client = MongoClient(cls.settings.mongo.uri, tz_aware=True)
        cls.db = cls.client[cls.settings.mongo.database]
        for name in ("item_observations", "content_items", "item_documents"):
            cls.db[name].delete_many({})

    @classmethod
    def tearDownClass(cls) -> None:
        """Stop the worker and close MongoDB."""

        cls.worker.close()
        cls.client.close()

    def send(self, topic: str, value: bytes, partition: int = 0) -> None:
        """Publish one record and wait for broker acknowledgment."""

        errors: list[object] = []
        self.producer.produce(topic, value=value, partition=partition, on_delivery=lambda err, _msg: errors.append(err))
        self.producer.flush(30)
        self.assertEqual(errors, [None])

    def test_pipeline_end_to_end(self) -> None:
        """Run the full scenario in order; later stages depend on earlier state."""

        content = raw_event()["content"]
        video_old = raw_event(external_id="vid-1", published_at="2026-11-10T09:00:00Z", collected_at="2026-11-10T10:00:00Z",
                              content={**content, "transcript": transcript()})
        video_new = raw_event(external_id="vid-1", published_at="2026-11-10T09:00:00Z", collected_at="2026-11-10T11:00:00Z",
                              content={**content, "transcript": transcript("FAILED")},
                              metrics={**raw_event()["metrics"], "views": 300000})
        news_b = news_event(external_id="https://vnexpress.net/b", url="https://vnexpress.net/b",
                            published_at="2026-11-10T09:00:00Z", collected_at="2026-11-10T10:30:00Z")
        news_c = news_event(external_id="https://vnexpress.net/c", url="https://vnexpress.net/c",
                            published_at="2026-11-10T09:00:00Z", collected_at="2026-11-10T10:40:00Z")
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

        # Well-formed posts that are not worth storing: too old, without a publish time, and a reply.
        self.send("raw-news", json.dumps(news_event(external_id="old", published_at="2026-11-03T09:59:00Z", collected_at="2026-11-10T10:00:00Z")).encode())
        self.send("raw-news", json.dumps(news_event(external_id="undated", published_at=None, collected_at="2026-11-10T10:00:00Z")).encode())

        # Stage 1: first ingest stores valid observations, counts replays and rejections.
        run1, sealed1, counts = self.worker.ingest_pipeline([])
        ingest = counts["STORE_OBSERVATIONS"]
        self.assertEqual((ingest["records_read"], ingest["accepted"], ingest["replayed"]), (10, 4, 1))
        self.assertEqual((ingest["skipped"], ingest["skipped_too_old_news"], ingest["skipped_missing_time_news"]), (2, 1, 1))
        self.assertEqual((ingest["rejected_INVALID_JSON"], ingest["rejected_INVALID_CONTRACT"],
                          ingest["rejected_TOPIC_SOURCE_MISMATCH"]), (1, 1, 1))
        self.assertEqual(ingest["items_written"], 3)
        build = counts["BUILD_DOCUMENTS"]
        self.assertEqual((build["items_selected"], build["documents_written"], build["transcript_borrowed"]), (3, 3, 1))
        self.assertEqual(self.db.item_observations.count_documents({}), 4)
        self.assertEqual(self.db.content_items.count_documents({}), 3)
        self.assertEqual(self.db.item_documents.count_documents({}), 3)
        self.assertEqual(self.db.item_observations.count_documents({"ingest_run_id": run1}), 4)

        video_id = content_item_id("youtube", "vid-1")
        item = self.db.content_items.find_one({"_id": video_id})
        self.assertEqual((item["observation_count"], item["latest_observation_id"]), (2, video_new["event_id"]))
        stored = self.db.item_observations.find_one({"_id": video_new["event_id"]})
        self.assertEqual(stored["metrics"]["views"], 300000)
        self.assertEqual(stored["content"]["transcript"]["status"], "FAILED")
        document = self.db.item_documents.find_one({"content_item_id": video_id})
        self.assertIn("Giá vàng hôm nay giảm mạnh.", document["analysis_text"])
        self.assertEqual(document["parts"]["sources"]["transcript"], video_old["event_id"])
        self.assertNotIn("flags", document)
        sealed = {(r["topic"], r["partition"]): (r["start_offset"], r["end_offset"]) for r in sealed1}
        self.assertEqual(sealed[("raw-news", 0)], (0, 4))
        self.assertEqual(sealed[("raw-youtube", 0)], (0, 3))

        # Stage 2: nothing new -> empty ranges, nothing rewritten.
        _run2, sealed2, counts2 = self.worker.ingest_pipeline(sealed1)
        self.assertEqual(counts2["STORE_OBSERVATIONS"]["records_read"], 0)
        self.assertEqual(counts2["BUILD_DOCUMENTS"]["items_selected"], 0)
        self.assertTrue(all(r["start_offset"] == r["end_offset"] for r in sealed2))

        # Stage 3: incremental run rebuilds only the touched item.
        news_b2 = news_event(external_id="https://vnexpress.net/b", url="https://vnexpress.net/b",
                             published_at="2026-11-10T09:00:00Z", collected_at="2026-11-10T12:00:00Z")
        news_b2["content"] = {**news_b2["content"], "title": "Bão số 9 suy yếu"}
        self.send("raw-news", json.dumps(news_b2).encode(), partition=0)
        run3, sealed3, counts3 = self.worker.ingest_pipeline(sealed2)
        self.assertEqual(counts3["STORE_OBSERVATIONS"]["accepted"], 1)
        self.assertEqual(counts3["BUILD_DOCUMENTS"]["items_selected"], 1)
        news_doc = self.db.item_documents.find_one({"content_item_id": content_item_id("news", "https://vnexpress.net/b")})
        self.assertEqual(news_doc["built_by_run_id"], run3)
        self.assertTrue(news_doc["analysis_text"].startswith("Bão số 9 suy yếu"))
        self.assertEqual(self.db.item_documents.find_one({"content_item_id": video_id})["built_by_run_id"], run1)

        # Stage 4: one job at a time; identical resubmission replays instead of rerunning.
        run4 = str(uuid7())
        status, first = self.worker.submit(run4, "STORE_OBSERVATIONS", ingest_input("STORE_OBSERVATIONS", sealed1))
        self.assertEqual(status, 202)
        busy_status, busy = self.worker.submit(run4, "BUILD_DOCUMENTS", {"kind": "INGEST", "offsets": sealed1})
        self.assertEqual((busy_status, busy["error"]["code"]), (409, "WORKER_BUSY"))
        replay_status, replay = self.worker.submit(run4, "STORE_OBSERVATIONS", ingest_input("STORE_OBSERVATIONS", sealed1), job_id=first["job_id"])
        self.assertEqual((replay_status, replay["job_id"]), (200, first["job_id"]))
        rerun = self.worker.wait(first["job_id"])
        self.assertEqual((rerun["state"], rerun["result"]["counts"]["accepted"], rerun["result"]["counts"]["replayed"]), ("COMPLETED", 0, 5))

        # Stage 5: reprocess rebuilds the window from MongoDB without new documents.
        now = datetime.now(timezone.utc)
        criteria = {"sources": None, "last_seen_from": (now - timedelta(days=365)).isoformat(), "last_seen_until": (now + timedelta(days=1)).isoformat()}
        run5 = str(uuid7())
        seal = self.worker.run(run5, "SEAL_INPUT", {"kind": "REPROCESS", "criteria": criteria})
        self.assertEqual(seal["state"], "COMPLETED")
        self.assertEqual(seal["result"]["output"]["criteria"]["sources"], None)
        build = self.worker.run(run5, "BUILD_DOCUMENTS", {"kind": "REPROCESS", "criteria": criteria})
        # Nothing changed since the last build, so nothing is written again.
        self.assertEqual((build["state"], build["result"]["counts"]["items_selected"], build["result"]["counts"]["documents_written"],
                          build["result"]["preprocessing_version"]), ("COMPLETED", 3, 0, PREPROCESSING_VERSION))
        self.assertEqual(self.db.item_documents.count_documents({}), 3)
        self.assertEqual(self.db.item_observations.count_documents({}), 5)
