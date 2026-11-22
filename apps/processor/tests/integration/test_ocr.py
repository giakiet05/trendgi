"""EXTRACT_OCR and the `ocr` document part against a real MongoDB, with a fake OCR engine and image reader."""

from __future__ import annotations

import os
import unittest
from dataclasses import replace
from datetime import datetime, timezone

from trend_processor.config import MediaSettings, OcrSettings, Settings
from trend_processor.preprocessing.identity import content_item_id
from trend_processor.processing.ocr import identity_of
from trend_processor.steps.base import StepContext
from trend_processor.steps.build_documents import build_partition
from trend_processor.steps.extract_ocr import ExtractOcrStep
from trend_processor.storage.media import ImageNotReadable
from trend_processor.storage.mongo import (
    DOCUMENTS,
    ITEMS,
    OBSERVATIONS,
    connect,
    ensure_indexes,
)
from trend_processor.storage.ocr import MEDIA_OCR
from trend_processor.worker.schemas import JobInput

TAG = "ppocrv6-tiny-det+vietocr-vgg_seq2seq@fe8c3a7"
NOW = datetime(2026, 11, 10, 12, tzinfo=timezone.utc)


class FakeEngine:
    """Reads the image bytes back as text; counts images."""

    def __init__(self, settings: OcrSettings) -> None:
        """Remember identity."""

        self.identity = identity_of(settings)
        self.images: list[bytes] = []

    def extract(self, images: list[bytes]) -> list[dict]:
        """Return the bytes as text, or no text for empty images."""

        self.images.extend(images)
        return [{"status": "success" if image else "no_text_detected", "text": image.decode(), "regions": [{}] if image else []}
                for image in images]


class FakeReader:
    """Serves object keys from a dictionary; unknown keys are unreadable."""

    def __init__(self, settings: MediaSettings) -> None:
        """Hold the fake archive."""

        self.objects = {"images/sha256/aaa": "GIẢM GIÁ 50%".encode(), "images/sha256/bbb": b""}

    def read(self, bucket: str, key: str) -> bytes:
        """Return the bytes of a known key."""

        if key not in self.objects:
            raise ImageNotReadable(key)
        return self.objects[key]


@unittest.skipUnless(os.environ.get("PROCESSOR_INTEGRATION") == "1", "needs MongoDB from docker-compose.test.yml")
class OcrIntegrationTests(unittest.TestCase):
    """OCR results are cached per image and engine, and feed the document `ocr` part."""

    @classmethod
    def setUpClass(cls) -> None:
        """Seed three TikTok items: two share an image, one image is missing from the archive."""

        settings = Settings.from_env()
        cls.settings = replace(settings, mongo=replace(settings.mongo, database="processor_ocr_it"),
                               ocr=OcrSettings("modal", TAG, "trend-ocr", 2),
                               media=MediaSettings("http://media", "thesis-media", "us-east-1", "path", "k", "s"))
        cls.client = connect(cls.settings.mongo)
        cls.client.drop_database(cls.settings.mongo.database)
        cls.db = cls.client[cls.settings.mongo.database]
        ensure_indexes(cls.db)
        images = {"v1": ["aaa"], "v2": ["aaa", "bbb"], "v3": ["zzz"]}
        cls.items = {}
        for index, (external, hashes) in enumerate(images.items()):
            item = content_item_id("tiktok", external)
            cls.items[external] = item
            cls.db[OBSERVATIONS].insert_one({
                "_id": f"obs-{external}", "event_id": f"obs-{external}", "content_item_id": item, "source": "tiktok",
                "external_id": external, "collected_at": "2026-11-10T10:00:00Z", "published_at": "2026-11-10T09:00:00Z",
                "author": {"external_id": "kenh"}, "kafka": {"topic": "raw-tiktok", "partition": 0, "offset": index},
                "content": {"title": None, "text": f"video số {index} về khuyến mãi", "tags": [], "media": [
                    {"role": "attachment", "position": position, "status": "STORED",
                     "storage": {"bucket": "thesis-media", "object_key": f"images/sha256/{digest}", "sha256": digest}}
                    for position, digest in enumerate(hashes)]},
            })
            cls.db[ITEMS].insert_one({"_id": item, "source": "tiktok", "external_id": external,
                                      "last_seen_at": NOW})

    @classmethod
    def tearDownClass(cls) -> None:
        """Drop the test database."""

        cls.client.drop_database(cls.settings.mongo.database)
        cls.client.close()

    def run_step(self, engines: list[FakeEngine]) -> dict:
        """Run EXTRACT_OCR for a REPROCESS window covering every item."""

        def factory(settings: OcrSettings) -> FakeEngine:
            engines.append(FakeEngine(settings))
            return engines[-1]

        job_input = JobInput.model_validate({"kind": "REPROCESS", "criteria": {
            "sources": None, "last_seen_from": "2026-11-01T00:00:00Z", "last_seen_until": "2026-11-20T00:00:00Z"}})
        step = ExtractOcrStep(self.settings, engine_factory=factory, reader_factory=FakeReader)
        return step(job_input, StepContext(job_id="job", run_id="run-ocr")).counts

    def test_extract_cache_and_document_part(self) -> None:
        """Each image is read once; failures are stored; documents get the `ocr` part only in v3."""

        engines: list[FakeEngine] = []
        counts = self.run_step(engines)
        self.assertEqual((counts["items_selected"], counts["images_read"], counts["images_with_text"],
                          counts["images_without_text"], counts["images_failed"]), (3, 3, 1, 1, 1))
        self.assertEqual(len(engines[0].images), 2)
        self.assertEqual(self.db[MEDIA_OCR].count_documents({}), 3)
        again = self.run_step(engines)
        self.assertEqual((again["images_cached"], again["images_read"]), (3, 0))
        self.assertEqual(len(engines), 1)
        key = identity_of(self.settings.ocr).key
        for version in ("v2", "v3"):
            next(build_partition(list(self.items.values()), target=self.settings.mongo, version=version, run_id="build",
                                 signatures={}, ocr_identity_key=key))
        for version, expected in (("v2", False), ("v3", True)):
            document = self.db[DOCUMENTS].find_one({"content_item_id": self.items["v2"], "preprocessing_version": version})
            self.assertEqual("ocr" in [part["part"] for part in document["text_parts"]], expected)
        v3 = self.db[DOCUMENTS].find_one({"content_item_id": self.items["v2"], "preprocessing_version": "v3"})
        self.assertIn("GIẢM GIÁ 50%", v3["analysis_text"])
        missing = self.db[DOCUMENTS].find_one({"content_item_id": self.items["v3"], "preprocessing_version": "v3"})
        self.assertNotIn("ocr", [part["part"] for part in missing["text_parts"]])

    def test_skips_without_ocr(self) -> None:
        """Without OCR settings the step does nothing and says why."""

        step = ExtractOcrStep(replace(self.settings, ocr=None))
        result = step(JobInput.model_validate({"kind": "REPROCESS", "criteria": {
            "sources": None, "last_seen_from": "2026-11-01T00:00:00Z", "last_seen_until": "2026-11-20T00:00:00Z"}}),
            StepContext(job_id="job", run_id="run"))
        self.assertEqual(result.output, {"skipped_reason": "OCR_NOT_CONFIGURED"})


if __name__ == "__main__":
    unittest.main()
