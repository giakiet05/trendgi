"""BUILD_DOCUMENTS against a real MongoDB: how much channel history it reads, and what a lost connection does."""

from __future__ import annotations

import contextlib
import os
import socket
import threading
import unittest
from collections.abc import Callable
from dataclasses import replace
from datetime import datetime, timedelta, timezone
from urllib.parse import urlsplit

from trend_processor.config import Settings
from trend_processor.preprocessing.identity import content_item_id
from trend_processor.spark import SparkProvider
from trend_processor.steps.base import StepContext, StepError
from trend_processor.steps.build_documents import BuildDocumentsStep
from trend_processor.steps.mongo_wait import MONGO_UNAVAILABLE
from trend_processor.storage.mongo import (
    DOCUMENTS,
    ITEMS,
    OBSERVATIONS,
    connect,
    ensure_indexes,
)
from trend_processor.storage.observations import _newest_posts, channel_signatures
from trend_processor.worker.schemas import JobInput

START = datetime(2026, 11, 10, tzinfo=timezone.utc)


class Gate:
    """TCP forwarder to MongoDB that can be closed and opened, like a server that restarts."""

    def __init__(self, uri: str) -> None:
        """Listen on a local port and forward to the server of `uri`."""

        parts = urlsplit(uri)
        self._server = (parts.hostname, parts.port or 27017)
        self._listener = socket.create_server(("127.0.0.1", 0))
        self.uri = f"mongodb://127.0.0.1:{self._listener.getsockname()[1]}/?directConnection=true"
        self._open, self._sockets = threading.Event(), []
        self._open.set()
        threading.Thread(target=self._accept, daemon=True).start()

    def close(self) -> None:
        """Drop every connection and refuse new ones."""

        self._open.clear()
        for connection in self._sockets:
            with contextlib.suppress(OSError):
                connection.shutdown(socket.SHUT_RDWR)
        self._sockets = []

    def open(self) -> None:
        """Forward connections again."""

        self._open.set()

    def _accept(self) -> None:
        """Pair each client with a server connection, or hang up while closed."""

        while True:
            client, _ = self._listener.accept()
            if not self._open.is_set():
                client.close()
                continue
            server = socket.create_connection(self._server)
            self._sockets += [client, server]
            for source, target in ((client, server), (server, client)):
                threading.Thread(target=self._copy, args=(source, target), daemon=True).start()

    @staticmethod
    def _copy(source: socket.socket, target: socket.socket) -> None:
        """Copy bytes until either side closes."""

        with contextlib.suppress(OSError):
            while data := source.recv(65536):
                target.sendall(data)
        for connection in (source, target):
            with contextlib.suppress(OSError):
                connection.shutdown(socket.SHUT_RDWR)


@unittest.skipUnless(os.environ.get("PROCESSOR_INTEGRATION") == "1", "needs MongoDB from docker-compose.test.yml")
class BuildDocumentsIntegrationTests(unittest.TestCase):
    """Channel history and outages."""

    def setUp(self) -> None:
        """Start from an empty database."""

        settings = Settings.from_env()
        self.settings = replace(settings, mongo=replace(settings.mongo, database="processor_build_it", timeout_ms=1000))
        self.client = connect(self.settings.mongo)
        self.client.drop_database("processor_build_it")
        self.db = self.client["processor_build_it"]
        ensure_indexes(self.db)
        self.addCleanup(self.client.close)
        self.addCleanup(lambda: self.client.drop_database("processor_build_it"))

    def post(self, number: int, hashtag: str, *, crawls: int = 1, source: str = "tiktok", author: dict | None = None) -> str:
        """Store one post of a channel, crawled `crawls` times; a higher number is newer."""

        external = f"p{number}"
        item = content_item_id(source, external)
        at = START + timedelta(hours=number)
        for crawl in range(crawls):
            self.db[OBSERVATIONS].insert_one({
                "_id": f"{source}-{external}-{crawl}", "event_id": f"{source}-{external}-{crawl}", "content_item_id": item, "source": source, "external_id": external,
                "collected_at": (at + timedelta(minutes=crawl)).strftime("%Y-%m-%dT%H:%M:%SZ"), "published_at": at.strftime("%Y-%m-%dT%H:%M:%SZ"),
                "author": author or {"external_id": "kenh", "username": "kenh"}, "kafka": {"topic": f"raw-{source}", "partition": 0, "offset": number * 100 + crawl},
                "content": {"title": None, "text": f"bài đăng số {number} kể chuyện trong ngày của tụi mình ở quê {hashtag}", "tags": [], "media": []}})
        self.db[ITEMS].update_one({"_id": item}, {"$set": {"source": source, "external_id": external, "last_seen_at": at}}, upsert=True)
        return item

    def test_only_the_newest_posts_decide_a_signature(self) -> None:
        """An abandoned hashtag no longer counts, and a post crawled many times counts once."""

        for number in range(10):
            self.post(number, "#cu")
        newest = [self.post(number, "#moi" if number < 15 else "#le", crawls=1 if number < 15 else 8) for number in range(10, 16)]
        observations = self.db[OBSERVATIONS]
        self.assertEqual(channel_signatures(observations, newest[:1], 6), {"tiktok:kenh": frozenset({"moi"})})
        self.assertEqual(channel_signatures(observations, newest[:1], 500), {"tiktok:kenh": frozenset({"cu"})})

    def test_small_channels_have_no_signature(self) -> None:
        """Fewer than five posts say nothing about a habit, however often they were crawled."""

        items = [self.post(number, "#kenh", crawls=5) for number in range(4)]
        self.assertEqual(channel_signatures(self.db[OBSERVATIONS], items, 500), {})

    def test_channels_known_by_username(self) -> None:
        """Threads reports no external ID."""

        items = [self.post(number, "#an", source="threads", author={"external_id": None, "username": "an"}) for number in range(6)]
        self.assertEqual(channel_signatures(self.db[OBSERVATIONS], items[:1], 500), {"threads:an": frozenset({"an"})})

    def test_newest_posts_come_from_the_index_alone(self) -> None:
        """Finding them opens no observation, however long the channel's history is."""

        # MongoDB always reads at least 101 entries for a first batch, so the history is longer than that.
        for number in range(100):
            self.post(number, "#kenh", crawls=3)
        self.db.command("profile", 2)
        self.addCleanup(self.db.command, "profile", 0)
        self.assertEqual(len(_newest_posts(self.db[OBSERVATIONS], ("tiktok", "author.external_id", "kenh"), 10)), 10)
        self.db.command("profile", 0)
        reads = list(self.db["system.profile"].find({"ns": f"{self.db.name}.{OBSERVATIONS}", "op": {"$in": ["query", "getmore"]}}))
        self.assertTrue(reads)
        self.assertEqual(sum(read["docsExamined"] for read in reads), 0)
        self.assertLess(sum(read["keysExamined"] for read in reads), 150)

    def build(self, gate: Gate, minutes: int, on_progress: Callable[[], None] = lambda: None) -> dict[str, int]:
        """Run the step through the gate; `on_progress` runs after the signatures and before Spark writes documents."""

        settings = replace(self.settings, mongo=replace(self.settings.mongo, uri=gate.uri))
        spark = SparkProvider(settings, idle_seconds=60)
        self.addCleanup(spark.stop)
        job_input = JobInput.model_validate({"kind": "REPROCESS", "parameters": {"documents": {"mongo_wait_minutes": minutes}}, "criteria": {
            "sources": None, "last_seen_from": START.isoformat(), "last_seen_until": (START + timedelta(days=30)).isoformat()}})
        counts = BuildDocumentsStep(settings, spark)(job_input, StepContext(job_id="job", run_id="run", report_progress=lambda _counts: on_progress())).counts
        # The JVM must not outlive the last Spark step of a run.
        self.assertIsNone(spark._session)
        return counts

    def test_an_outage_is_waited_out(self) -> None:
        """MongoDB goes away before the first read and again before the writes; every document is written once."""

        for number in range(12):
            self.post(number, "#kenh")
        gate = Gate(self.settings.mongo.uri)
        gate.close()
        threading.Timer(3, gate.open).start()

        def second_outage() -> None:
            """Drop MongoDB while Spark is about to write."""

            gate.close()
            threading.Timer(8, gate.open).start()

        counts = self.build(gate, 2, second_outage)
        self.assertEqual((counts["items_selected"], counts["documents_written"], counts["hashtags_removed"]), (12, 12, 12))
        self.assertEqual(self.db[DOCUMENTS].count_documents({}), 12)

    def test_an_outage_past_the_limit_names_mongodb(self) -> None:
        """Before Spark and inside a Spark task, the failure carries the same code."""

        self.post(0, "#kenh")
        gate = Gate(self.settings.mongo.uri)
        for prepare, on_progress in ((gate.close, lambda: None), (gate.open, gate.close)):
            prepare()
            with self.assertRaises(StepError) as raised:
                self.build(gate, 0, on_progress)
            self.assertEqual(raised.exception.code, MONGO_UNAVAILABLE)


if __name__ == "__main__":
    unittest.main()
