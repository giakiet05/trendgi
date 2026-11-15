"""Unit tests for the per-experiment summary of ground-truth reports."""

from __future__ import annotations

import json
import tempfile
import unittest
from pathlib import Path

from summarize import format_table, read_reports, summarize


def report(run_id: str, name: str | None, seed: int | None, f1: float, clusters: int = 3) -> dict:
    """Build a minimal report with the fields the summary reads."""

    return {"run_id": run_id, "lab": {"name": name, "seed": seed} if name else None,
            "run": {"macro": {"precision": 0.8, "recall": 0.9, "f1": f1},
                    "junk_clustered": {"weighted_rate": 0.3}, "target_unclustered": {"rate": 0.1},
                    "partition": {"ari": 0.8, "nmi": 0.9}, "clusters": [{}] * clusters}}


class SummarizeTests(unittest.TestCase):
    """Grouping by experiment and mean ± standard deviation."""

    def test_groups_seeds_and_keeps_single_runs(self) -> None:
        """Seeds of one experiment are averaged; a run without lab metadata is its own row."""

        rows = summarize([report("a", "baseline", 42, 0.80), report("b", "baseline", 43, 0.84, clusters=5),
                          report("c", None, None, 0.70)])
        self.assertEqual([row["name"] for row in rows], ["baseline", "c"])
        mean, deviation = rows[0]["F1"]
        self.assertAlmostEqual(mean, 0.82)
        self.assertAlmostEqual(deviation, 0.028284, places=5)
        self.assertEqual((rows[0]["seeds"], rows[0]["clusters"]), ([42, 43], 4.0))
        self.assertIsNone(rows[1]["F1"][1])
        table = format_table(rows)
        self.assertIn("0.820 ± 0.028", table)
        self.assertIn("| c | 1 |", table)

    def test_reads_files_and_directories(self) -> None:
        """Directories contribute every JSON report inside them."""

        with tempfile.TemporaryDirectory() as folder:
            directory = Path(folder)
            for index in range(2):
                (directory / f"r{index}.json").write_text(json.dumps(report(f"r{index}", "x", index, 0.8)), encoding="utf-8")
            self.assertEqual(len(read_reports([directory])), 2)
            self.assertEqual(len(read_reports([directory / "r0.json"])), 1)


if __name__ == "__main__":
    unittest.main()
