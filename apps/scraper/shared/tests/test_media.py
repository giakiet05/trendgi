"""Verify image archival, compatibility, and partial publication without live sources."""

from copy import deepcopy
from concurrent.futures import ThreadPoolExecutor
import hashlib
import io
import os
import time
import unittest
from threading import Barrier
from unittest.mock import Mock, patch
from email.message import Message

from botocore.exceptions import ClientError

from scraper_shared.batches import PollBatches
from scraper_shared.kafka import PublishError
from scraper_shared.media import (
    HTTPImageDownloader, MediaArchiver, MediaError, MediaSettings,
    archive_from_environment, image_mime, image_reference, public_image_url,
)
from scraper_shared.outcomes import PollExecutionError
from scraper_shared.storage import S3ObjectStore, S3Settings, StorageError
from scraper_shared.validation import validate_raw_post
from test_shared import raw_event

PNG = b"\x89PNG\r\n\x1a\nfixture"


def image_event(identity: str = "one", urls: tuple[str, ...] = ("https://cdn.example/image",)) -> dict:
    """Return a complete v2 fixture with ordered image references."""

    event = raw_event()
    event["external_id"] = identity
    event["content"].update(media=[image_reference(url, role="attachment", position=index) for index, url in enumerate(urls)], media_completeness="COMPLETE")
    return event


class MemoryStore:
    """Emulate immutable object reuse without a network endpoint."""

    bucket = "thesis-media"

    def __init__(self) -> None:
        """Initialize an in-memory object dictionary for one test."""

        self.objects = {}

    def put(self, key, data, mime_type, deadline):
        """Return whether the supplied hash key was previously absent."""

        created = key not in self.objects
        self.objects[key] = (data, mime_type)
        return created


class ArchiveTests(unittest.TestCase):
    """Cover independent references, resource limits, and safe failure outcomes."""

    def setUp(self) -> None:
        """Provide deterministic image bytes and an injectable store."""

        self.store = MemoryStore()
        self.downloader = Mock()
        self.downloader.download.return_value = (PNG, "image/png")
        self.archive = MediaArchiver(self.store, self.downloader, MediaSettings(workers=1), sleep=lambda _: None)

    def test_archive_preserves_item_positions_and_reuses_hash_objects(self) -> None:
        """Keep two item references while storing identical bytes under one key."""

        events = [image_event("one"), image_event("two", ("https://cdn.example/other",))]
        size = self.archive.archive(events, time.monotonic() + 10)
        self.assertEqual(size, len(PNG))
        self.assertEqual(len(self.store.objects), 1)
        for event in events:
            validate_raw_post(event)
            reference = event["content"]["media"][0]
            self.assertEqual(reference["status"], "STORED")
            self.assertEqual(reference["storage"]["sha256"], hashlib.sha256(PNG).hexdigest())
        self.assertEqual(self.archive.archive([image_event()], time.monotonic() + 10), 0)

    def test_same_url_is_downloaded_once_without_merging_item_positions(self) -> None:
        """Avoid repeated network work while retaining distinct attachment positions."""

        event = image_event(urls=("https://cdn.example/image", "https://cdn.example/image"))
        self.archive.archive([event], time.monotonic() + 10)
        self.downloader.download.assert_called_once()
        self.assertEqual([ref["position"] for ref in event["content"]["media"]], [0, 1])

    def test_failed_images_keep_original_url_and_never_claim_storage(self) -> None:
        """Return an explicit failure after bounded transient retries."""

        self.downloader.download.side_effect = MediaError("MEDIA_DOWNLOAD_FAILED", retryable=True)
        event = image_event()
        self.archive.archive([event], time.monotonic() + 10)
        self.assertEqual(self.downloader.download.call_count, 3)
        self.assertEqual(event["content"]["media"][0]["status"], "FAILED")
        self.assertIsNone(event["content"]["media"][0]["storage"])
        validate_raw_post(event)

    def test_permanent_error_is_not_retried(self) -> None:
        """Reject invalid image payloads after one attempt."""

        self.downloader.download.side_effect = MediaError("MEDIA_TOO_LARGE")
        self.archive.archive([image_event()], time.monotonic() + 10)
        self.downloader.download.assert_called_once()

    def test_storage_retry_does_not_download_the_image_again(self) -> None:
        """Retain bounded image bytes while retrying an object-store failure."""

        self.store.put = Mock(side_effect=[StorageError("safe"), True])
        self.archive.archive([image_event()], time.monotonic() + 10)
        self.downloader.download.assert_called_once()
        self.assertEqual(self.store.put.call_count, 2)

    def test_expired_budget_does_not_start_network_work(self) -> None:
        """Mark pending images timed out without creating an SDK or HTTP request."""

        event = image_event()
        self.archive.archive([event], time.monotonic() - 1)
        self.downloader.download.assert_not_called()
        self.assertEqual(event["content"]["media"][0]["error_code"], "MEDIA_TIMEOUT")

    def test_limits_are_validated(self) -> None:
        """Reject concurrency, size, and duration settings that cannot be bounded."""

        for options in ({"workers": 0}, {"workers": 33}, {"max_bytes": 0}, {"attempts": 4}, {"timeout_seconds": float("nan")}):
            with self.subTest(options=options), self.assertRaises(ValueError):
                MediaSettings(**options)


class DownloaderTests(unittest.TestCase):
    """Keep arbitrary non-image responses and private destinations out of the archive."""

    def test_image_signatures(self) -> None:
        """Recognize supported raster formats and reject HTML."""

        for data, mime in [(PNG, "image/png"), (b"\xff\xd8\xffdata", "image/jpeg"), (b"GIF89adata", "image/gif"), (b"RIFF1234WEBP", "image/webp"), (b"0000ftypavif", "image/avif")]:
            self.assertEqual(image_mime(data), mime)
        with self.assertRaises(MediaError):
            image_mime(b"<html>blocked</html>")

    def test_private_and_non_https_urls_are_rejected(self) -> None:
        """Reject SSRF-style media references before a download starts."""

        with patch("scraper_shared.media.socket.getaddrinfo", return_value=[(2, 1, 6, "", ("127.0.0.1", 443))]):
            for url in ["https://localhost/image", "http://cdn.example/a", "file:///image", "https://user:pass@cdn.example/a"]:
                with self.subTest(url=url), self.assertRaises(MediaError):
                    public_image_url(url)

    def test_stream_size_and_mime_validation(self) -> None:
        """Enforce the byte cap even when Content-Length is missing or misleading."""

        for data, header, maximum, code in [(PNG, "image/png", 100, None), (PNG, "image/png", 5, "MEDIA_TOO_LARGE"), (b"<html>", "image/png", 100, "MEDIA_INVALID_IMAGE"), (PNG, "text/html", 100, "MEDIA_INVALID_IMAGE")]:
            with self.subTest(code=code):
                response = Mock()
                response.headers = Message()
                response.headers["Content-Type"] = header
                response.read.side_effect = io.BytesIO(data).read
                response.__enter__ = Mock(return_value=response)
                response.__exit__ = Mock(return_value=False)
                opener = Mock()
                opener.open.return_value = response
                with patch("scraper_shared.media.public_image_url"), patch("scraper_shared.media.build_opener", return_value=opener):
                    if code is None:
                        self.assertEqual(HTTPImageDownloader().download("https://cdn.example/a", time.monotonic() + 5, maximum), (PNG, "image/png"))
                    else:
                        with self.assertRaises(MediaError) as caught:
                            HTTPImageDownloader().download("https://cdn.example/a", time.monotonic() + 5, maximum)
                        self.assertEqual(caught.exception.code, code)


class CompatibilityTests(unittest.TestCase):
    """Require consistent v2 media while keeping existing Kafka observations readable."""

    def test_v1_remains_readable(self) -> None:
        """Accept old payloads without inventing media observations."""

        event = raw_event()
        event["schema_version"] = 1
        del event["content"]["media"]
        del event["content"]["media_completeness"]
        validate_raw_post(event)

    def test_unknown_empty_and_invalid_storage(self) -> None:
        """Distinguish no observed image from an unavailable media observation."""

        validate_raw_post(raw_event())
        event = image_event(urls=())
        validate_raw_post(event)
        event["content"]["media"] = None
        with self.assertRaises(ValueError):
            validate_raw_post(event)
        event = image_event()
        event["content"]["media"][0]["status"] = "STORED"
        with self.assertRaises(ValueError):
            validate_raw_post(event)

    def test_archive_environment_does_not_require_local_keys_for_aws_roles(self) -> None:
        """Keep AWS endpoint discovery and credential-chain resolution available."""

        with patch.dict(os.environ, {"MEDIA_S3_BUCKET": "example", "MEDIA_ARCHIVE_ENABLED": "false"}, clear=True):
            settings = S3Settings.from_environment()
            self.assertIsNone(settings.endpoint)
            self.assertEqual(settings.addressing_style, "auto")
            self.assertIsNone(archive_from_environment())


class BatchTests(unittest.TestCase):
    """Ensure streamed publication cannot erase or double-publish earlier batches."""

    def test_partial_delivery_retains_cumulative_acknowledgments(self) -> None:
        """Fail the second batch after one confirmation and preserve three total items."""

        publisher = Mock()
        publisher.publish_raw_posts.side_effect = [2, PublishError("safe", acknowledged_count=1)]
        batch = PollBatches(publisher, None, time.monotonic() + 5, batch_size=2, make_outcome=lambda count: count)
        for identity in ["one", "two", "one", "three"]:
            batch.add(image_event(identity))
        with self.assertRaises(PollExecutionError) as caught:
            batch.add(image_event("four"))
        self.assertEqual(caught.exception.outcome, 3)
        self.assertEqual(publisher.publish_raw_posts.call_count, 2)
        with self.assertRaises(PollExecutionError):
            batch.finish({}, lambda count: count)
        self.assertEqual(publisher.publish_raw_posts.call_count, 2)

    def test_media_failure_degrades_without_losing_the_item(self) -> None:
        """Report failed image references while confirming the raw item itself."""

        downloader = Mock()
        downloader.download.side_effect = MediaError("MEDIA_TOO_LARGE")
        publisher = Mock()
        publisher.publish_raw_posts.return_value = 1
        snapshots = []
        batch = PollBatches(publisher, MediaArchiver(MemoryStore(), downloader), time.monotonic() + 5, progress=snapshots.append)
        batch.add(image_event())
        batch.finish({}, lambda count: count)
        self.assertTrue(batch.degraded)
        self.assertEqual(batch.counts.items_published, 1)
        self.assertEqual(snapshots[-1]["media_failed"], 1)


class S3Tests(unittest.TestCase):
    """Verify explicit local configuration and IAM-compatible AWS configuration."""

    def test_parallel_workers_keep_separate_sdk_sessions(self) -> None:
        """Reuse each worker's session without sharing mutable SDK state across workers."""

        barrier = Barrier(2)
        store = S3ObjectStore(S3Settings("bucket"))

        def create_clients() -> None:
            """Force overlapping workers and exercise session reuse within each worker."""

            barrier.wait(timeout=5)
            for _ in range(2):
                store.prepare()

        with patch("boto3.session.Session", side_effect=lambda: Mock()) as factory:
            with ThreadPoolExecutor(max_workers=2) as pool:
                futures = [pool.submit(create_clients) for _ in range(2)]
                for future in futures:
                    future.result(timeout=10)
            self.assertEqual(factory.call_count, 2)

    def test_client_uses_endpoint_but_leaves_credentials_to_sdk(self) -> None:
        """Support the same adapter against SeaweedFS and the AWS SDK credential chain."""

        session = Mock()
        settings = S3Settings("bucket", "http://seaweedfs:8333", addressing_style="path")
        store = S3ObjectStore(settings, session=session)
        store.prepare()
        arguments = session.client.call_args.kwargs
        self.assertEqual(arguments["endpoint_url"], "http://seaweedfs:8333")
        self.assertNotIn("aws_access_key_id", arguments)
        self.assertEqual(arguments["config"].s3["addressing_style"], "path")

    def test_not_found_uploads_but_access_denied_is_not_treated_as_missing(self) -> None:
        """Do not overwrite objects or create writes after an authorization failure."""

        for code, expected in [("404", True), ("AccessDenied", False)]:
            with self.subTest(code=code):
                session = Mock()
                client = Mock()
                client.head_object.side_effect = ClientError({"Error": {"Code": code}}, "HeadObject")
                session.client.return_value = client
                store = S3ObjectStore(S3Settings("bucket"), session=session)
                if expected:
                    self.assertTrue(store.put("images/hash", PNG, "image/png", time.monotonic() + 5))
                    client.put_object.assert_called_once()
                else:
                    with self.assertRaises(StorageError):
                        store.put("images/hash", PNG, "image/png", time.monotonic() + 5)
                    client.put_object.assert_not_called()
