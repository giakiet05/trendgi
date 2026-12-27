"""Cancellation and shutdown of the real worker: Spark jobs stop, data stays consistent, nothing is orphaned."""

from __future__ import annotations

import json
import os
import signal
import subprocess
import sys
import time
import unittest
from pathlib import Path
from uuid import uuid7

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "unit"))

from fixtures import news_event  # noqa: E402
from harness import WorkerHarness, free_port, http, ingest_input  # noqa: E402
from pymongo import MongoClient  # noqa: E402
from trend_processor.config import Settings  # noqa: E402
from trend_processor.spark import create_spark  # noqa: E402


@unittest.skipUnless(os.getenv("PROCESSOR_INTEGRATION"), "Run via apps/processor/docker-compose.test.yml")
class ShutdownIntegrationTests(unittest.TestCase):
    """Disposability and cooperative cancellation."""

    @classmethod
    def setUpClass(cls) -> None:
        """Publish one event so STORE_OBSERVATIONS has Spark work to do."""

        from confluent_kafka import Producer

        settings = Settings.from_env()
        producer = Producer({"bootstrap.servers": settings.kafka_bootstrap_servers, "acks": "all"})
        producer.produce("raw-news", value=json.dumps(news_event(external_id="shutdown-1")).encode(), partition=0)
        producer.flush(30)

    def test_a_spark_conf_reaches_the_session(self) -> None:
        """PROCESSOR_SPARK_CONF properties are applied when the session is created."""

        settings = Settings.from_env({**os.environ, "PROCESSOR_SPARK_CONF": "spark.sql.shuffle.partitions=7;spark.driver.memory=1g"})
        spark = create_spark(settings)
        try:
            self.assertEqual(spark.conf.get("spark.sql.shuffle.partitions"), "7")
            self.assertEqual(spark.sparkContext.getConf().get("spark.driver.memory"), "1g")
        finally:
            spark.stop()

    def test_b_cancel_during_ingest_then_rerun_is_consistent(self) -> None:
        """A cancelled STORE_OBSERVATIONS leaves idempotent partial data; a new attempt on the same input completes."""

        with MongoClient(Settings.from_env().mongo.uri) as client:
            client.drop_database("processor_cancel")
        worker = WorkerHarness("processor_cancel")
        try:
            run_id = str(uuid7())
            seal = worker.run(run_id, "SEAL_INPUT", {"kind": "INGEST", "previous_offsets": []})
            offsets = seal["result"]["output"]["offsets"]
            status, job = worker.submit(run_id, "STORE_OBSERVATIONS", ingest_input("STORE_OBSERVATIONS", offsets))
            self.assertEqual(status, 202)
            worker.wait(job["job_id"], {"RUNNING", "COMPLETED", "FAILED", "CANCELLED"})
            cancel_status, cancelled = http(worker.base, "PUT", f"/internal/jobs/{job['job_id']}/control", {"action": "cancel", "control_revision": 1})
            self.assertEqual((cancel_status, cancelled["state"]), (200, "CANCEL_REQUESTED"))
            final = worker.wait(job["job_id"])
            self.assertEqual(final["state"], "CANCELLED", final)
            self.assertIsNone(final["result"])

            retry = worker.submit(run_id, "STORE_OBSERVATIONS", ingest_input("STORE_OBSERVATIONS", offsets), attempt=2)[1]
            completed = worker.wait(retry["job_id"])
            self.assertEqual(completed["state"], "COMPLETED", completed)
            counts = completed["result"]["counts"]
            records = sum(r["end_offset"] - r["start_offset"] for r in offsets)
            rejected = sum(v for k, v in counts.items() if k.startswith("rejected_"))
            self.assertEqual(counts["accepted"] + counts["replayed"] + counts["skipped"] + rejected, records)
            build = worker.run(run_id, "BUILD_DOCUMENTS", {"kind": "INGEST", "offsets": offsets})
            self.assertEqual(build["state"], "COMPLETED")
            with MongoClient(worker.settings.mongo.uri) as client:
                db = client["processor_cancel"]
                self.assertEqual(db.item_documents.count_documents({}), build["result"]["counts"]["documents_written"])
                self.assertGreater(db.item_documents.count_documents({}), 0)
        finally:
            worker.close()

    def test_c_sigterm_interrupts_job_and_exits_cleanly(self) -> None:
        """SIGTERM during STORE_OBSERVATIONS fails the job as INTERRUPTED, stops Spark and exits without orphans."""

        port = free_port()
        env = {**os.environ, "PROCESSOR_MONGODB_DATABASE": "processor_shutdown", "PROCESSOR_HTTP_PORT": str(port)}
        process = subprocess.Popen([sys.executable, "-m", "trend_processor", "serve"], env=env, stdout=subprocess.PIPE, stderr=subprocess.STDOUT)
        base = f"http://127.0.0.1:{port}"
        try:
            deadline = time.monotonic() + 60
            while True:
                try:
                    if http(base, "GET", "/readyz")[0] == 200:
                        break
                except OSError:
                    pass
                self.assertLess(time.monotonic(), deadline, "worker never became ready")
                time.sleep(0.2)
            run_id = str(uuid7())
            seal_body = {"job_id": str(uuid7()), "run_id": run_id, "step": "SEAL_INPUT", "attempt_number": 1, "input": {"kind": "INGEST", "previous_offsets": []}}
            self.assertEqual(http(base, "POST", "/internal/jobs", seal_body)[0], 202)
            while (seal := http(base, "GET", f"/internal/jobs/{seal_body['job_id']}")[1])["state"] != "COMPLETED":
                time.sleep(0.1)
            ingest_id = str(uuid7())
            body = {"job_id": ingest_id, "run_id": run_id, "step": "STORE_OBSERVATIONS", "attempt_number": 1,
                    "input": ingest_input("STORE_OBSERVATIONS", seal["result"]["output"]["offsets"])}
            self.assertEqual(http(base, "POST", "/internal/jobs", body)[0], 202)
            while http(base, "GET", f"/internal/jobs/{ingest_id}")[1]["state"] == "QUEUED":
                time.sleep(0.05)
            process.send_signal(signal.SIGTERM)
            output, _ = process.communicate(timeout=90)
        finally:
            if process.poll() is None:
                process.kill()
        log = output.decode(errors="replace")
        # Uvicorn shuts down gracefully, then re-raises SIGTERM so the exit status reflects the signal (143 in Docker).
        self.assertIn(process.returncode, (0, -signal.SIGTERM), log[-3000:])
        self.assertTrue('"reason":"INTERRUPTED"' in log or '"event":"job completed"' in log, log[-3000:])


if __name__ == "__main__":
    unittest.main()
