"""Unit tests for compare_runs using synthetic run exports."""

import json
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import compare_runs  # noqa: E402


def write_run(root: Path, name: str, model_id: str, rows: list[tuple[str, str | None, int]]) -> Path:
    """Create a minimal run directory with one export.

    Args:
        root: Parent directory.
        name: Run directory name.
        model_id: Encoder model ID stored in run.json.
        rows: (record_id, demo_group or None, topic) per document.

    Returns:
        Path to the run directory.
    """
    export_dir = root / name / "export-20261112T000000Z"
    export_dir.mkdir(parents=True)
    manifest = {"encoder": {"model_id": model_id, "max_sequence_length": 128},
                "embedding_seconds_including_model_load": 1.0, "embedding_cache_hit": False,
                "fit_seconds": 0.5, "hdbscan": {"min_cluster_size": 2}}
    (export_dir / "run.json").write_text(json.dumps(manifest), encoding="utf-8")
    with (export_dir / "documents.jsonl").open("w", encoding="utf-8") as stream:
        for record_id, group, topic in rows:
            raw = {"text": record_id} if group is None else {"text": record_id, "demo_group": group}
            stream.write(json.dumps({"record_id": record_id, "document": record_id, "raw_record": raw, "topic": topic}) + "\n")
    return root / name


class CompareRunsTests(unittest.TestCase):
    """Cover label scoring, outlier handling, agreement and input validation."""

    def setUp(self):
        """Create a temporary root for synthetic runs."""
        self.tmp = tempfile.TemporaryDirectory()
        self.root = Path(self.tmp.name)

    def tearDown(self):
        """Remove synthetic runs."""
        self.tmp.cleanup()

    def test_perfect_clustering_scores_one(self):
        """Assignments matching labels exactly give ARI and NMI of 1."""
        run = compare_runs.load_run(write_run(self.root, "a", "org/m", [("1", "x", 0), ("2", "x", 0), ("3", "y", 1), ("4", "y", 1)]))
        metrics = compare_runs.label_metrics(run)
        self.assertEqual(metrics["ari"], 1.0)
        self.assertEqual(metrics["nmi"], 1.0)
        self.assertEqual(run.name, "m")

    def test_merged_groups_lower_completeness_not_homogeneity(self):
        """Merging two labels into one topic keeps completeness 1 but drops homogeneity and ARI."""
        run = compare_runs.load_run(write_run(self.root, "a", "m", [("1", "x", 0), ("2", "x", 0), ("3", "y", 0), ("4", "y", 0)]))
        metrics = compare_runs.label_metrics(run)
        self.assertEqual(metrics["completeness"], 1.0)
        self.assertEqual(metrics["homogeneity"], 0.0)
        self.assertEqual(metrics["ari"], 0.0)

    def test_outliers_counted_in_structure(self):
        """Topic -1 is excluded from topic count and reported as outliers."""
        run = compare_runs.load_run(write_run(self.root, "a", "m", [("1", None, 0), ("2", None, -1), ("3", None, 0), ("4", None, 1)]))
        structure = compare_runs.structure_metrics(run)
        self.assertEqual(structure["topics"], 2)
        self.assertEqual(structure["outliers"], 1)
        self.assertEqual(structure["topic_sizes"], [2, 1])
        self.assertIsNone(compare_runs.label_metrics(run))

    def test_agreement_requires_same_documents(self):
        """Agreement fails loudly when runs clustered different documents."""
        first = compare_runs.load_run(write_run(self.root, "a", "m", [("1", None, 0), ("2", None, 1)]))
        second = compare_runs.load_run(write_run(self.root, "b", "m", [("1", None, 0), ("3", None, 1)]))
        with self.assertRaises(ValueError):
            compare_runs.agreement(first, second)

    def test_partial_labels_rejected(self):
        """A run where only some documents have labels is rejected."""
        run_dir = write_run(self.root, "a", "m", [("1", "x", 0), ("2", None, 0)])
        with self.assertRaises(ValueError):
            compare_runs.load_run(run_dir)

    def test_missing_export_rejected(self):
        """A run directory without export-* raises FileNotFoundError."""
        (self.root / "empty").mkdir()
        with self.assertRaises(FileNotFoundError):
            compare_runs.load_run(self.root / "empty")

    def test_compare_renders_markdown(self):
        """End-to-end comparison yields agreement and label rows in Markdown."""
        rows_a = [("1", "x", 0), ("2", "x", 0), ("3", "y", 1), ("4", "y", 1)]
        rows_b = [("1", "x", 0), ("2", "x", 0), ("3", "y", 0), ("4", "y", 0)]
        report = compare_runs.compare(write_run(self.root, "a", "base", rows_a), write_run(self.root, "b", "cand", rows_b))
        self.assertEqual(report["agreement_ari"], 0.0)
        markdown = compare_runs.render_markdown(report)
        self.assertIn("| ARI | 1.0 | 0.0 |", markdown)


if __name__ == "__main__":
    unittest.main()
