"""BUILD_DOCUMENTS: build versioned analysis documents with Spark."""

from __future__ import annotations

from collections import Counter
from collections.abc import Iterable, Iterator
from datetime import datetime, timezone
from functools import partial

from trend_processor.config import MongoTarget, Settings
from trend_processor.offsets import OffsetRange
from trend_processor.preprocessing.compose import PREPROCESSING_VERSION
from trend_processor.preprocessing.selection import build_document
from trend_processor.spark import SparkProvider
from trend_processor.steps.base import StepContext, StepResult
from trend_processor.steps.batching import chunked, merge_counts, slice_count
from trend_processor.storage.documents import upsert_documents
from trend_processor.storage.items import item_ids_in_window
from trend_processor.storage.mongo import DOCUMENTS, ITEMS, OBSERVATIONS, connect
from trend_processor.storage.observations import channel_signatures, item_ids_in_ranges, observations_by_item
from trend_processor.worker.schemas import JobInput


def build_partition(item_ids: Iterable[str], *, target: MongoTarget, version: str, run_id: str,
                    signatures: dict[str, frozenset[str]]) -> Iterator[dict[str, int]]:
    """Build and upsert documents for a slice of item IDs.

    Args:
        item_ids: Items assigned to this partition.
        target: MongoDB target.
        version: Preprocessing version being built.
        run_id: Building run.
        signatures: Signature hashtags per channel, computed once on the driver.

    Returns:
        Iterator yielding one counter dictionary for the partition.
    """

    counts: Counter[str] = Counter()
    built_at = datetime.now(timezone.utc)
    with connect(target) as client:
        db = client[target.database]
        for chunk in chunked(item_ids, target.batch_size):
            grouped = observations_by_item(db[OBSERVATIONS], chunk)
            results = [build_document(item_id, observations, version=version, run_id=run_id, built_at=built_at,
                                      signatures=signatures)
                       for item_id, observations in grouped.items()]
            counts["documents_written"] += upsert_documents(db[DOCUMENTS], [result.document for result in results])
            for result in results:
                flags = result.document["flags"]
                counts["empty_text"] += flags["empty_text"]
                counts["short_text"] += flags["short_text"]
                for name in ("bot_author", "reply", "low_content"):
                    counts[name] += flags[name]
                counts["hashtags_removed"] += bool(result.document["removed_hashtags"])
                counts["transcript_borrowed"] += result.transcript_borrowed
    yield dict(counts)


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
            Counters: items_selected, documents_written, empty_text, short_text, bot_author, reply, low_content,
            hashtags_removed (documents that lost boilerplate hashtags), channel_signatures and transcript_borrowed.
        """

        target = self._settings.mongo
        with connect(target) as client:
            db = client[target.database]
            if job_input.offsets is not None:
                item_ids = item_ids_in_ranges(db[OBSERVATIONS], [OffsetRange.from_dict(r.model_dump()) for r in job_input.offsets])
            else:
                criteria = job_input.criteria
                item_ids = item_ids_in_window(db[ITEMS], last_seen_from=criteria.last_seen_from,
                                              last_seen_until=criteria.last_seen_until,
                                              sources=[str(s) for s in criteria.sources] if criteria.sources else None)
            signatures = channel_signatures(db[OBSERVATIONS], item_ids)
        totals = {"items_selected": len(item_ids), "documents_written": 0, "empty_text": 0, "short_text": 0, "bot_author": 0,
                  "reply": 0, "low_content": 0, "hashtags_removed": 0, "channel_signatures": len(signatures), "transcript_borrowed": 0}
        context.report_progress(totals)
        context.checkpoint()
        if not item_ids:
            return StepResult(totals)
        with self._spark.job(context.job_id) as spark:
            slices = slice_count(len(item_ids), spark.sparkContext.defaultParallelism)
            parts = spark.sparkContext.parallelize(sorted(item_ids), slices).mapPartitions(
                partial(build_partition, target=target, version=PREPROCESSING_VERSION, run_id=context.run_id,
                        signatures=signatures)).collect()
        return StepResult({**totals, **merge_counts(parts)})
