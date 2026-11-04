"""Exercise real S3 and an isolated Kafka broker using a deterministic image fixture."""

import base64
import hashlib
import json
import os
import time
import unittest
from uuid import uuid7
from urllib.error import HTTPError
from urllib.request import urlopen

import boto3
from botocore.config import Config
from confluent_kafka import Consumer
from confluent_kafka.admin import AdminClient, NewTopic

from scraper_shared.batches import PollBatches
from scraper_shared.kafka import KafkaConfig, KafkaPublisher
from scraper_shared.media import MediaArchiver, image_reference
from scraper_shared.storage import S3ObjectStore, S3Settings
from scraper_shared.validation import validate_raw_post
from test_shared import raw_event


@unittest.skipUnless(os.getenv("MEDIA_INTEGRATION_KAFKA"), "Isolated Kafka and S3 endpoints are required")
class ImagePipelineIntegrationTests(unittest.TestCase):
    """Verify bytes-to-object-to-event integrity without calling a social platform."""

    def test_conditional_object_write_and_private_access(self) -> None:
        """Create a fresh object and verify reuse plus denied anonymous access."""

        settings = S3Settings.from_environment()
        client = boto3.client("s3", endpoint_url=settings.endpoint, region_name=settings.region,
                              config=Config(s3={"addressing_style": settings.addressing_style}))
        try:
            if settings.bucket not in {row["Name"] for row in client.list_buckets()["Buckets"]}:
                client.create_bucket(Bucket=settings.bucket)
            store = S3ObjectStore(settings)
            key = "verification/" + str(uuid7())
            self.assertTrue(store.put(key, b"fixture", "application/octet-stream", time.monotonic() + 20))
            self.assertFalse(store.put(key, b"fixture", "application/octet-stream", time.monotonic() + 20))
            with self.assertRaises(HTTPError) as caught:
                urlopen(settings.endpoint + "/" + settings.bucket + "/" + key, timeout=5)
            self.assertIn(caught.exception.code, {401, 403})
            caught.exception.close()
        finally:
            client.close()

    def test_image_reference_survives_s3_and_kafka_round_trip(self) -> None:
        """Archive and read back immutable bytes using only public S3 operations."""

        data = base64.b64decode("iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAQAAAC1HAwCAAAAC0lEQVR42mP8/x8AAwMCAO+jS1sAAAAASUVORK5CYII=")
        settings = S3Settings.from_environment()
        client = boto3.client("s3", endpoint_url=settings.endpoint, region_name=settings.region,
                              config=Config(s3={"addressing_style": settings.addressing_style}))
        try:
            buckets = {row["Name"] for row in client.list_buckets()["Buckets"]}
            if settings.bucket not in buckets:
                client.create_bucket(Bucket=settings.bucket)
            store = S3ObjectStore(settings)
            store.prepare()
            key = "images/sha256/" + hashlib.sha256(data).hexdigest()
            class FixtureDownloader:
                """Supply deterministic bytes at the network boundary for this integration."""

                def download(self, url, deadline, max_bytes):
                    """Return a known PNG without fetching external content."""

                    return data, "image/png"

            broker = os.environ["MEDIA_INTEGRATION_KAFKA"]
            # The caller must supply an isolated test broker, never the ground-truth broker.
            self.assertIn("test", broker)
            admin = AdminClient({"bootstrap.servers": broker})
            for future in admin.create_topics([NewTopic("raw-threads", 1, 1), NewTopic("source-health", 1, 1)]).values():
                try:
                    future.result(timeout=20)
                except Exception as error:
                    if "TOPIC_ALREADY_EXISTS" not in str(error):
                        raise
            publisher = KafkaPublisher(KafkaConfig(broker, "media-integration", 20))
            consumer = Consumer({"bootstrap.servers": broker, "group.id": "media-test-" + str(uuid7()), "auto.offset.reset": "earliest", "enable.auto.commit": False})
            event = raw_event()
            event.update(source="threads", external_id="media-integration-" + str(uuid7()))
            event["content"].update(media=[image_reference("https://fixture.example/image")], media_completeness="COMPLETE")
            progress = []
            batch = PollBatches(publisher, MediaArchiver(store, FixtureDownloader()), time.monotonic() + 30, progress=progress.append)
            try:
                batch.add(event)
                batch.flush()
                consumer.subscribe(["raw-threads"])
                received = None
                deadline = time.monotonic() + 30
                while time.monotonic() < deadline:
                    message = consumer.poll(1)
                    if message is None:
                        continue
                    self.assertIsNone(message.error())
                    value = json.loads(message.value())
                    if value["external_id"] == event["external_id"]:
                        received = value
                        break
                self.assertIsNotNone(received)
                validate_raw_post(received)
                reference = received["content"]["media"][0]
                self.assertEqual(reference["storage"]["object_key"], key)
                body = client.get_object(Bucket=settings.bucket, Key=key)["Body"]
                try:
                    self.assertEqual(body.read(), data)
                finally:
                    body.close()
                self.assertFalse(store.put(key, data, "image/png", time.monotonic() + 10))
                self.assertEqual(progress[-1]["items_published"], 1)
                self.assertEqual(progress[-1]["media_stored"], 1)
            finally:
                consumer.close()
                publisher.close()
        finally:
            client.close()
