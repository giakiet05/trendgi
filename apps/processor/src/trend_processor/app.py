"""Composition root: assemble the execution service from settings."""

from __future__ import annotations

import logging
from dataclasses import dataclass, field

from pymongo import MongoClient
from pyspark.sql import SparkSession

from trend_processor.config import Settings
from trend_processor.execution.models import Step
from trend_processor.execution.service import ExecutionService
from trend_processor.signals import effective_error
from trend_processor.spark import create_spark
from trend_processor.steps.build_documents import BuildDocumentsStep
from trend_processor.steps.ingest import IngestStep
from trend_processor.steps.seal_input import SealInputStep
from trend_processor.storage.kafka_offsets import KafkaWatermarks
from trend_processor.storage.mongo import connect, ensure_indexes
from trend_processor.storage.runs import MongoRunRepository

logger = logging.getLogger("trend_processor.app")


@dataclass
class Application:
    """Wired service plus the resources it owns.

    Attributes:
        client: Driver MongoDB client.
        settings: Settings used for wiring.
        service: Execution service, set by `build_application`.
    """

    client: MongoClient
    settings: Settings
    service: ExecutionService = field(init=False)
    _spark: SparkSession | None = field(default=None, repr=False)

    def spark(self) -> SparkSession:
        """Return the Spark session, starting it on first use only."""

        if self._spark is None:
            self._spark = create_spark(self.settings)
        return self._spark

    def close(self) -> None:
        """Stop Spark (if started) and close the MongoDB client.

        Also stops a session whose creation completed but whose return was
        interrupted, so its JVM never outlives the process. A failing stop is
        logged and does not prevent closing MongoDB.
        """

        spark = self._spark or SparkSession.getActiveSession()
        self._spark = None
        if spark is not None:
            try:
                spark.stop()
            except Exception:
                logger.warning("spark session did not stop cleanly", exc_info=True)
        self.client.close()


def build_application(settings: Settings) -> Application:
    """Create indexes and wire repositories, step handlers and the service.

    Args:
        settings: Processor settings.

    Returns:
        Application; call `close()` when done.

    Raises:
        pymongo.errors.PyMongoError: MongoDB is unreachable or index creation failed.
    """

    client = connect(settings.mongo)
    db = client[settings.mongo.database]
    ensure_indexes(db)
    runs = MongoRunRepository(db)
    app = Application(client=client, settings=settings)
    watermarks = KafkaWatermarks(settings.kafka_bootstrap_servers, settings.kafka_timeout_seconds)
    app.service = ExecutionService(runs, {
        Step.SEAL_INPUT: SealInputStep(runs, watermarks, settings.raw_topics),
        Step.INGEST: IngestStep(settings, app.spark),
        Step.BUILD_DOCUMENTS: BuildDocumentsStep(settings, app.spark),
    }, error_cause=effective_error)
    return app
