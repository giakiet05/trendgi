"""Verify Spark-backed SELECT_DOCUMENTS and FILTER_OFF_QUERY steps and shared session lifecycle."""

from __future__ import annotations

import unittest
from contextlib import contextmanager
from datetime import datetime, timezone
from types import SimpleNamespace
from unittest.mock import MagicMock, patch

import numpy as np
from trend_processor.config import MongoTarget
from trend_processor.processing.centering import center
from trend_processor.processing.embedding import to_binary
from trend_processor.processing.relevance import query_relevance
from trend_processor.steps.base import StepContext, StepError
from trend_processor.steps.filter_off_query import (
    FilterOffQueryStep,
    score_gated_partition,
    sum_embeddings_partition,
)
from trend_processor.steps.select_documents import SelectDocumentsStep, select_partition
from trend_processor.storage.mongo import DOCUMENTS
from trend_processor.storage.processing import EMBEDDINGS, RUN_DOCUMENTS, EligibleDocument
from trend_processor.worker.schemas import ProcessingParameters


class FakeRDD:
    """In-process stand-in for a Spark RDD that executes mapPartitions across slices."""

    def __init__(self, items: list, slices: int) -> None:
        """Split items evenly across the requested number of slices."""

        step = max(1, (len(items) + slices - 1) // slices)
        self._partitions = [items[index:index + step] for index in range(0, len(items), step)] or [[]]

    def mapPartitions(self, func) -> FakeRDD:  # noqa: N802 - mirrors PySpark RDD API
        """Apply a partition function to every slice."""

        result = FakeRDD([], 1)
        result._partitions = [list(func(iter(part))) for part in self._partitions]
        return result

    def collect(self) -> list:
        """Flatten all partition outputs."""

        return [item for part in self._partitions for item in part]


class FakeSparkProvider:
    """Minimal SparkProvider double recording job groups and stop calls."""

    def __init__(self, parallelism: int = 2) -> None:
        """Initialize a fake SparkContext with configurable parallelism."""

        self.stopped = 0
        self.jobs: list[str] = []
        self._session = MagicMock()
        self._session.sparkContext.defaultParallelism = parallelism
        self._session.sparkContext.parallelize.side_effect = lambda items, slices=1: FakeRDD(list(items), slices)

    @contextmanager
    def job(self, job_id: str):
        """Record the job ID and yield the fake session."""

        self.jobs.append(job_id)
        yield self._session

    def stop(self) -> None:
        """Record a stop call."""

        self.stopped += 1


class _FakeCollection:
    """Tiny in-memory MongoDB collection supporting find, delete_many, and insert_many."""

    def __init__(self, rows: list[dict] | None = None) -> None:
        """Store initial rows."""

        self.rows = list(rows or [])

    def find(self, query: dict, projection: dict | None = None) -> list[dict]:
        """Filter stored rows by exact `_id.$in` match."""

        if "_id" in query and isinstance(query["_id"], dict) and "$in" in query["_id"]:
            wanted = set(query["_id"]["$in"])
            return [row for row in self.rows if row["_id"] in wanted]
        return list(self.rows)

    def delete_many(self, query: dict) -> None:
        """Delete matching rows by `run_id`."""

        run_id = query.get("run_id")
        self.rows = [row for row in self.rows if row.get("run_id") != run_id]

    def insert_many(self, rows: list[dict], ordered: bool = False) -> None:
        """Append inserted rows."""

        self.rows.extend(rows)


class _FakeClient:
    """Context-managed MongoClient stub exposing one database dict."""

    def __init__(self, db: dict[str, _FakeCollection]) -> None:
        """Bind collection map."""

        self._db = db

    def __enter__(self) -> _FakeClient:
        """Return self."""

        return self

    def __exit__(self, *_args) -> None:
        """No-op exit."""

    def __getitem__(self, _name: str) -> dict[str, _FakeCollection]:
        """Return the collection map."""

        return self._db


class SparkSelectDocumentsTests(unittest.TestCase):
    """Verify Spark partition filtering and run_documents writes in SELECT_DOCUMENTS."""

    def test_select_partition_filters_flags_and_writes_eligible_rows(self) -> None:
        """Eligible rows are written to run_documents while flagged rows are counted and excluded."""

        evaluated_at = datetime(2026, 12, 30, 12, 0, tzinfo=timezone.utc)
        docs = _FakeCollection([
            {"_id": "d1", "content_item_id": "c1", "source": "news", "channel": "vnexpress", "published_at": evaluated_at, "flags": {}},
            {"_id": "d2", "content_item_id": "c2", "source": "threads", "channel": "bot", "published_at": evaluated_at, "flags": {"bot_author": True}},
            {"_id": "d3", "content_item_id": "c3", "source": "tiktok", "channel": None, "published_at": evaluated_at, "flags": {"short_text": True, "low_content": True}},
        ])
        run_docs = _FakeCollection()
        db = {DOCUMENTS: docs, RUN_DOCUMENTS: run_docs}
        target = MongoTarget(uri="mongodb://unused", database="test", batch_size=1000)

        with patch("trend_processor.steps.select_documents.connect", return_value=_FakeClient(db)):
            counts = list(select_partition(["d1", "d2", "d3"], target=target, run_id="r1", evaluated_at=evaluated_at, namespace=None))

        self.assertEqual(len(counts), 1)
        self.assertEqual(counts[0]["documents_selected"], 1)
        self.assertEqual(counts[0]["documents_excluded_bot_author"], 1)
        self.assertEqual(counts[0]["documents_excluded_short_text"], 1)
        self.assertEqual(counts[0]["documents_excluded_low_content"], 1)
        self.assertEqual(counts[0]["documents_excluded_empty_text"], 0)
        self.assertEqual(len(run_docs.rows), 1)
        self.assertEqual(run_docs.rows[0]["_id"], "r1:d1")
        self.assertEqual(run_docs.rows[0]["document_id"], "d1")


class SparkFilterOffQueryTests(unittest.TestCase):
    """Verify Spark-backed FILTER_OFF_QUERY numerical parity, error handling, and Spark shutdown."""

    def test_partition_mean_and_scoring_match_numpy_relevance(self) -> None:
        """Distributed float64 sum + gated cosine matches query_relevance to 1e-12."""

        rng = np.random.default_rng(42)
        matrix = rng.normal(0.5, 1.0, (120, 32)).astype(np.float32)
        doc_ids = [f"d{i}" for i in range(120)]
        query_vecs = {"alpha": rng.normal(0.5, 1.0, 32).astype(np.float32), "beta": rng.normal(-0.2, 1.0, 32).astype(np.float32)}
        doc_queries = [("alpha", "beta") if i % 7 == 0 else (("beta",) if i % 11 == 0 else ()) for i in range(120)]

        expected = query_relevance(matrix, doc_queries, query_vecs)
        emb_key = "enc:v1"
        emb_rows = [{"_id": f"{doc_id}:{emb_key}", "document_id": doc_id, "vector": to_binary(matrix[i])} for i, doc_id in enumerate(doc_ids)]
        db = {EMBEDDINGS: _FakeCollection(emb_rows)}
        target = MongoTarget(uri="mongodb://unused", database="test", batch_size=1000)

        with patch("trend_processor.steps.filter_off_query.connect", side_effect=lambda _t: _FakeClient(db)):
            p1 = list(sum_embeddings_partition(doc_ids[:50], target=target, embedding_key=emb_key))
            p2 = list(sum_embeddings_partition(doc_ids[50:], target=target, embedding_key=emb_key))
            total_loaded = p1[0][0] + p2[0][0]
            total_missing = p1[0][1] + p2[0][1]
            self.assertEqual((total_loaded, total_missing), (120, 0))
            mean = (p1[0][2] + p2[0][2]) / total_loaded

            needed = ["alpha", "beta"]
            queries_centered, _ = center(np.stack([query_vecs[q] for q in needed]).astype(np.float64), mean)
            column = {q: i for i, q in enumerate(needed)}
            gated = [(doc_id, own) for doc_id, own in zip(doc_ids, doc_queries, strict=True) if own]
            scored = dict(score_gated_partition(gated, target=target, embedding_key=emb_key, mean=mean,
                                                queries_centered=queries_centered, column=column))

        for i, doc_id in enumerate(doc_ids):
            if np.isnan(expected[i]):
                self.assertNotIn(doc_id, scored)
            else:
                self.assertAlmostEqual(scored[doc_id], float(expected[i]), places=12)

    def test_step_stops_spark_on_gate_disabled_and_missing_embeddings(self) -> None:
        """FilterOffQueryStep always stops Spark in finally, whether gate is disabled or fails."""

        settings = MagicMock()
        settings.mongo = MongoTarget(uri="mongodb://unused", database="test", batch_size=1000)
        spark = FakeSparkProvider()
        step = FilterOffQueryStep(settings, spark=spark)
        context = StepContext(job_id="job-1", run_id="run-1")
        evaluated_at = datetime(2026, 12, 30, 12, 0, tzinfo=timezone.utc)

        # Case 1: GATE_DISABLED still stops Spark before CLUSTER_DOCUMENTS.
        job_disabled = SimpleNamespace(evaluated_at=evaluated_at, parameters=ProcessingParameters(query_relevance_min=None))
        fake_db = {RUN_DOCUMENTS: _FakeCollection()}
        with patch("trend_processor.steps.filter_off_query.connect", return_value=_FakeClient(fake_db)), \
             patch("trend_processor.steps.filter_off_query.selected_documents", return_value=[]), \
             patch("trend_processor.steps.filter_off_query.mark_query_relevance"):
            res = step(job_disabled, context)
        self.assertEqual(res.output.get("skipped_reason"), "GATE_DISABLED")
        self.assertEqual(spark.stopped, 1)

        # Case 2: Missing document embedding raises EMBEDDINGS_MISSING and still stops Spark.
        job_enabled = SimpleNamespace(evaluated_at=evaluated_at, parameters=ProcessingParameters(query_relevance_min=0.3))
        doc = EligibleDocument("d1", "c1", "threads", evaluated_at, "", None)
        fake_db_missing = {EMBEDDINGS: _FakeCollection([]), RUN_DOCUMENTS: _FakeCollection()}
        with patch("trend_processor.steps.filter_off_query.connect", side_effect=lambda _t: _FakeClient(fake_db_missing)), \
             patch("trend_processor.steps.filter_off_query.selected_documents", return_value=[doc]), \
             patch("trend_processor.steps.filter_off_query.require_embedding", return_value=MagicMock()), \
             patch("trend_processor.steps.filter_off_query.identity_of", return_value=MagicMock(key="enc:v1")), \
             patch("trend_processor.steps.filter_off_query.item_discovery", return_value={}):
            with self.assertRaises(StepError) as caught:
                step(job_enabled, context)
        self.assertEqual(caught.exception.code, "EMBEDDINGS_MISSING")
        self.assertEqual(spark.stopped, 2)


if __name__ == "__main__":
    unittest.main()
