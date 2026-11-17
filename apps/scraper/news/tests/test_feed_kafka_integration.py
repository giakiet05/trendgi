"""Verify incremental RSS delivery against an explicitly isolated Kafka broker."""

import json
import os
import threading
import time
import unittest
from dataclasses import replace
from unittest.mock import patch
from uuid import uuid7

import test_service as fixtures
from confluent_kafka import Consumer, TopicPartition
from confluent_kafka.admin import AdminClient, NewTopic
from news_scraper.collector import collect_feed
from scraper_shared.kafka import KafkaConfig, KafkaPublisher


@unittest.skipUnless(os.getenv("NEWS_INTEGRATION_KAFKA"), "An isolated News-test Kafka broker is required")
class FeedKafkaIntegrationTests(unittest.TestCase):
    """Run the real parser, collector, service and Kafka publisher without external HTTP."""

    def test_feed_is_consumable_before_other_feed_finishes(self) -> None:
        """Confirm early visibility, URL deduplication and final acknowledged counts."""
        broker = os.environ["NEWS_INTEGRATION_KAFKA"]
        admin = AdminClient({"bootstrap.servers": broker})
        for future in admin.create_topics([NewTopic("raw-news", 1, 1), NewTopic("source-health", 1, 1)]).values():
            future.result(timeout=20)
        publisher = KafkaPublisher(KafkaConfig(broker, "news-feed-test", 20))
        consumer = Consumer({"bootstrap.servers": broker, "group.id": str(uuid7()), "enable.auto.commit": False})
        consumer.assign([TopicPartition("raw-news", 0, 0)])
        fixture = fixtures.ServiceTests()
        fixture.setUp()
        fixture.publisher = publisher
        service = fixture.service()
        service._settings = replace(fixture.settings, workers=2)
        token = str(uuid7())
        shared, unique = f"https://example.com/{token}/shared", f"https://example.com/{token}/unique"
        urls = ["https://example.com/fast.rss", "https://example.com/slow.rss"]
        release, first_ack = threading.Event(), threading.Event()
        results, errors = [], []

        def fetch(url, *_args):
            """Serve RSS fixtures, delaying the second feed until the first is consumed."""
            links = [shared]
            if url == urls[1]:
                if not release.wait(20):
                    raise RuntimeError("integration test did not release slow feed")
                links.append(unique)
            items = "".join(f"<item><title>Story</title><link>{link}?utm_source=rss</link></item>" for link in links)
            return f"<rss version='2.0'><channel><title>Feed</title>{items}</channel></rss>".encode()

        def feed(seed, url, limit, timeout, *_args):
            """Use the production parser with a fake HTTP boundary."""
            return collect_feed(seed, url, limit, timeout, fetch)

        def owner():
            """Capture service exceptions and counters on its normal owner thread."""
            try:
                results.append(service.run_poll(progress=lambda _: first_ack.set()))
            except Exception as error:
                errors.append(error)

        def receive(count):
            """Read the expected number of real broker records within a fixed timeout."""
            records = []
            deadline = time.monotonic() + 10
            while len(records) < count and time.monotonic() < deadline:
                message = consumer.poll(0.2)
                if message is None:
                    continue
                if message.error():
                    self.fail(str(message.error()))
                records.append(json.loads(message.value()))
            self.assertEqual(len(records), count)
            return records

        thread = threading.Thread(target=owner)
        try:
            with patch("news_scraper.service.discover_feed_urls", return_value=urls), patch("news_scraper.collector.collect_feed", side_effect=feed):
                thread.start()
                try:
                    self.assertTrue(first_ack.wait(10))
                    early = receive(1)
                    self.assertEqual(early[0]["external_id"], shared)
                    self.assertTrue(thread.is_alive())
                finally:
                    release.set()
                    thread.join(25)
            self.assertFalse(thread.is_alive())
            self.assertEqual(errors, [])
            later = receive(1)
            self.assertEqual(later[0]["external_id"], unique)
            self.assertIsNone(consumer.poll(0.5))
            self.assertEqual((results[0].items_published, results[0].item_occurrences), (2, 3))
        finally:
            release.set()
            if thread.is_alive():
                thread.join(25)
            consumer.close()
            publisher.close()
