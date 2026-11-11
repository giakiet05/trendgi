"""SIGTERM during a real Spark ingest must fail the run, release the lock and allow a retry."""

from __future__ import annotations

import json
import os
import signal
import subprocess
import sys
import time
import unittest
from pathlib import Path

from pymongo import MongoClient

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "unit"))

from fixtures import news_event  # noqa: E402
from trend_processor.config import Settings  # noqa: E402
from trend_processor.spark import create_spark  # noqa: E402

DATABASE = "processor_shutdown"


@unittest.skipUnless(os.getenv("PROCESSOR_INTEGRATION"), "Run via apps/processor/docker-compose.test.yml")
class ShutdownIntegrationTests(unittest.TestCase):
    """Disposability: interrupted runs are recorded and resumable."""

    def test_a_spark_conf_reaches_the_session(self) -> None:
        """PROCESSOR_SPARK_CONF properties are applied when the session is created."""

        settings = Settings.from_env({**os.environ, "PROCESSOR_SPARK_CONF": "spark.sql.shuffle.partitions=7;spark.driver.memory=1g"})
        spark = create_spark(settings)
        try:
            self.assertEqual(spark.conf.get("spark.sql.shuffle.partitions"), "7")
            self.assertEqual(spark.sparkContext.getConf().get("spark.driver.memory"), "1g")
        finally:
            spark.stop()

    def test_b_sigterm_fails_run_releases_lock_and_retry_completes(self) -> None:
        """Kill the CLI while INGEST runs, then resume the same run with `retry`."""

        from confluent_kafka import Producer

        settings = Settings.from_env()
        producer = Producer({"bootstrap.servers": settings.kafka_bootstrap_servers, "acks": "all"})
        producer.produce("raw-news", value=json.dumps(news_event(external_id="shutdown-1")).encode(), partition=0)
        producer.flush(30)
        db = MongoClient(settings.mongo.uri, tz_aware=True)[DATABASE]
        db.client.drop_database(DATABASE)
        env = {**os.environ, "PROCESSOR_MONGODB_DATABASE": DATABASE}
        command = [sys.executable, "-m", "trend_processor"]

        process = subprocess.Popen([*command, "ingest"], env=env, stdout=subprocess.PIPE, stderr=subprocess.STDOUT)
        try:
            run = self._wait_for_running_ingest(db, process)
            process.send_signal(signal.SIGTERM)
            output, _ = process.communicate(timeout=60)
        finally:
            if process.poll() is None:
                process.kill()
        self.assertEqual(process.returncode, 128 + signal.SIGTERM, output.decode(errors="replace")[-2000:])

        failed = db.processing_runs.find_one({"_id": run["_id"]})
        self.assertEqual(failed["status"], "FAILED")
        self.assertNotIn("active", failed)
        attempt = [a for a in failed["step_attempts"] if a["step"] == "INGEST"][-1]
        self.assertEqual(attempt["status"], "FAILED")
        self.assertEqual(attempt["error"]["type"], "ProcessInterrupted")

        retried = subprocess.run([*command, "retry", run["_id"]], env=env, capture_output=True, timeout=300)
        self.assertEqual(retried.returncode, 0, retried.stdout.decode(errors="replace")[-2000:])
        completed = db.processing_runs.find_one({"_id": run["_id"]})
        self.assertEqual(completed["status"], "COMPLETED")
        self.assertEqual([a["attempt_number"] for a in completed["step_attempts"] if a["step"] == "INGEST"], [1, 2])
        self.assertGreaterEqual(db.item_documents.count_documents({}), 1)

    def _wait_for_running_ingest(self, db, process: subprocess.Popen) -> dict:
        """Poll until the run's INGEST attempt is RUNNING (Spark is starting or working)."""

        deadline = time.monotonic() + 120
        while time.monotonic() < deadline:
            self.assertIsNone(process.poll(), "CLI exited before INGEST started")
            run = db.processing_runs.find_one({"step_attempts": {"$elemMatch": {"step": "INGEST", "status": "RUNNING"}}})
            if run is not None:
                return run
            time.sleep(0.2)
        self.fail("INGEST never started")

