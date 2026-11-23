"""Unit tests for the experiment lab: target guards, overrides, UMAP cache and lab run documents."""

from __future__ import annotations

import tempfile
import unittest
from datetime import datetime, timezone
from pathlib import Path

import numpy as np
from trend_processor.config import MongoTarget
from trend_processor.lab import (
    LAB_DATABASE,
    TRANSCRIPT_TOPIC,
    CachingReducer,
    apply_overrides,
    check_lab_target,
    lab_run_document,
    lab_target,
    parse_overrides,
    series_overrides,
    transcript_observation_doc,
)

SOURCE = MongoTarget(uri="mongodb://user:secret@mongodb:27017/trend_detection", database="trend_detection", batch_size=500)
BASE_PARAMETERS = {
    "max_item_age_hours": 720, "cluster_window_hours": 168, "trend_window_hours": 6, "baseline_windows": 12,
    # MongoDB returns naive datetimes; the lab marks them UTC before validation.
    "coverage_start": datetime(2026, 10, 20), "min_cluster_size": 150, "min_samples": 5, "umap_neighbors": 10,
    "umap_components": 5, "seed": 42, "topic_match_threshold": 0.75, "query_relevance_min": 0.21,
    "score": {"n_star": 10.0, "k_b": 2.0, "k_v": 2.0, "rho": 0.5, "w_b": 0.4, "w_v": 0.3, "w_s": 0.3},
    "lifecycle": {"min_items_enough_data": 10, "min_channels_spread": 3, "change_ratio": 1.5, "stable_observations": 3,
                  "falling_windows_to_end": 2},
}


class TargetTests(unittest.TestCase):
    """The lab never writes to the pipeline database."""

    def test_lab_target_requires_a_separate_uri(self) -> None:
        """A missing or identical URI is refused; the database is always `lab`."""

        with self.assertRaises(ValueError):
            lab_target(SOURCE, {})
        with self.assertRaises(ValueError):
            lab_target(SOURCE, {"LAB_MONGODB_URI": SOURCE.uri})
        target = lab_target(SOURCE, {"LAB_MONGODB_URI": "mongodb://lab-mongo:27017"})
        self.assertEqual((target.uri, target.database), ("mongodb://lab-mongo:27017", LAB_DATABASE))

    def test_check_rejects_other_databases(self) -> None:
        """Writes go only to database `lab` on a server other than the pipeline's."""

        check_lab_target(MongoTarget("mongodb://lab-mongo:27017", LAB_DATABASE, 500), SOURCE)
        with self.assertRaises(ValueError):
            check_lab_target(MongoTarget("mongodb://lab-mongo:27017", "trend_detection", 500), SOURCE)
        with self.assertRaises(ValueError):
            check_lab_target(MongoTarget(SOURCE.uri, LAB_DATABASE, 500), SOURCE)


class OverrideTests(unittest.TestCase):
    """`--set key=value` overrides."""

    def test_parse_json_values_and_strings(self) -> None:
        """Values parse as JSON when possible; dotted keys are kept for nested groups."""

        overrides = parse_overrides(["min_cluster_size=120", "query_relevance_min=null", "score.n_star=8.5", "note=abc"])
        self.assertEqual(overrides, {"min_cluster_size": 120, "query_relevance_min": None, "score.n_star": 8.5, "note": "abc"})
        with self.assertRaises(ValueError):
            parse_overrides(["min_cluster_size"])

    def test_apply_validates_and_reaches_nested_groups(self) -> None:
        """Overrides are validated by the closed parameter model."""

        params = apply_overrides(BASE_PARAMETERS, {"min_cluster_size": 120, "query_relevance_min": None, "score.n_star": 8.0})
        self.assertEqual((params.min_cluster_size, params.query_relevance_min, params.score.n_star), (120, None, 8.0))
        self.assertEqual(params.coverage_start, datetime(2026, 10, 20, tzinfo=timezone.utc))
        self.assertEqual(BASE_PARAMETERS["min_cluster_size"], 150)
        for bad in ({"unknown_parameter": 1}, {"nope.n_star": 1}, {"min_cluster_size": -1}):
            with self.assertRaises(ValueError):
                apply_overrides(BASE_PARAMETERS, bad)


class SeriesOverrideTests(unittest.TestCase):
    """A backtest series gets its own topic namespace."""

    def test_series_namespace(self) -> None:
        """The series name becomes the namespace unless `--set` already chose one."""

        self.assertEqual(series_overrides({"seed": 1}, "detect-series-v4"), {"topic_namespace": "detect-series-v4", "seed": 1})
        self.assertEqual(series_overrides({"topic_namespace": "shared"}, "x")["topic_namespace"], "shared")
        self.assertEqual(apply_overrides(BASE_PARAMETERS, series_overrides({}, "s")).topic_namespace, "s")


class CachingReducerTests(unittest.TestCase):
    """UMAP output is reused only for identical vectors and UMAP parameters."""

    def test_cache_hits_and_key_changes(self) -> None:
        """The second identical call is served from disk; another seed or other vectors miss."""

        calls: list[int] = []

        def fake_reduce(embeddings: np.ndarray, params: object) -> np.ndarray:
            calls.append(params.seed)
            return embeddings[:, :2] * params.seed

        params = apply_overrides(BASE_PARAMETERS, {})
        vectors = np.arange(12, dtype=np.float32).reshape(4, 3)
        with tempfile.TemporaryDirectory() as folder:
            reducer = CachingReducer(Path(folder), fake_reduce)
            first = reducer(vectors, params)
            second = reducer(vectors, params)
            np.testing.assert_array_equal(first, second)
            self.assertEqual((reducer.hits, reducer.misses, calls), (1, 1, [42]))
            reducer(vectors, apply_overrides(BASE_PARAMETERS, {"seed": 7}))
            reducer(vectors + 1, params)
            self.assertEqual((reducer.hits, reducer.misses), (1, 3))
            # HDBSCAN parameters do not change the reduction.
            self.assertEqual(CachingReducer.key(vectors, params), CachingReducer.key(vectors, apply_overrides(BASE_PARAMETERS, {"min_samples": 3})))


class RunDocumentTests(unittest.TestCase):
    """Lab runs are scorable `pipeline_runs` records."""

    def test_lab_run_document(self) -> None:
        """New identity, effective parameters, the base evaluation time and lab metadata."""

        base = {"_id": "base-run", "evaluated_at": datetime(2026, 11, 5), "parameters": BASE_PARAMETERS}
        params = apply_overrides(BASE_PARAMETERS, {"seed": 43})
        document = lab_run_document(base, run_id="lab-1", name="baseline", seed=43, overrides={"min_samples": 5},
                                    params=params, version="v2")
        self.assertEqual((document["_id"], document["command_id"], document["evaluated_at"]), ("lab-1", "lab-1", base["evaluated_at"]))
        self.assertEqual((document["parameters"]["seed"], document["preprocessing_version"]), (43, "v2"))
        self.assertEqual({key: document["lab"][key] for key in ("name", "seed", "base_run", "overrides")},
                         {"name": "baseline", "seed": 43, "base_run": "base-run", "overrides": {"min_samples": 5}})


class TranscriptImportTests(unittest.TestCase):
    """Backfilled transcripts become synthetic observations that document building borrows."""

    def test_synthetic_observation(self) -> None:
        """Copied from the latest observation, 1 ms earlier, no metrics, fake Kafka coordinates, deterministic ID."""

        latest = {"_id": "obs-1", "event_id": "obs-1", "collected_at": "2026-11-03T10:00:00Z", "metrics": {"views": 5},
                  "content": {"title": "Video", "text": "caption", "tags": []},
                  "kafka": {"topic": "raw-tiktok", "partition": 0, "offset": 9}}
        transcript = {"status": "SUCCESS", "text": "lời thoại"}
        now = datetime(2026, 11, 15, tzinfo=timezone.utc)
        first = transcript_observation_doc(latest, transcript, event_id="evt-7", line=3, imported_at=now)
        again = transcript_observation_doc(latest, transcript, event_id="evt-7", line=3, imported_at=now)
        self.assertEqual(first["_id"], again["_id"])
        self.assertEqual(first["_id"], first["event_id"])
        self.assertNotEqual(first["_id"], "obs-1")
        self.assertEqual((first["collected_at"], first["metrics"]), ("2026-11-03T09:59:59.999000Z", None))
        self.assertEqual(first["kafka"], {"topic": TRANSCRIPT_TOPIC, "partition": 0, "offset": 3})
        self.assertEqual((first["content"]["text"], first["content"]["transcript"]), ("caption", transcript))
        self.assertNotIn("transcript", latest["content"])


if __name__ == "__main__":
    unittest.main()
