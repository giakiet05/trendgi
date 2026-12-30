"""Isolated Kafka -> STORE_OBSERVATIONS -> BUILD_DOCUMENTS throughput benchmark in Docker."""

from __future__ import annotations

import json
import os
import resource
import sys
import time
from dataclasses import replace
from datetime import datetime, timedelta, timezone
from uuid import uuid7

from confluent_kafka import Producer
from confluent_kafka.admin import AdminClient, NewTopic
from pymongo import MongoClient

from trend_processor.config import Settings
from trend_processor.offsets import OffsetRange
from trend_processor.storage.kafka_offsets import KafkaWatermarks
from trend_processor.spark import SparkProvider
from trend_processor.steps.base import StepContext
from trend_processor.steps.build_documents import BuildDocumentsStep
from trend_processor.steps.seal_input import SealInputStep
from trend_processor.steps.store_observations import StoreObservationsStep
from trend_processor.storage.mongo import connect, ensure_indexes
from trend_processor.worker.schemas import JobInput, JobKind, ProcessingParameters

TOPIC = "raw-news"
DB_NAME = "perf_bench_ingest_tmp"
BATCH_SIZES = [1000, 5000, 10000]


def make_news_record(idx: int, batch_tag: str, base_time: datetime) -> bytes:
    """Create a realistic Vietnamese news record matching the scraper Kafka contract."""
    pub = (base_time - timedelta(minutes=idx % 360)).strftime("%Y-%m-%dT%H:%M:%SZ")
    col = base_time.strftime("%Y-%m-%dT%H:%M:%SZ")
    url = f"https://vnexpress.net/perf-{batch_tag}-{idx}"
    payload = {
        "schema_version": 2,
        "event_id": str(uuid7()),
        "source": "news",
        "content_type": "article",
        "external_id": url,
        "url": url,
        "published_at": pub,
        "collected_at": col,
        "author": {
            "external_id": "vnexpress",
            "username": None,
            "display_name": "VnExpress",
            "followers": None,
            "verified": None,
        },
        "discovery": {
            "method": "rss",
            "scope": "seed",
            "target": "https://vnexpress.net/rss",
            "query": None,
        },
        "content": {
            "title": f"Hội nghị kinh tế và chuyển đổi số năm 2026 ghi nhận bước tiến mới số {idx}",
            "text": (
                f"Bài viết phân tích chi tiết các diễn biến mới nhất về kinh tế vĩ mô, công nghệ AI "
                f"và thị trường trong nước tại sự kiện {batch_tag} lượt {idx}. Nhiều chuyên gia nhận định "
                f"xu hướng ứng dụng dữ liệu lớn trong truyền thông tiếp tục tăng trưởng mạnh."
            ),
            "tags": ["kinhte", "congnghe", "vietnam"],
            "language": "vi",
            "thumbnail_url": None,
            "duration_seconds": None,
            "media": None,
            "media_completeness": "UNKNOWN",
        },
        "metrics": None,
        "source_specific": {},
    }
    return json.dumps(payload, ensure_ascii=False).encode("utf-8")


def main() -> None:
    bootstrap = os.environ["KAFKA_BOOTSTRAP_SERVERS"]
    mongo_uri = os.environ["PROCESSOR_MONGODB_URI"]

    # Ensure topic exists
    admin = AdminClient({"bootstrap.servers": bootstrap})
    futs = admin.create_topics([NewTopic(TOPIC, 2, 1)])
    for fut in futs.values():
        try:
            fut.result(timeout=15)
        except Exception as exc:
            if "TOPIC_ALREADY_EXISTS" not in str(exc):
                raise

    base_settings = Settings.from_env()
    settings = replace(
        base_settings,
        kafka_bootstrap_servers=bootstrap,
        raw_topics=(TOPIC,),
        mongo=replace(base_settings.mongo, uri=mongo_uri, database=DB_NAME),
    )

    client = MongoClient(mongo_uri, tz_aware=True)
    producer = Producer({"bootstrap.servers": bootstrap, "acks": "1", "linger.ms": 5, "batch.size": 65536})
    spark_provider = SparkProvider(settings, settings.spark_idle_seconds)
    offsets_src = KafkaWatermarks(bootstrap, settings.kafka_timeout_seconds)

    seal_step = SealInputStep(offsets_src, (TOPIC,))
    store_step = StoreObservationsStep(settings, spark_provider)
    build_step = BuildDocumentsStep(settings, spark_provider)

    # Capture current high watermarks so we only benchmark newly produced records
    wm = offsets_src.watermarks((TOPIC,))
    prev_ranges = [{"topic": t, "partition": p, "start_offset": hi, "end_offset": hi} for (t, p), (_lo, hi) in sorted(wm.items())]

    results = []
    base_time = datetime(2026, 12, 14, 12, 0, tzinfo=timezone.utc)

    try:
        for batch_n in BATCH_SIZES:
            client.drop_database(DB_NAME)
            db = client[DB_NAME]
            ensure_indexes(db)
            tag = f"b{batch_n}_{int(time.time())}"
            print(f"[start] batch={batch_n}", file=sys.stderr, flush=True)

            # 1. Produce to Kafka
            t0 = time.perf_counter()
            for i in range(batch_n):
                producer.produce(TOPIC, value=make_news_record(i, tag, base_time), partition=i % 2)
                if (i + 1) % 2000 == 0:
                    producer.poll(0)
            producer.flush(60)
            produce_s = time.perf_counter() - t0

            # 2. SEAL_INPUT
            run_id = str(uuid7())
            t0 = time.perf_counter()
            seal_ctx = StepContext(job_id=str(uuid7()), run_id=run_id)
            seal_in = JobInput(kind=JobKind.INGEST, previous_offsets=prev_ranges, parameters=ProcessingParameters())
            seal_res = seal_step(seal_in, seal_ctx)
            seal_s = time.perf_counter() - t0
            raw_offsets = (seal_res.output or {}).get("offsets") or []
            sealed_offsets = [
                r if isinstance(r, dict) else {"topic": r.topic, "partition": r.partition, "start_offset": r.start_offset, "end_offset": r.end_offset}
                for r in raw_offsets
            ]

            # Advance prev_ranges for next batch
            prev_ranges = [{"topic": r["topic"], "partition": r["partition"], "start_offset": r["end_offset"], "end_offset": r["end_offset"]} for r in sealed_offsets]

            # 3. STORE_OBSERVATIONS (Kafka -> Spark -> MongoDB)
            t0 = time.perf_counter()
            store_ctx = StepContext(job_id=str(uuid7()), run_id=run_id)
            store_in = JobInput(kind=JobKind.INGEST, offsets=sealed_offsets, parameters=ProcessingParameters())
            store_res = store_step(store_in, store_ctx)
            store_s = time.perf_counter() - t0

            # 4. BUILD_DOCUMENTS (MongoDB -> Spark -> item_documents)
            t0 = time.perf_counter()
            build_ctx = StepContext(job_id=str(uuid7()), run_id=run_id)
            build_in = JobInput(kind=JobKind.INGEST, offsets=sealed_offsets, parameters=ProcessingParameters())
            build_res = build_step(build_in, build_ctx)
            build_s = time.perf_counter() - t0

            total_ingest_s = seal_s + store_s + build_s
            peak_rss = round(resource.getrusage(resource.RUSAGE_SELF).ru_maxrss / 1024.0, 2)
            row = {
                "batch_size": batch_n,
                "produce_kafka_s": round(produce_s, 3),
                "produce_rate_per_s": round(batch_n / produce_s, 1) if produce_s > 0 else 0.0,
                "seal_input_s": round(seal_s, 3),
                "store_observations_s": round(store_s, 3),
                "store_rate_per_s": round(batch_n / store_s, 1) if store_s > 0 else 0.0,
                "build_documents_s": round(build_s, 3),
                "build_rate_per_s": round(batch_n / build_s, 1) if build_s > 0 else 0.0,
                "total_ingest_s": round(total_ingest_s, 3),
                "total_ingest_rate_per_s": round(batch_n / total_ingest_s, 1) if total_ingest_s > 0 else 0.0,
                "peak_rss_mib": peak_rss,
                "store_counts": dict(store_res.counts or {}),
                "build_counts": dict(build_res.counts or {}),
            }
            print(
                f"[done] batch={batch_n} produce={row['produce_rate_per_s']}/s "
                f"store={row['store_rate_per_s']}/s build={row['build_rate_per_s']}/s "
                f"total={row['total_ingest_rate_per_s']}/s ({row['total_ingest_s']}s)",
                file=sys.stderr,
                flush=True,
            )
            results.append(row)
    finally:
        client.drop_database(DB_NAME)
        client.close()
        spark_provider.stop()

    print(json.dumps({"batches": results}, indent=2, ensure_ascii=False))


if __name__ == "__main__":
    main()
