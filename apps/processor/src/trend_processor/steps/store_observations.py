"""STORE_OBSERVATIONS: read sealed Kafka ranges with Spark and store observations and items."""

from __future__ import annotations

import json
import logging
from collections import Counter
from collections.abc import Iterable, Iterator
from datetime import datetime, timedelta, timezone
from functools import partial

from pyspark.sql import DataFrame, SparkSession

from trend_processor.config import MongoTarget, Settings
from trend_processor.logs import configure_logging
from trend_processor.offsets import OffsetRange
from trend_processor.preprocessing.intake import skip_reason
from trend_processor.preprocessing.records import KafkaRecord, Rejection, parse_record
from trend_processor.preprocessing.selection import summarize_item
from trend_processor.spark import SparkProvider
from trend_processor.steps.base import StepContext, StepResult
from trend_processor.steps.batching import chunked, merge_counts, slice_count
from trend_processor.storage.comments import upsert_comments
from trend_processor.storage.items import write_summaries
from trend_processor.storage.mongo import COMMENTS, ITEMS, OBSERVATIONS, connect
from trend_processor.storage.observations import (
    insert_observations,
    item_ids_in_ranges,
    observations_by_item,
)
from trend_processor.worker.schemas import JobInput

logger = logging.getLogger("trend_processor.steps.store_observations")


def read_kafka_ranges(spark: SparkSession, bootstrap_servers: str, ranges: list[OffsetRange]) -> DataFrame:
    """Read exactly the sealed records of non-empty ranges as a batch DataFrame.

    Args:
        spark: Spark session with the Kafka connector on its classpath.
        bootstrap_servers: Kafka bootstrap list.
        ranges: Non-empty sealed ranges.

    Returns:
        DataFrame with `topic`, `partition`, `offset`, `value`.
    """

    assign: dict[str, list[int]] = {}
    starting: dict[str, dict[str, int]] = {}
    ending: dict[str, dict[str, int]] = {}
    for r in ranges:
        assign.setdefault(r.topic, []).append(r.partition)
        starting.setdefault(r.topic, {})[str(r.partition)] = r.start_offset
        ending.setdefault(r.topic, {})[str(r.partition)] = r.end_offset
    return (
        spark.read.format("kafka")
        .option("kafka.bootstrap.servers", bootstrap_servers)
        .option("assign", json.dumps(assign))
        .option("startingOffsets", json.dumps(starting))
        .option("endingOffsets", json.dumps(ending))
        # Sealed records that vanished before reading must fail the attempt, never be skipped silently.
        .option("failOnDataLoss", "true")
        .load()
        .select("topic", "partition", "offset", "value")
    )


def ingest_partition(rows: Iterable, *, target: MongoTarget, run_id: str, max_age: timedelta) -> Iterator[dict[str, int]]:
    """Validate one Spark partition of Kafka rows and insert accepted observations.

    Args:
        rows: Spark rows with topic, partition, offset, value.
        target: MongoDB target.
        run_id: Ingesting run.
        max_age: Posts older than this when crawled are dropped, comments included.

    Returns:
        Iterator yielding one counter dictionary for the partition.
    """

    configure_logging()
    counts: Counter[str] = Counter()
    stored_at = datetime.now(timezone.utc)
    with connect(target) as client:
        collection = client[target.database][OBSERVATIONS]
        comments_collection = client[target.database][COMMENTS]
        batch: list[dict] = []

        def flush() -> None:
            """Write the pending batch and record inserted/replayed counts."""

            inserted, replayed = insert_observations(collection, batch)
            counts["accepted"] += inserted
            counts["replayed"] += replayed
            counts["comments_written"] += upsert_comments(comments_collection, batch)
            batch.clear()

        for row in rows:
            counts["records_read"] += 1
            value = bytes(row.value) if row.value is not None else None
            result = parse_record(KafkaRecord(row.topic, row.partition, row.offset, value), run_id=run_id, stored_at=stored_at)
            if isinstance(result, Rejection):
                counts[f"rejected_{result.code}"] += 1
                logger.warning("raw event rejected: %s", result.message, extra={
                    "run_id": run_id, "step": "STORE_OBSERVATIONS", "topic": row.topic, "partition": row.partition,
                    "offset": row.offset, "reason": result.code})
                continue
            reason = skip_reason(result, max_age)
            if reason:
                counts[f"skipped_{reason}_{result['source']}"] += 1
                counts["skipped"] += 1
                continue
            batch.append(result)
            if len(batch) >= target.batch_size:
                flush()
        flush()
    yield dict(counts)


def summarize_partition(item_ids: Iterable[str], *, target: MongoTarget) -> Iterator[dict[str, int]]:
    """Recompute `content_items` fields for a slice of item IDs from all their observations.

    Args:
        item_ids: Item IDs assigned to this partition.
        target: MongoDB target.

    Returns:
        Iterator yielding one counter dictionary for the partition.
    """

    counts: Counter[str] = Counter()
    with connect(target) as client:
        db = client[target.database]
        for chunk in chunked(item_ids, target.batch_size):
            grouped = observations_by_item(db[OBSERVATIONS], chunk)
            summaries = [summarize_item(item_id, observations) for item_id, observations in grouped.items()]
            counts["items_written"] += write_summaries(db[ITEMS], summaries)
            counts["published_at_conflicts"] += sum(summary.published_at_conflict for summary in summaries)
    yield dict(counts)


class StoreObservationsStep:
    """Spark-backed STORE_OBSERVATIONS step handler."""

    def __init__(self, settings: Settings, spark: SparkProvider) -> None:
        """Wire dependencies.

        Args:
            settings: Processor settings.
            spark: Shared Spark session provider with per-job cancellation groups.
        """

        self._settings = settings
        self._spark = spark

    def __call__(self, job_input: JobInput, context: StepContext) -> StepResult:
        """Store observations from the sealed ranges, then recompute touched items.

        Args:
            job_input: Sealed offsets and parameters (the analysis window bounds the age of stored posts).
            context: Job context; cancellation stops Spark through the job group.

        Returns:
            Counters: records_read, accepted, replayed, rejected_<CODE> (broken records),
            skipped and skipped_<reason>_<source> (valid but unusable posts), items_written, published_at_conflicts.
        """

        ranges = [OffsetRange.from_dict(r.model_dump()) for r in job_input.offsets or []]
        readable = [r for r in ranges if not r.is_empty]
        target = self._settings.mongo
        totals: dict[str, int] = {"records_read": 0, "accepted": 0, "replayed": 0, "skipped": 0, "items_written": 0, "published_at_conflicts": 0}
        if not readable:
            return StepResult(totals)
        with self._spark.job(context.job_id) as spark:
            frame = read_kafka_ranges(spark, self._settings.kafka_bootstrap_servers, readable)
            parts = frame.rdd.mapPartitions(partial(
                ingest_partition, target=target, run_id=context.run_id,
                max_age=timedelta(hours=job_input.parameters.cluster_window_hours))).collect()
            ingest_counts = {**totals, **merge_counts(parts)}
            if ingest_counts["records_read"] > 0 and ingest_counts["accepted"] == 0 and ingest_counts["replayed"] == ingest_counts["records_read"]:
                logger.warning(
                    "all sealed records were counted as replayed; verify Kafka offset reset or duplicate keys",
                    extra={
                        "run_id": context.run_id,
                        "step": "STORE_OBSERVATIONS",
                        "records_read": ingest_counts["records_read"],
                        "replayed": ingest_counts["replayed"],
                    },
                )
            context.report_progress(ingest_counts)
            context.checkpoint()
            with connect(target) as client:
                item_ids = item_ids_in_ranges(client[target.database][OBSERVATIONS], readable)
            if item_ids:
                slices = slice_count(len(item_ids), spark.sparkContext.defaultParallelism)
                parts += spark.sparkContext.parallelize(item_ids, slices).mapPartitions(
                    partial(summarize_partition, target=target)).collect()
        return StepResult({**totals, **merge_counts(parts)})
