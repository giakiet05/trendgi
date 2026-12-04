"""Unit tests for twelve-factor configuration."""

from __future__ import annotations

import io
import logging
import os
import tempfile
import unittest
from contextlib import redirect_stdout
from unittest.mock import patch

from trend_processor.__main__ import main
from trend_processor.config import Settings, parse_spark_conf
from trend_processor.logs import log_level_from_env

BASE_ENV = {"PROCESSOR_MONGODB_URI": "mongodb://m", "KAFKA_BOOTSTRAP_SERVERS": "kafka:9092"}


class ConfigTests(unittest.TestCase):
    """Operational knobs come from the environment and are validated."""

    def test_spark_conf_pairs(self) -> None:
        """Semicolon-separated spark.* pairs keep order and tolerate whitespace."""

        self.assertEqual(parse_spark_conf(" spark.driver.memory=4g ; spark.executor.cores=2;"),
                         (("spark.driver.memory", "4g"), ("spark.executor.cores", "2")))
        self.assertEqual(parse_spark_conf(""), ())
        self.assertEqual(parse_spark_conf("spark.executor.extraJavaOptions=-Da=b -Dc=d"),
                         (("spark.executor.extraJavaOptions", "-Da=b -Dc=d"),))

    def test_spark_conf_rejects_bad_entries(self) -> None:
        """Malformed, non-spark and repeated keys are rejected."""

        for value in ("spark.driver.memory", "driver.memory=4g", "spark.a=1;spark.a=2", "spark.a="):
            with self.subTest(value=value), self.assertRaises(ValueError):
                parse_spark_conf(value)

    def test_timeouts_and_spark_conf_from_env(self) -> None:
        """Timeouts default sensibly and are overridable; Spark conf flows into settings."""

        defaults = Settings.from_env(BASE_ENV)
        self.assertEqual((defaults.mongo.timeout_ms, defaults.kafka_timeout_seconds, defaults.spark_conf), (10000, 10, ()))
        self.assertEqual((defaults.http_port, defaults.spark_idle_seconds), (8000, 300))
        with self.assertRaisesRegex(ValueError, "PROCESSOR_SPARK_IDLE_SECONDS"):
            Settings.from_env({**BASE_ENV, "PROCESSOR_SPARK_IDLE_SECONDS": "0"})
        custom = Settings.from_env({**BASE_ENV, "PROCESSOR_MONGODB_TIMEOUT_MS": "2500", "PROCESSOR_KAFKA_TIMEOUT_SECONDS": "3",
                                    "PROCESSOR_SPARK_CONF": "spark.executor.memory=2g"})
        self.assertEqual((custom.mongo.timeout_ms, custom.kafka_timeout_seconds), (2500, 3))
        self.assertEqual(custom.spark_conf, (("spark.executor.memory", "2g"),))
        with self.assertRaisesRegex(ValueError, "PROCESSOR_MONGODB_TIMEOUT_MS"):
            Settings.from_env({**BASE_ENV, "PROCESSOR_MONGODB_TIMEOUT_MS": "-1"})

    def test_log_level(self) -> None:
        """Level names are case-insensitive; unknown names are rejected and the CLI exits 2."""

        self.assertEqual(log_level_from_env({}), logging.INFO)
        self.assertEqual(log_level_from_env({"PROCESSOR_LOG_LEVEL": "debug"}), logging.DEBUG)
        with self.assertRaises(ValueError):
            log_level_from_env({"PROCESSOR_LOG_LEVEL": "LOUD"})
        with patch.dict(os.environ, {"PROCESSOR_LOG_LEVEL": "LOUD"}), redirect_stdout(io.StringIO()):
            self.assertEqual(main(["serve"]), 2)


    def test_transcript_import_requires_the_configured_database_name(self) -> None:
        """A wrong --confirm-database exits 2 before MongoDB is touched; the right one imports."""

        from types import SimpleNamespace

        settings = SimpleNamespace(mongo=SimpleNamespace(database="trend_detection"))
        with tempfile.NamedTemporaryFile(suffix=".jsonl") as backfill, \
                patch("trend_processor.config.Settings.from_env", return_value=settings), \
                patch("trend_processor.transcript_backfill.import_transcripts", return_value={"inserted": 0}) as run, \
                redirect_stdout(io.StringIO()):
            self.assertEqual(main(["import-transcripts", "--file", backfill.name, "--confirm-database", "lab"]), 2)
            run.assert_not_called()
            self.assertEqual(main(["import-transcripts", "--file", backfill.name, "--confirm-database", "trend_detection",
                                   "--dry-run"]), 0)
            self.assertTrue(run.call_args.kwargs["dry_run"])

    def test_projection_upgrade_uses_the_frozen_map_without_rebuilding_clustering(self) -> None:
        """The CLI upgrade dispatches only the display-coordinate operation."""
        from types import SimpleNamespace

        settings = SimpleNamespace(mongo=SimpleNamespace(database="test"))
        with patch("trend_processor.config.Settings.from_env", return_value=settings), \
             patch("trend_processor.storage.mongo.connect"), \
             patch("trend_processor.cluster_map_admin.upgrade_cluster_map_projections",
                   return_value={"sampled_documents": 2, "lineage_available": True}) as upgrade, \
             patch("trend_processor.cluster_map_admin.backfill_cluster_map") as rebuild, \
             redirect_stdout(io.StringIO()):
            self.assertEqual(main(["backfill-cluster-map", "--run-id", "run", "--update-projections"]), 0)
            self.assertEqual(upgrade.call_args.args[1:], (settings, "run"))
            rebuild.assert_not_called()

    def test_projection_upgrade_rejects_clustering_replay(self) -> None:
        """Display-only upgrades reject replay before either operation can change stored data."""
        from types import SimpleNamespace

        settings = SimpleNamespace(mongo=SimpleNamespace(database="test"))
        with patch("trend_processor.config.Settings.from_env", return_value=settings), \
             patch("trend_processor.storage.mongo.connect"), \
             patch("trend_processor.cluster_map_admin.upgrade_cluster_map_projections") as upgrade, \
             patch("trend_processor.cluster_map_admin.backfill_cluster_map") as rebuild, \
             redirect_stdout(io.StringIO()):
            self.assertEqual(main(["backfill-cluster-map", "--run-id", "run", "--update-projections", "--replay-stages"]), 1)
            upgrade.assert_not_called()
            rebuild.assert_not_called()


if __name__ == "__main__":
    unittest.main()
