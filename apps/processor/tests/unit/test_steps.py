"""Unit tests for offset sealing, the Spark provider, settings and batching helpers."""

from __future__ import annotations

import unittest
from datetime import datetime, timezone

from trend_processor.config import Settings
from trend_processor.offsets import OffsetRange
from trend_processor.spark import SparkProvider
from trend_processor.steps.base import StepContext
from trend_processor.steps.batching import chunked, merge_counts, slice_count
from trend_processor.steps.seal_input import SealInputStep, plan_offset_ranges
from trend_processor.worker.schemas import JobInput

SETTINGS = Settings.from_env({"PROCESSOR_MONGODB_URI": "mongodb://m", "KAFKA_BOOTSTRAP_SERVERS": "kafka:9092"})


class FakeWatermarks:
    """Static Kafka watermarks."""

    def __init__(self, marks: dict) -> None:
        """Store watermarks."""

        self.marks = marks

    def watermarks(self, topics: tuple[str, ...]) -> dict:
        """Return stored watermarks."""

        return dict(self.marks)


class SealInputTests(unittest.TestCase):
    """Offset planning and the SEAL_INPUT step output."""

    def test_plan_continues_from_previous_run(self) -> None:
        """First run starts at low watermark; later runs continue from previous end."""

        marks = {("raw-news", 0): (0, 10), ("raw-news", 1): (5, 5), ("raw-tiktok", 0): (0, 7)}
        ranges, warnings = plan_offset_ranges(marks, [OffsetRange("raw-news", 0, 0, 4)])
        self.assertEqual(ranges, [OffsetRange("raw-news", 0, 4, 10), OffsetRange("raw-news", 1, 5, 5),
                                  OffsetRange("raw-tiktok", 0, 0, 7)])
        self.assertTrue(ranges[1].is_empty)
        self.assertEqual(warnings, {"expired_records": 0, "offset_resets": 0})

    def test_plan_counts_expired_and_reset_offsets(self) -> None:
        """Expired records are skipped and counted; a reset topic restarts at low."""

        marks = {("raw-news", 0): (100, 120), ("raw-news", 1): (0, 3)}
        previous = [OffsetRange("raw-news", 0, 0, 90), OffsetRange("raw-news", 1, 0, 50)]
        ranges, warnings = plan_offset_ranges(marks, previous)
        self.assertEqual(ranges, [OffsetRange("raw-news", 0, 100, 120), OffsetRange("raw-news", 1, 0, 3)])
        self.assertEqual(warnings, {"expired_records": 10, "offset_resets": 1})

    def test_step_outputs_sealed_offsets_from_backend_input(self) -> None:
        """INGEST sealing continues from the previous offsets supplied by the Backend."""

        clock = lambda: datetime(2026, 11, 4, 12, tzinfo=timezone.utc)
        step = SealInputStep(FakeWatermarks({("raw-news", 0): (0, 5)}), ("raw-news",), clock)
        result = step(JobInput(kind="INGEST", previous_offsets=[{"topic": "raw-news", "partition": 0, "start_offset": 0, "end_offset": 2}]),
                      StepContext(job_id="j", run_id="r"))
        self.assertEqual(result.output, {"offsets": [{"topic": "raw-news", "partition": 0, "start_offset": 2, "end_offset": 5}],
                                         "evaluated_at": "2026-11-04T12:00:00Z"})
        self.assertEqual(result.counts["records_sealed"], 3)

    def test_reprocess_seal_echoes_criteria(self) -> None:
        """REPROCESS sealing returns the validated window and its evaluation time."""

        criteria = {"sources": ["news"], "last_seen_from": "2026-11-01T00:00:00Z", "last_seen_until": "2026-11-02T00:00:00Z"}
        result = SealInputStep(FakeWatermarks({}), ()).__call__(JobInput(kind="REPROCESS", criteria=criteria), StepContext(job_id="j", run_id="r"))
        self.assertEqual(result.output["criteria"]["sources"], ["news"])
        self.assertTrue(result.output["evaluated_at"].endswith("Z"))


class FakeContext:
    """Records job-group calls of a fake SparkContext."""

    def __init__(self) -> None:
        """Start without calls."""

        self.groups: list[str] = []
        self.cancelled: list[str] = []

    def setJobGroup(self, group: str, _description: str, interruptOnCancel: bool = False) -> None:
        """Record the job group."""

        self.groups.append(group)

    def cancelJobGroup(self, group: str) -> None:
        """Record cancellation."""

        self.cancelled.append(group)


class FakeSession:
    """Minimal SparkSession stand-in."""

    def __init__(self) -> None:
        """Create the fake context."""

        self.sparkContext = FakeContext()
        self.stopped = False

    def stop(self) -> None:
        """Mark stopped."""

        self.stopped = True


class SparkProviderTests(unittest.TestCase):
    """Lazy creation, per-job groups, cancellation and idle shutdown."""

    def test_lifecycle(self) -> None:
        """One session is reused, tagged per job, cancellable and stopped only when idle."""

        now = [0.0]
        sessions: list[FakeSession] = []
        provider = SparkProvider(SETTINGS, 300, factory=lambda _s: sessions.append(FakeSession()) or sessions[-1], clock=lambda: now[0])
        provider.cancel("nothing-yet")
        self.assertFalse(provider.stop_if_idle())
        with provider.job("job-1") as session:
            now[0] = 1000
            self.assertFalse(provider.stop_if_idle())
            provider.cancel("job-1")
        with provider.job("job-2") as again:
            self.assertIs(again, session)
        self.assertEqual(session.sparkContext.groups, ["job-1", "job-2"])
        self.assertEqual(session.sparkContext.cancelled, ["job-1"])
        now[0] = 1200
        self.assertFalse(provider.stop_if_idle())
        now[0] = 1301
        self.assertTrue(provider.stop_if_idle())
        self.assertTrue(session.stopped)
        with provider.job("job-3"):
            pass
        self.assertEqual(len(sessions), 2)
        provider.stop()
        self.assertTrue(sessions[1].stopped)


class HelperTests(unittest.TestCase):
    """Settings parsing and batching helpers."""

    def test_settings_require_connection_values(self) -> None:
        """Missing URIs fail without echoing values; defaults apply otherwise."""

        with self.assertRaisesRegex(ValueError, "PROCESSOR_MONGODB_URI"):
            Settings.from_env({"KAFKA_BOOTSTRAP_SERVERS": "kafka:9092"})
        settings = Settings.from_env({"PROCESSOR_MONGODB_URI": "mongodb://m", "KAFKA_BOOTSTRAP_SERVERS": "kafka:9092"})
        self.assertEqual(settings.raw_topics, ("raw-threads", "raw-tiktok", "raw-youtube", "raw-news", "raw-facebook"))
        self.assertEqual((settings.spark_master, settings.mongo.batch_size), ("local[*]", 500))
        with self.assertRaisesRegex(ValueError, "PROCESSOR_WRITE_BATCH_SIZE"):
            Settings.from_env({"PROCESSOR_MONGODB_URI": "m", "KAFKA_BOOTSTRAP_SERVERS": "k", "PROCESSOR_WRITE_BATCH_SIZE": "0"})

    def test_batching_helpers(self) -> None:
        """Chunks, counter merging and slice sizing behave at the edges."""

        self.assertEqual(list(chunked(range(5), 2)), [[0, 1], [2, 3], [4]])
        self.assertEqual(list(chunked([], 3)), [])
        self.assertEqual(merge_counts([{"b": 1, "a": 2}, {"a": 3}]), {"a": 5, "b": 1})
        self.assertEqual((slice_count(1, 8), slice_count(100, 4), slice_count(5, 0)), (1, 8, 2))



if __name__ == "__main__":
    unittest.main()
