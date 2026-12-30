"""Composition root: wire step handlers, Spark and the job manager into a worker runtime."""

from __future__ import annotations

import logging

from trend_processor.config import Settings
from trend_processor.preprocessing.compose import PREPROCESSING_VERSION
from trend_processor.spark import SparkProvider
from trend_processor.steps.analyze_topics import AnalyzeTopicsStep
from trend_processor.steps.build_documents import BuildDocumentsStep
from trend_processor.steps.cluster_documents import ClusterDocumentsStep
from trend_processor.steps.detect_trends import DetectTrendsStep
from trend_processor.steps.embed_documents import EmbedDocumentsStep
from trend_processor.steps.extract_ocr import ExtractOcrStep
from trend_processor.steps.filter_off_query import FilterOffQueryStep
from trend_processor.steps.match_topics import MatchTopicsStep
from trend_processor.steps.review_topics import ReviewTopicsStep
from trend_processor.steps.seal_input import SealInputStep
from trend_processor.steps.select_documents import SelectDocumentsStep
from trend_processor.steps.store_observations import StoreObservationsStep
from trend_processor.steps.update_trends import UpdateTrendsStep
from trend_processor.storage.kafka_offsets import KafkaWatermarks
from trend_processor.storage.mongo import connect, ensure_indexes
from trend_processor.storage.processing import ensure_processing_indexes
from trend_processor.storage.run_logs import ensure_run_log_indexes, pipeline_run_log
from trend_processor.worker.api import WorkerRuntime
from trend_processor.worker.jobs import JobManager
from trend_processor.worker.schemas import JobStep

logger = logging.getLogger("trend_processor.app")


def build_runtime(settings: Settings) -> WorkerRuntime:
    """Create indexes and wire handlers, Spark and the job manager.

    Args:
        settings: Processor settings.

    Returns:
        Runtime whose `close()` stops Spark and closes MongoDB.

    Raises:
        pymongo.errors.PyMongoError: MongoDB is unreachable or index creation failed.
    """

    client = connect(settings.mongo)
    ensure_indexes(client[settings.mongo.database])
    ensure_processing_indexes(client[settings.mongo.database])
    ensure_run_log_indexes(client[settings.mongo.database])
    kafka = KafkaWatermarks(settings.kafka_bootstrap_servers, settings.kafka_timeout_seconds)
    spark = SparkProvider(settings, settings.spark_idle_seconds)
    manager = JobManager({
        JobStep.SEAL_INPUT: SealInputStep(kafka, settings.raw_topics),
        JobStep.STORE_OBSERVATIONS: StoreObservationsStep(settings, spark),
        JobStep.EXTRACT_OCR: ExtractOcrStep(settings),
        JobStep.BUILD_DOCUMENTS: BuildDocumentsStep(settings, spark),
        JobStep.SELECT_DOCUMENTS: SelectDocumentsStep(settings, spark=spark),
        JobStep.EMBED_DOCUMENTS: EmbedDocumentsStep(settings),
        JobStep.FILTER_OFF_QUERY: FilterOffQueryStep(settings, spark=spark),
        JobStep.CLUSTER_DOCUMENTS: ClusterDocumentsStep(settings),
        JobStep.MATCH_TOPICS: MatchTopicsStep(settings),
        JobStep.REVIEW_TOPICS: ReviewTopicsStep(settings),
        JobStep.ANALYZE_TOPICS: AnalyzeTopicsStep(settings),
        JobStep.DETECT_TRENDS: DetectTrendsStep(settings),
        JobStep.UPDATE_TRENDS: UpdateTrendsStep(settings),
    }, PREPROCESSING_VERSION, on_cancel=spark.cancel, on_idle=spark.stop_if_idle,
       run_log=pipeline_run_log(client[settings.mongo.database]))

    def check_dependencies() -> list[str]:
        """Return names of unreachable dependencies."""

        unavailable = []
        try:
            client.admin.command("ping")
        except Exception:
            logger.warning("readiness: mongodb unavailable", exc_info=True)
            unavailable.append("mongodb")
        try:
            kafka.ping()
        except Exception:
            logger.warning("readiness: kafka unavailable", exc_info=True)
            unavailable.append("kafka")
        return unavailable

    def close() -> None:
        """Stop Spark, then close MongoDB; a failing stop does not block the close."""

        try:
            spark.stop()
        except Exception:
            logger.warning("spark session did not stop cleanly", exc_info=True)
        client.close()

    return WorkerRuntime(manager=manager, version=PREPROCESSING_VERSION, check_dependencies=check_dependencies, close=close,
                         watermarks=lambda: kafka.watermarks(settings.raw_topics),
                         offsets_at=lambda target: kafka.offsets_at(settings.raw_topics, target),
                         llm=settings.llm.describe() if settings.llm else None)
