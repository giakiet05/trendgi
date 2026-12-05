"""Target ledger: known targets re-read a shorter window, unknown ones the full window."""

from __future__ import annotations

import json
import os
import tempfile
import threading
import unittest
from datetime import datetime, timedelta, timezone
from pathlib import Path
from unittest.mock import patch

from scraper_shared.ledger import OVERLAP_HOURS, TargetLedger

NOW = datetime(2026, 12, 5, 12, tzinfo=timezone.utc)


class TargetLedgerTest(unittest.TestCase):
    """Window arithmetic, persistence and failure tolerance."""

    def setUp(self) -> None:
        self.directory = tempfile.TemporaryDirectory()
        self.path = Path(self.directory.name) / "target-ledger.json"

    def tearDown(self) -> None:
        self.directory.cleanup()

    def test_unknown_target_reads_the_full_window(self) -> None:
        ledger = TargetLedger(self.path)
        self.assertEqual(ledger.max_age_hours("vtv24", 168, NOW), 168)

    def test_recent_success_reads_only_the_refresh_window(self) -> None:
        ledger = TargetLedger(self.path, refresh_hours=24)
        ledger.record(["vtv24"], NOW - timedelta(hours=6))
        self.assertEqual(ledger.max_age_hours("vtv24", 168, NOW), 24)

    def test_old_success_reads_since_it_plus_overlap(self) -> None:
        ledger = TargetLedger(self.path, refresh_hours=24)
        ledger.record(["vtv24"], NOW - timedelta(hours=40))
        self.assertEqual(ledger.max_age_hours("vtv24", 168, NOW), 40 + 1 + OVERLAP_HOURS)

    def test_window_never_exceeds_the_configured_maximum(self) -> None:
        ledger = TargetLedger(self.path, refresh_hours=24)
        ledger.record(["vtv24"], NOW - timedelta(days=30))
        self.assertEqual(ledger.max_age_hours("vtv24", 168, NOW), 168)

    def test_unlimited_maximum_still_gets_a_window_for_known_targets(self) -> None:
        ledger = TargetLedger(self.path, refresh_hours=24)
        ledger.record(["vnexpress"], NOW - timedelta(hours=6))
        self.assertEqual(ledger.max_age_hours("vnexpress", 0, NOW), 24)
        self.assertEqual(ledger.max_age_hours("tuoitre", 0, NOW), 0)

    def test_records_persist_and_never_move_backwards(self) -> None:
        TargetLedger(self.path).record(["a", "b"], NOW)
        reloaded = TargetLedger(self.path)
        reloaded.record(["a"], NOW - timedelta(hours=12))
        stored = json.loads(self.path.read_text(encoding="utf-8"))
        self.assertEqual(datetime.fromisoformat(stored["a"]), NOW)
        self.assertEqual(set(stored), {"a", "b"})

    def test_disabled_ledger_keeps_the_full_window_and_writes_nothing(self) -> None:
        for ledger in (TargetLedger(None), TargetLedger(self.path, refresh_hours=0)):
            ledger.record(["a"], NOW)
            self.assertFalse(ledger.enabled)
            self.assertEqual(ledger.max_age_hours("a", 168, NOW), 168)
        self.assertFalse(self.path.exists())

    def test_corrupt_file_starts_empty(self) -> None:
        self.path.write_text("{not json", encoding="utf-8")
        ledger = TargetLedger(self.path)
        with self.assertLogs("scraper.ledger", "WARNING"):
            self.assertEqual(ledger.max_age_hours("a", 168, NOW), 168)
        ledger.record(["a"], NOW)
        self.assertIn("a", json.loads(self.path.read_text(encoding="utf-8")))

    def test_unparseable_entries_are_ignored(self) -> None:
        self.path.write_text(json.dumps({"a": "yesterday", "b": (NOW - timedelta(hours=1)).isoformat()}), encoding="utf-8")
        ledger = TargetLedger(self.path)
        self.assertEqual(ledger.max_age_hours("a", 168, NOW), 168)
        self.assertEqual(ledger.max_age_hours("b", 168, NOW), 24)

    def test_write_failure_is_logged_not_raised(self) -> None:
        ledger = TargetLedger(Path(self.directory.name) / "missing" / "ledger.json")
        with self.assertLogs("scraper.ledger", "WARNING"):
            ledger.record(["a"], NOW)
        self.assertEqual(ledger.max_age_hours("a", 168, NOW), 24)

    def test_concurrent_records_keep_every_target(self) -> None:
        ledger = TargetLedger(self.path)
        threads = [threading.Thread(target=ledger.record, args=([f"t{index}"], NOW)) for index in range(20)]
        for thread in threads:
            thread.start()
        for thread in threads:
            thread.join()
        self.assertEqual(len(json.loads(self.path.read_text(encoding="utf-8"))), 20)

    def test_construction_reads_no_file(self) -> None:
        self.path.write_text(json.dumps({"a": NOW.isoformat()}), encoding="utf-8")
        with patch("pathlib.Path.read_text", side_effect=AssertionError("read at startup")):
            ledger = TargetLedger(self.path)
        self.assertEqual(ledger.max_age_hours("a", 168, NOW + timedelta(hours=1)), 24)

    def test_negative_refresh_is_rejected(self) -> None:
        with self.assertRaises(ValueError):
            TargetLedger(self.path, refresh_hours=-1)


class FromEnvironmentTest(unittest.TestCase):
    """Environment wiring keeps local runs without the volume unchanged."""

    def test_missing_directory_disables_the_ledger(self) -> None:
        with patch.dict(os.environ, {"SCRAPER_LEDGER_PATH": "/nonexistent-dir/ledger.json"}):
            with self.assertLogs("scraper.ledger", "WARNING"):
                self.assertFalse(TargetLedger.from_environment().enabled)

    def test_existing_directory_and_hours_are_used(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            path = str(Path(directory) / "ledger.json")
            with patch.dict(os.environ, {"SCRAPER_LEDGER_PATH": path, "SCRAPER_REFRESH_HOURS": "12"}):
                ledger = TargetLedger.from_environment()
        self.assertTrue(ledger.enabled)
        self.assertEqual(ledger.refresh_hours, 12)

    def test_empty_path_or_zero_hours_disable_it(self) -> None:
        with patch.dict(os.environ, {"SCRAPER_LEDGER_PATH": ""}):
            self.assertFalse(TargetLedger.from_environment().enabled)
        with tempfile.TemporaryDirectory() as directory:
            with patch.dict(os.environ, {"SCRAPER_LEDGER_PATH": str(Path(directory) / "l.json"), "SCRAPER_REFRESH_HOURS": "0"}):
                self.assertFalse(TargetLedger.from_environment().enabled)

    def test_invalid_hours_are_rejected(self) -> None:
        with patch.dict(os.environ, {"SCRAPER_REFRESH_HOURS": "soon"}):
            with self.assertRaises(ValueError):
                TargetLedger.from_environment()


if __name__ == "__main__":
    unittest.main()
