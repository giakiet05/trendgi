"""EXTRACT_OCR: read the text in archived images of the selected items before documents are built."""

from __future__ import annotations

import logging
import time
from collections.abc import Callable, Sequence
from dataclasses import asdict
from datetime import datetime, timezone

from pymongo.database import Database

from trend_processor.config import MediaSettings, OcrSettings, Settings
from trend_processor.preprocessing.selection import latest_observation
from trend_processor.processing.ocr import OcrEngine, build_ocr, identity_of
from trend_processor.steps.base import StepContext, StepError, StepResult
from trend_processor.steps.batching import chunked
from trend_processor.storage.media import ImageNotReadable, MediaReader, S3MediaReader
from trend_processor.storage.mongo import OBSERVATIONS, connect
from trend_processor.storage.observations import observations_by_item
from trend_processor.storage.ocr import (
    MEDIA_OCR,
    ItemImage,
    item_images,
    stored_ocr,
    write_ocr,
)
from trend_processor.worker.schemas import JobInput

logger = logging.getLogger("trend_processor.steps.extract_ocr")


def pending_images(db: Database, item_ids: Sequence[str], identity_key: str, batch_size: int) -> tuple[list[ItemImage], int]:
    """Return the images of the items' latest observations that have no OCR result of this identity yet.

    Args:
        db: Processor database.
        item_ids: Selected items.
        identity_key: OCR identity key.
        batch_size: Items per observation lookup.

    Returns:
        Images still to read (each hash once) and the number of images already read.
    """

    images: dict[str, ItemImage] = {}
    for chunk in chunked(list(item_ids), batch_size):
        for observations in observations_by_item(db[OBSERVATIONS], chunk).values():
            for image in item_images(latest_observation(observations)):
                images.setdefault(image.sha256, image)
    done = stored_ocr(db[MEDIA_OCR], list(images), identity_key)
    return [image for digest, image in images.items() if digest not in done], len(done)


def extract_images(db: Database, images: Sequence[ItemImage], engine: OcrEngine, reader: MediaReader, *, chunk_size: int,
                   run_id: str, context: StepContext | None = None) -> dict[str, int]:
    """Read images from storage, OCR them chunk by chunk and store every result.

    An unreadable image is stored as an `error` result, so it is not retried forever and the rest of
    the batch continues.

    Args:
        db: Processor database.
        images: Images to read.
        engine: OCR engine.
        reader: Archive reader.
        chunk_size: Images per remote call.
        run_id: Run computing the results.
        context: Job context for cancellation and progress, if any.

    Returns:
        Counters `images_read`, `images_with_text`, `images_without_text`, `images_failed`.
    """

    counts = {"images_read": 0, "images_with_text": 0, "images_without_text": 0, "images_failed": 0}
    identity = engine.identity
    for chunk in chunked(list(images), chunk_size):
        if context is not None:
            context.checkpoint()
        readable, failed = [], []
        for image in chunk:
            try:
                readable.append((image, reader.read(image.bucket, image.key)))
            except ImageNotReadable as error:
                logger.warning("archived image not readable", extra={"run_id": run_id, "sha256": image.sha256, "error": str(error)})
                failed.append((image, {"status": "error", "error_type": "ImageNotReadable"}))
        results = engine.extract([content for _, content in readable])
        rows = [(image, result) for (image, _), result in zip(readable, results, strict=True)] + failed
        write_ocr(db[MEDIA_OCR], rows, identity=asdict(identity), identity_key=identity.key, run_id=run_id,
                  created_at=datetime.now(timezone.utc))
        for _, result in rows:
            counts["images_read"] += 1
            status = result.get("status")
            key = {"success": "images_with_text", "no_text_detected": "images_without_text"}.get(status, "images_failed")
            counts[key] += 1
        if context is not None:
            context.report_progress(counts)
    return counts


class ExtractOcrStep:
    """OCR the images of items touched by an INGEST or REPROCESS run, reusing cached results."""

    def __init__(self, settings: Settings, engine_factory: Callable[[OcrSettings], OcrEngine] = build_ocr,
                 reader_factory: Callable[[MediaSettings], MediaReader] = S3MediaReader) -> None:
        """Wire dependencies.

        Args:
            settings: Processor settings.
            engine_factory: Builds the OCR engine; tests inject a fake.
            reader_factory: Builds the archive reader; tests inject a fake.
        """

        self._settings = settings
        self._engine_factory = engine_factory
        self._reader_factory = reader_factory

    def __call__(self, job_input: JobInput, context: StepContext) -> StepResult:
        """Read the images of the run's items that have no result of the configured engine.

        Args:
            job_input: Sealed offsets (INGEST) or criteria (REPROCESS).
            context: Job context.

        Returns:
            Counters `items_selected`, `images_cached`, `images_read`, `images_with_text`,
            `images_without_text`, `images_failed`; output `skipped_reason: OCR_NOT_CONFIGURED` without OCR.

        Raises:
            StepError: `OCR_MEDIA_NOT_CONFIGURED` when OCR is on but image access is not configured.
        """

        from trend_processor.steps.build_documents import selected_item_ids

        ocr = self._settings.ocr
        if ocr is None:
            return StepResult({"items_selected": 0, "images_cached": 0, "images_read": 0}, {"skipped_reason": "OCR_NOT_CONFIGURED"})
        if self._settings.media is None:
            raise StepError("OCR_MEDIA_NOT_CONFIGURED", "Set MEDIA_S3_ENDPOINT and PROCESSOR_MEDIA_* to let the processor read images.")
        identity = identity_of(ocr)
        target = self._settings.mongo
        started = time.perf_counter()
        with connect(target) as client:
            db = client[target.database]
            item_ids = selected_item_ids(db, job_input)
            images, cached = pending_images(db, item_ids, identity.key, target.batch_size)
            context.report_progress({"items_selected": len(item_ids), "images_cached": cached, "images_read": 0})
            counts = {"images_read": 0}
            if images:
                counts = extract_images(db, images, self._engine_factory(ocr), self._reader_factory(self._settings.media),
                                        chunk_size=ocr.chunk_size, run_id=context.run_id, context=context)
        result = {"items_selected": len(item_ids), "images_cached": cached, **counts}
        logger.info("images read", extra={"run_id": context.run_id, "step": "EXTRACT_OCR", "counts": result,
                                          "seconds": round(time.perf_counter() - started, 1)})
        return StepResult(result, {"identity_key": identity.key, "model": ocr.model})
