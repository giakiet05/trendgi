"""The low-memory paths give the same numbers as the plain expressions they replaced."""

from __future__ import annotations

import unittest
from unittest.mock import MagicMock, patch

import numpy as np
from trend_processor.memory import peak_memory_mb, reset_peak_memory
from trend_processor.processing import centering
from trend_processor.processing.centering import (
    center,
    centered_unit_rows,
    mean_of_chunks,
    unit_rows,
)
from trend_processor.processing.clustering import cluster_documents
from trend_processor.processing.embedding import to_binary
from trend_processor.processing.relevance import query_relevance
from trend_processor.spark import SparkProvider
from trend_processor.steps.base import StepError
from trend_processor.steps.embed_documents import (
    load_matrix,
    matrix_chunks,
    reload_matrix,
)
from trend_processor.storage.processing import EMBEDDINGS, EligibleDocument
from trend_processor.worker.schemas import ProcessingParameters

KEY = "encoder"


def vectors(count: int, dimensions: int = 24, seed: int = 3) -> np.ndarray:
    """Return float32 rows sharing a direction, one of them zero."""

    rows = np.random.default_rng(seed).normal(0.4, 1, (count, dimensions)).astype(np.float32)
    rows[count // 2] = 0
    return rows


def old_relevance(document_vectors, document_queries, query_vectors) -> np.ndarray:
    """Score like v0.9.32: center every document in float64, gated or not."""

    scores = np.full(len(document_queries), np.nan)
    needed = sorted({query for queries in document_queries for query in queries})
    documents, mean = center(document_vectors.astype(np.float64))
    queries, _ = center(np.stack([query_vectors[query] for query in needed]).astype(np.float64), mean)
    column = {query: index for index, query in enumerate(needed)}
    similarity = documents @ queries.T
    for row, own in enumerate(document_queries):
        if own:
            scores[row] = max(similarity[row, column[query]] for query in own)
    return scores


class FakeEmbeddings:
    """Return stored vectors in reverse order, as MongoDB may."""

    def __init__(self, stored: dict[str, np.ndarray]) -> None:
        """Remember vectors per document ID."""

        self.rows = [{"_id": f"{name}:{KEY}", "document_id": name, "vector": to_binary(vector)} for name, vector in stored.items()]

    def find(self, query: dict, projection: dict | None = None) -> list[dict]:
        """Match on `_id`, whatever separator the storage layer uses."""

        wanted = query["_id"]["$in"]
        return [row for row in reversed(self.rows) if any(row["document_id"] in identifier for identifier in wanted)]


def documents(names: list[str]) -> list[EligibleDocument]:
    """Return documents without text."""

    return [EligibleDocument(name, name, "news", None, "", None) for name in names]


class CenteringTests(unittest.TestCase):
    """Chunked centering equals the whole-matrix expression to the last bit."""

    def test_same_bits_for_every_chunk_size(self) -> None:
        """Sizes below, at and above the chunk, and chunks of one row."""

        for count in (1, 2, 63, 64, 65, 1001):
            for size in (1, 64, 4096):
                with self.subTest(count=count, size=size), patch.object(centering, "CHUNK_ROWS", size):
                    matrix = vectors(count)
                    before = matrix.copy()
                    np.testing.assert_array_equal(centered_unit_rows(matrix), center(unit_rows(matrix))[0])
                    np.testing.assert_array_equal(matrix, before)
                    expected = centered_unit_rows(matrix)
                    self.assertIs(centered_unit_rows(matrix, in_place=True), matrix)
                    np.testing.assert_array_equal(matrix, expected)

    def test_mean_equals_numpy(self) -> None:
        """Both precisions, uneven pieces and empty pieces."""

        for dtype in (np.float32, np.float64):
            matrix = vectors(777).astype(dtype)
            mean = mean_of_chunks([matrix[:0], matrix[:5], matrix[5:600], matrix[600:]])
            np.testing.assert_array_equal(mean, matrix.mean(axis=0))
            self.assertEqual(mean.dtype, dtype)
        with self.assertRaises(ValueError):
            mean_of_chunks([])


class RelevanceTests(unittest.TestCase):
    """Scoring gated documents alone does not move any score."""

    def test_same_scores_as_before(self) -> None:
        """Few, all and one gated document; scores agree far below the six stored decimals."""

        matrix = vectors(5000)
        queries = {"a": vectors(3, seed=8)[0], "b": vectors(3, seed=9)[0]}
        for own in ([("a", "b") if row % 19 == 0 else () for row in range(5000)], [("a",)] * 5000, [()] * 4999 + [("b",)]):
            old, new = old_relevance(matrix, own, queries), query_relevance(matrix, own, queries)
            np.testing.assert_array_equal(np.isnan(old), np.isnan(new))
            np.testing.assert_allclose(new, old, rtol=0, atol=1e-12)
        self.assertTrue(np.isnan(query_relevance(matrix, [()] * 5000, {})).all())


class OverwriteTests(unittest.TestCase):
    """Reusing the matrix while UMAP runs changes neither the clusters nor the matrix the caller gets back."""

    def test_same_clusters_with_and_without_restore(self) -> None:
        """Labels, centroids and validity match, and the stored vectors are back afterwards."""

        rng = np.random.default_rng(5)
        matrix = np.concatenate([rng.normal(center, 0.05, (40, 12)) for center in np.eye(12)[:3]]).astype(np.float32)
        names = [f"doc-{index:05d}" for index in range(len(matrix))]
        db = {EMBEDDINGS: FakeEmbeddings(dict(zip(names, matrix, strict=True)))}
        for reduction in ("umap", "pca", "none"):
            with self.subTest(reduction=reduction):
                params = ProcessingParameters.model_validate({"min_cluster_size": 5, "min_samples": 2, "umap_neighbors": 5,
                                                              "umap_components": 2, "reduction": reduction})
                plain = cluster_documents(matrix.copy(), params)
                shared = load_matrix(db, documents(names), KEY)
                seen: list[np.ndarray] = []

                def restore(target: np.ndarray, seen: list[np.ndarray] = seen) -> None:
                    """Fill the matrix again and remember what UMAP had been given."""

                    seen.append(target.copy())
                    reload_matrix(db, documents(names), KEY, target)

                reused = cluster_documents(shared, params, restore=restore)
                np.testing.assert_array_equal(seen[0], centered_unit_rows(matrix))
                self.assertGreater(len(plain.clusters), 1)
                self.assertEqual((plain.labels, plain.validity), (reused.labels, reused.validity))
                for first, second in zip(plain.clusters, reused.clusters, strict=True):
                    np.testing.assert_array_equal(first.centroid, second.centroid)
                np.testing.assert_array_equal(shared, matrix)


class LoadTests(unittest.TestCase):
    """Vectors land in document order whatever order MongoDB returns."""

    def test_order_and_missing_vectors(self) -> None:
        """Rows follow the documents across lookup batches; a missing vector fails the step."""

        names = [f"doc-{index:05d}" for index in range(25)]
        rows = vectors(25)
        db = {EMBEDDINGS: FakeEmbeddings(dict(zip(names, rows, strict=True)))}
        shuffled = [names[index] for index in np.random.default_rng(1).permutation(25)]
        expected = np.stack([rows[names.index(name)] for name in shuffled])
        with patch("trend_processor.storage.processing.LOOKUP_BATCH", 10), patch("trend_processor.steps.embed_documents.LOOKUP_BATCH", 10):
            np.testing.assert_array_equal(load_matrix(db, documents(shuffled), KEY), expected)
            np.testing.assert_array_equal(np.concatenate(list(matrix_chunks(db, documents(shuffled), KEY))), expected)
            for absent in (["absent", *names], [*names, "absent"], ["absent"]):
                with self.assertRaises(StepError) as caught:
                    load_matrix(db, documents(absent), KEY)
                self.assertEqual(caught.exception.code, "EMBEDDINGS_MISSING")
        self.assertEqual(load_matrix(db, [], KEY).shape, (0, 1))


class SparkLifetimeTests(unittest.TestCase):
    """Spark leaves after its last step and comes back when needed."""

    def test_a_stopped_session_starts_again(self) -> None:
        """Stopping between jobs is safe, also twice."""

        sessions = [MagicMock(), MagicMock()]
        made = iter(sessions)
        provider = SparkProvider(MagicMock(), 300, factory=lambda _settings: next(made))
        with patch("trend_processor.spark._shutdown_gateway"):
            with provider.job("one") as first:
                pass
            provider.stop()
            provider.stop()
            with provider.job("two") as second:
                pass
        self.assertEqual([first, second], sessions)
        sessions[0].stop.assert_called_once()
        sessions[1].stop.assert_not_called()


class PeakMemoryTests(unittest.TestCase):
    """The peak belongs to the step, not to the life of the process."""

    def test_peak_is_reset(self) -> None:
        """A large block raises the peak; a reset forgets it."""

        if not reset_peak_memory():
            self.skipTest("the system does not allow resetting the peak")
        block = np.ones(25_000_000)
        high = peak_memory_mb()
        del block
        reset_peak_memory()
        self.assertLess(peak_memory_mb(), high - 100)


if __name__ == "__main__":
    unittest.main()
