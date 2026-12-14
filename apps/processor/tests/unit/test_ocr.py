"""Unit tests for OCR: settings, the Modal client contract, item images and the `ocr` document part."""

from __future__ import annotations

import unittest

from trend_processor.config import MediaSettings, OcrSettings
from trend_processor.preprocessing.cleaning import clean_ocr
from trend_processor.preprocessing.compose import compose_text, options_for
from trend_processor.processing.ocr import ModalOcr, engine_tag, identity_of
from trend_processor.storage.ocr import ItemImage, item_images, ocr_text
from trend_processor.worker.schemas import JobCommand

TAG = "ppocrv6-tiny-det+vietocr-vgg_seq2seq@fe8c3a7"
SETTINGS = OcrSettings(provider="modal", model=TAG, modal_app="trend-ocr", chunk_size=2)
DESCRIPTION = {"models": {"PP-OCRv6_tiny_det": "d3177d4", "vietocr": "vgg_seq2seq@fe8c3a7fc714aec57ab81cec844eb3adf0c1636c"}}


def media(position: int, digest: str, status: str = "STORED") -> dict:
    """Build one media reference of a raw event."""

    return {"role": "attachment", "position": position, "original_url": "https://x", "status": status,
            "storage": {"bucket": "thesis-media", "object_key": f"images/sha256/{digest}", "sha256": digest} if status == "STORED" else None}


class SettingsTests(unittest.TestCase):
    """`OCR_*` and image access settings."""

    def test_ocr_settings(self) -> None:
        """No provider disables OCR; a provider needs the pinned engine tag."""

        self.assertIsNone(OcrSettings.from_env({}))
        settings = OcrSettings.from_env({"OCR_PROVIDER": "modal", "OCR_MODEL": TAG})
        self.assertEqual((settings.modal_app, settings.chunk_size), ("trend-ocr", 16))
        for env in ({"OCR_PROVIDER": "tesseract", "OCR_MODEL": TAG}, {"OCR_PROVIDER": "modal"}):
            with self.assertRaises(ValueError):
                OcrSettings.from_env(env)

    def test_media_settings_need_endpoint_and_both_keys(self) -> None:
        """Missing access never blocks the worker; the secret is hidden from repr."""

        self.assertIsNone(MediaSettings.from_env({"MEDIA_S3_ENDPOINT": "http://media-storage:9000", "PROCESSOR_MEDIA_ACCESS_KEY": "k"}))
        settings = MediaSettings.from_env({"MEDIA_S3_ENDPOINT": "http://media-storage:9000", "PROCESSOR_MEDIA_ACCESS_KEY": "reader",
                                           "PROCESSOR_MEDIA_SECRET_KEY": "s3cr3t-value"})
        self.assertEqual((settings.bucket, settings.addressing_style), ("thesis-media", "path"))
        self.assertNotIn("s3cr3t-value", repr(settings))


class ModalClientTests(unittest.TestCase):
    """The client verifies the remote engine and the number of results."""

    def lookup(self, description: dict, results: list[dict]):
        """Return a fake `modal.Cls.from_name` that records calls."""

        calls = {"extract": 0}

        class Method:
            def __init__(self, function):
                self.remote = function

        class Remote:
            describe = Method(lambda: description)

            def __init__(self):
                def extract(images):
                    calls["extract"] += 1
                    return results[:len(images)]
                self.extract = Method(extract)

        return (lambda app, name: Remote), calls

    def test_extract_checks_engine_and_count(self) -> None:
        """Results come back in order; another engine or a short answer fails loudly."""

        self.assertEqual(engine_tag(DESCRIPTION), TAG)
        lookup, calls = self.lookup(DESCRIPTION, [{"status": "success", "text": "a"}, {"status": "no_text_detected", "text": ""}])
        client = ModalOcr(SETTINGS, lookup)
        self.assertEqual([r["status"] for r in client.extract([b"1", b"2"])], ["success", "no_text_detected"])
        self.assertEqual((client.extract([]), calls["extract"]), ([], 1))
        other, _ = self.lookup({"models": {"vietocr": "vgg_transformer@0000000"}}, [])
        with self.assertRaises(RuntimeError):
            ModalOcr(SETTINGS, other).extract([b"1"])
        short, _ = self.lookup(DESCRIPTION, [{"status": "success", "text": "a"}])
        with self.assertRaises(RuntimeError):
            ModalOcr(SETTINGS, short).extract([b"1", b"2"])
        self.assertEqual(identity_of(SETTINGS).key, identity_of(SETTINGS).key)

    def test_extract_rehydrates_once_on_auth_error(self) -> None:
        """An expired Modal input-plane JWT drops the cached handle and retries once."""

        lookups = 0

        class AuthError(Exception):
            pass

        class Method:
            def __init__(self, function):
                self.remote = function

        class Remote:
            describe = Method(lambda: DESCRIPTION)

            def __init__(self, fail_auth: bool) -> None:
                self.extract = Method(self._fail if fail_auth else (lambda images: [{"status": "success", "text": "ok"} for _ in images]))

            @staticmethod
            def _fail(images):
                raise AuthError("Jwt is expired")

        def lookup(app, name):
            def factory():
                nonlocal lookups
                lookups += 1
                return Remote(fail_auth=lookups == 1)
            return factory

        client = ModalOcr(SETTINGS, lookup)
        self.assertEqual(client.extract([b"1"]), [{"status": "success", "text": "ok"}])
        self.assertEqual(lookups, 2)


class ItemImageTests(unittest.TestCase):
    """Images of the latest observation and the OCR text they contribute."""

    def test_images_in_post_order_once(self) -> None:
        """Stored images are ordered by position, deduplicated, failures skipped."""

        observation = {"content": {"media": [media(2, "c"), media(0, "a"), media(1, "b", status="FAILED"), media(3, "a")]}}
        self.assertEqual([image.sha256 for image in item_images(observation)], ["a", "c"])
        self.assertEqual(item_images({"content": {"media": None}}), [])

    def test_ocr_text_joins_successful_results(self) -> None:
        """Only successful results with text contribute, in image order."""

        images = [ItemImage(0, "a", "b", "k1"), ItemImage(1, "c", "b", "k2"), ItemImage(2, "d", "b", "k3")]
        results = {"a": {"status": "success", "text": "GIẢM GIÁ"}, "c": {"status": "no_text_detected", "text": ""},
                   "d": {"status": "success", "text": "50%"}}
        self.assertEqual(ocr_text(images, results), "GIẢM GIÁ\n50%")
        self.assertIsNone(ocr_text(images[1:2], results))


class DocumentPartTests(unittest.TestCase):
    """The `ocr` part of document v3."""

    def test_ocr_part_order_cap_and_variant(self) -> None:
        """OCR text comes after the transcript and before tags, capped; v2 and v3-noocr ignore it."""

        long_ocr = " ".join(f"chữ{index}" for index in range(300))
        composed = compose_text(title="Tiêu đề", body="Nội dung bài", tags=["vang"], observation_id="o", transcript="lời thoại",
                                transcript_observation_id="t", ocr=long_ocr, options=options_for("v3"))
        self.assertEqual([part.part for part in composed.parts], ["title", "text", "transcript", "ocr", "tags"])
        ocr = composed.parts[3]
        self.assertTrue(ocr.truncated)
        self.assertLessEqual(ocr.chars, 400)
        for version in ("v2", "v3-noocr"):
            parts = compose_text(title="T", body="Nội dung", tags=[], observation_id="o", ocr="chữ trong ảnh", options=options_for(version)).parts
            self.assertNotIn("ocr", [part.part for part in parts])

    def test_ocr_noise_is_dropped(self) -> None:
        """Short fragments go; a part with too little text is dropped entirely."""

        self.assertEqual(clean_ocr("TIN NÓNG\nSE\nr\n1\nGiá vàng   giảm mạnh"), "TIN NÓNG\nGiá vàng giảm mạnh")
        self.assertEqual(clean_ocr("E\nAB"), "")
        parts = compose_text(title="T", body="Nội dung bài viết", tags=[], observation_id="o", ocr="E", options=options_for("v3")).parts
        self.assertNotIn("ocr", [part.part for part in parts])

    def test_extract_ocr_job_input(self) -> None:
        """EXTRACT_OCR takes the same input as BUILD_DOCUMENTS and never belongs to EVALUATE runs."""

        offsets = [{"topic": "raw-tiktok", "partition": 0, "start_offset": 0, "end_offset": 3}]
        base = {"job_id": "01a1a1dc-df19-7718-addf-358b7f815020", "run_id": "11111111-1111-4111-8111-111111111111",
                "step": "EXTRACT_OCR", "attempt_number": 1}
        JobCommand.model_validate({**base, "input": {"kind": "INGEST", "offsets": offsets}})
        with self.assertRaises(ValueError):
            JobCommand.model_validate({**base, "input": {"kind": "EVALUATE", "evaluated_at": "2026-11-05T00:00:00Z"}})


if __name__ == "__main__":
    unittest.main()
