"""Tests of the processor-independent parts of the prompt runner (plan v0.9 3.4 step 6)."""

from __future__ import annotations

import io
import json
import tempfile
import unittest
from datetime import datetime, timezone
from pathlib import Path

from run_prompts import done_ids, revive, run_all, select_items


class ReviveTests(unittest.TestCase):
    """Datetimes come back; other strings stay."""

    def test_iso_strings_become_datetimes_recursively(self) -> None:
        """Nested waves keep their timestamps as datetimes."""

        value = revive({"created_at": "2026-11-03T05:00:00+00:00", "waves": [{"peak_at": "2026-11-03T06:00:00+00:00", "wave": 1}]})
        self.assertEqual(value["created_at"], datetime(2026, 11, 3, 5, tzinfo=timezone.utc))
        self.assertEqual(value["waves"][0]["peak_at"], datetime(2026, 11, 3, 6, tzinfo=timezone.utc))
        self.assertEqual(value["waves"][0]["wave"], 1)

    def test_day_labels_and_text_stay_strings(self) -> None:
        """Topic day labels and post text are not dates."""

        self.assertEqual(revive({"published_at": "03/11", "text": "2026-11-03 là ngày bầu cử"}),
                         {"published_at": "03/11", "text": "2026-11-03 là ngày bầu cử"})


class SelectTests(unittest.TestCase):
    """Deterministic item selection."""

    RECORDS = ([{"item_id": "t1", "kind": "trend", "label": None}, {"item_id": "p1", "kind": "topic", "label": "ecco"}]
               + [{"item_id": f"n{i:02d}", "kind": "topic", "label": None} for i in range(10)])

    def test_keeps_trends_labeled_topics_and_sample(self) -> None:
        """All trends and labeled topics, plus the requested number of unlabeled ones."""

        selected = select_items(self.RECORDS, noise_sample=3)
        ids = [record["item_id"] for record in selected]
        self.assertEqual(ids[:2], ["t1", "p1"])
        self.assertEqual(len(ids), 5)

    def test_same_arguments_select_same_items(self) -> None:
        """Both prompt sides run on one item set."""

        first = {record["item_id"] for record in select_items(self.RECORDS, 3)}
        second = {record["item_id"] for record in select_items(list(reversed(self.RECORDS)), 3)}
        self.assertEqual(first, second)

    def test_sample_larger_than_pool(self) -> None:
        """Asking for more unlabeled topics than exist takes them all."""

        self.assertEqual(len(select_items(self.RECORDS, noise_sample=50)), 12)


class RunAllTests(unittest.TestCase):
    """Parallel run with per-item failure isolation."""

    def test_failures_are_counted_and_others_written(self) -> None:
        """One failing item does not stop the rest; usage is summed."""

        def work(record: dict) -> dict:
            if record["item_id"] == "bad":
                raise RuntimeError("boom")
            return {"item_id": record["item_id"], "output": {"usage": {"input_tokens": 10, "output_tokens": 2}}}

        out = io.StringIO()
        records = [{"item_id": "a", "kind": "topic"}, {"item_id": "bad", "kind": "topic"}, {"item_id": "b", "kind": "trend"}]
        with self.assertLogs("run_prompts", level="ERROR"):
            counts = run_all(records, work, out, concurrency=2)
        self.assertEqual((counts["ok"], counts["failed"], counts["input_tokens"]), (2, 1, 20))
        self.assertEqual(sorted(json.loads(line)["item_id"] for line in out.getvalue().splitlines()), ["a", "b"])


class DoneIdsTests(unittest.TestCase):
    """Resuming from an existing output file."""

    def test_missing_file_is_empty(self) -> None:
        """A first run has nothing done."""

        self.assertEqual(done_ids("/nonexistent/outputs.jsonl"), set())

    def test_reads_written_ids(self) -> None:
        """Written items are skipped on rerun."""

        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "out.jsonl"
            path.write_text('{"item_id": "a"}\n\n{"item_id": "b"}\n', encoding="utf-8")
            self.assertEqual(done_ids(str(path)), {"a", "b"})


if __name__ == "__main__":
    unittest.main()
