"""BUILD_DOCUMENTS: build versioned analysis documents with Spark."""

from __future__ import annotations

from collections import Counter
from collections.abc import Callable, Iterable, Iterator
from datetime import datetime, timezone
from functools import partial

from pyspark.sql import SparkSession

from trend_processor.config import MongoTarget, Settings
from trend_processor.execution.models import OffsetRange, RunKind
from trend_processor.preprocessing.compose import PREPROCESSING_VERSION
from trend_processor.preprocessing.selection import build_document
from trend_processor.steps.batching import chunked, merge_counts, slice_count
from trend_processor.storage.documents import upsert_documents
from trend_processor.storage.items import item_ids_in_window
from trend_processor.storage.mongo import DOCUMENTS, ITEMS, OBSERVATIONS, connect
from trend_processor.storage.observations import item_ids_in_ranges, observations_by_item


def build_partition(item_ids: Iterable[str], *, target: MongoTarget, version: str, run_id: str) -> Iterator[dict[str, int]]:
    """Build and upsert documents for a slice of item IDs.

    Args:
        item_ids: Items assigned to this partition.
        target: MongoDB target.
        version: Preprocessing version being built.
        run_id: Building run.

    Returns:
        Iterator yielding one counter dictionary for the partition.
    """

    counts: Counter[str] = Counter()
    built_at = datetime.now(timezone.utc)
    with connect(target) as client:
        db = client[target.database]
        for chunk in chunked(item_ids, target.batch_size):
            grouped = observations_by_item(db[OBSERVATIONS], chunk)
            results = [build_document(item_id, observations, version=version, run_id=run_id, built_at=built_at)
                       for item_id, observations in grouped.items()]
            counts["documents_written"] += upsert_documents(db[DOCUMENTS], [result.document for result in results])
            for result in results:
                flags = result.document["flags"]
                counts["empty_text"] += flags["empty_text"]
                counts["short_text"] += flags["short_text"]
                counts["transcript_borrowed"] += result.transcript_borrowed
    yield dict(counts)


class BuildDocumentsStep:
    """Spark-backed BUILD_DOCUMENTS step handler."""

    def __init__(self, settings: Settings, spark: Callable[[], SparkSession]) -> None:
        """Wire dependencies.

        Args:
            settings: Processor settings.
            spark: Lazy Spark session provider.
        """

        self._settings = settings
        self._spark = spark

    def __call__(self, run: dict) -> dict:
        """Build documents for items touched by an ingest run or selected by a reprocess run.

        Args:
            run: Current run document.

        Returns:
            Counters: items_selected, documents_written, empty_text, short_text, transcript_borrowed.

        Raises:
            ValueError: The run targets a preprocessing version this code does not implement.
        """

        version = run["preprocessing_version"]
        if version != PREPROCESSING_VERSION:
            raise ValueError(f"this build implements preprocessing {PREPROCESSING_VERSION}, run requested {version}")
        target = self._settings.mongo
        with connect(target) as client:
            db = client[target.database]
            if run["kind"] == RunKind.INGEST.value:
                ranges = [OffsetRange.from_dict(value) for value in run["input"]["offsets"]]
                item_ids = item_ids_in_ranges(db[OBSERVATIONS], ranges)
            else:
                criteria = run["input"]["criteria"]
                item_ids = item_ids_in_window(db[ITEMS], last_seen_from=criteria["last_seen_from"],
                                              last_seen_until=criteria["last_seen_until"], sources=criteria["sources"])
        totals = {"items_selected": len(item_ids), "documents_written": 0, "empty_text": 0, "short_text": 0, "transcript_borrowed": 0}
        if not item_ids:
            return totals
        spark = self._spark()
        slices = slice_count(len(item_ids), spark.sparkContext.defaultParallelism)
        parts = spark.sparkContext.parallelize(sorted(item_ids), slices).mapPartitions(
            partial(build_partition, target=target, version=version, run_id=run["_id"])).collect()
        return {**totals, **merge_counts(parts)}
