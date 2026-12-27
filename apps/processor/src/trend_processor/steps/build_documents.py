"""BUILD_DOCUMENTS: build versioned analysis documents with Spark."""

from __future__ import annotations

from collections import Counter
from collections.abc import Iterable, Iterator
from datetime import datetime, timezone
from functools import partial

from pymongo.database import Database

from trend_processor.config import MongoTarget, Settings
from trend_processor.offsets import OffsetRange
from trend_processor.preprocessing.cleaning import channel_key, strip_signature_lines
from trend_processor.preprocessing.compose import PREPROCESSING_VERSION
from trend_processor.preprocessing.selection import build_document, latest_observation
from trend_processor.processing.ocr import identity_of as ocr_identity
from trend_processor.spark import SparkProvider
from trend_processor.steps.base import StepContext, StepResult
from trend_processor.steps.batching import chunked, merge_counts, slice_count
from trend_processor.storage.documents import delete_documents, upsert_documents
from trend_processor.storage.items import item_ids_in_window
from trend_processor.storage.mongo import DOCUMENTS, ITEMS, OBSERVATIONS, connect
from trend_processor.storage.observations import (
    channel_ocr_signatures,
    channel_signatures,
    item_ids_in_ranges,
    observations_by_item,
)
from trend_processor.storage.ocr import MEDIA_OCR, item_images, ocr_text, stored_ocr
from trend_processor.worker.schemas import JobInput


def selected_item_ids(db: Database, job_input: JobInput) -> list[str]:
    """Return the items a preprocessing step works on: touched by sealed offsets, or selected by criteria.

    Args:
        db: Processor database.
        job_input: Sealed offsets (INGEST) or criteria (REPROCESS).

    Returns:
        Content item IDs.
    """

    if job_input.offsets is not None:
        return item_ids_in_ranges(db[OBSERVATIONS], [OffsetRange.from_dict(r.model_dump()) for r in job_input.offsets])
    criteria = job_input.criteria
    return item_ids_in_window(db[ITEMS], last_seen_from=criteria.last_seen_from, last_seen_until=criteria.last_seen_until,
                              sources=[str(s) for s in criteria.sources] if criteria.sources else None)


def build_partition(item_ids: Iterable[str], *, target: MongoTarget, version: str, run_id: str,
                    signatures: dict[str, frozenset[str]], ocr_identity_key: str | None = None,
                    ocr_signatures: dict[str, frozenset[str]] | None = None) -> Iterator[dict[str, int]]:
    """Build and upsert documents for a slice of item IDs.

    Args:
        item_ids: Items assigned to this partition.
        target: MongoDB target.
        version: Preprocessing version being built.
        run_id: Building run.
        signatures: Signature hashtags per channel, computed once on the driver.
        ocr_identity_key: OCR identity whose stored results feed the `ocr` part; None skips OCR text.
        ocr_signatures: Lines each channel prints on most of its images, removed from the `ocr` part.

    Returns:
        Iterator yielding one counter dictionary for the partition.
    """

    counts: Counter[str] = Counter()
    built_at = datetime.now(timezone.utc)
    with connect(target) as client:
        db = client[target.database]
        for chunk in chunked(item_ids, target.batch_size):
            grouped = observations_by_item(db[OBSERVATIONS], chunk)
            images = {item_id: item_images(latest_observation(observations)) for item_id, observations in grouped.items()}
            texts = (stored_ocr(db[MEDIA_OCR], [image.sha256 for found in images.values() for image in found], ocr_identity_key)
                     if ocr_identity_key else {})
            results = []
            for item_id, observations in grouped.items():
                latest = latest_observation(observations)
                signature = (ocr_signatures or {}).get(channel_key(latest["source"], latest.get("author")) or "", frozenset())
                ocr, removed = strip_signature_lines(ocr_text(images[item_id], texts), signature)
                counts["ocr_lines_removed"] += removed
                results.append(build_document(item_id, observations, version=version, run_id=run_id, built_at=built_at,
                                              signatures=signatures, ocr=ocr))
            kept = [result for result in results if not result.junk]
            written = upsert_documents(db[DOCUMENTS], [result.document for result in kept])
            counts["documents_written"] += written
            counts["documents_unchanged"] += len(kept) - written
            counts["documents_deleted"] += delete_documents(db[DOCUMENTS], [result.document["_id"] for result in results if result.junk])
            for result in results:
                counts["documents_skipped"] += bool(result.junk)
                for name in result.junk:
                    counts[name] += 1
                counts["hashtags_removed"] += result.hashtags_removed
                counts["transcript_borrowed"] += result.transcript_borrowed
                counts["ocr_included"] += result.ocr_included
    yield dict(counts)


def ocr_identity_key(settings: Settings) -> str | None:
    """Return the identity key of the configured OCR engine, or None when OCR is off.

    Args:
        settings: Processor settings.

    Returns:
        Identity key whose stored results feed documents.
    """

    return ocr_identity(settings.ocr).key if settings.ocr else None


class BuildDocumentsStep:
    """Spark-backed BUILD_DOCUMENTS step handler; always builds this worker's PREPROCESSING_VERSION."""

    def __init__(self, settings: Settings, spark: SparkProvider) -> None:
        """Wire dependencies.

        Args:
            settings: Processor settings.
            spark: Shared Spark session provider with per-job cancellation groups.
        """

        self._settings = settings
        self._spark = spark

    def __call__(self, job_input: JobInput, context: StepContext) -> StepResult:
        """Build documents for items touched by sealed offsets or selected by reprocess criteria.

        Args:
            job_input: Sealed offsets (INGEST) or criteria (REPROCESS).
            context: Job context.

        Returns:
            Counters: items_selected, documents_written, documents_unchanged, documents_skipped (junk, never stored) with
            one counter per rule (empty_text, short_text, bot_author, reply, low_content), documents_deleted,
            hashtags_removed (documents that lost boilerplate hashtags), channel_signatures, transcript_borrowed,
            channel_ocr_signatures and ocr_lines_removed (channel watermark lines dropped from OCR text).
        """

        target = self._settings.mongo
        with connect(target) as client:
            db = client[target.database]
            item_ids = selected_item_ids(db, job_input)
            signatures = channel_signatures(db[OBSERVATIONS], item_ids)
            ocr_key = ocr_identity_key(self._settings)
            ocr_signatures = channel_ocr_signatures(db[OBSERVATIONS], db[MEDIA_OCR], item_ids, ocr_key) if ocr_key else {}
        totals = {"items_selected": len(item_ids), "documents_written": 0, "documents_unchanged": 0, "documents_skipped": 0,
                  "documents_deleted": 0, "empty_text": 0, "short_text": 0, "bot_author": 0,
                  "reply": 0, "low_content": 0, "hashtags_removed": 0, "channel_signatures": len(signatures), "transcript_borrowed": 0,
                  "channel_ocr_signatures": len(ocr_signatures)}
        context.report_progress(totals)
        context.checkpoint()
        if not item_ids:
            return StepResult(totals)
        with self._spark.job(context.job_id) as spark:
            slices = slice_count(len(item_ids), spark.sparkContext.defaultParallelism)
            parts = spark.sparkContext.parallelize(sorted(item_ids), slices).mapPartitions(
                partial(build_partition, target=target, version=PREPROCESSING_VERSION, run_id=context.run_id,
                        signatures=signatures, ocr_identity_key=ocr_key, ocr_signatures=ocr_signatures)).collect()
        return StepResult({**totals, **merge_counts(parts)})
