"""The distributed centering and neighbour search give the same answer as one machine, reading vectors from MongoDB."""

from __future__ import annotations

import os
import unittest
from dataclasses import replace
from datetime import datetime, timezone

import numpy as np
from pyspark.sql import SparkSession
from trend_processor.config import Settings
from trend_processor.processing.centering import center, unit_rows
from trend_processor.processing.spark_clustering.features import (
    center_blocks,
    distribute_blocks,
    load_blocks_from_mongo,
)
from trend_processor.processing.spark_clustering.graph import nearest_neighbors
from trend_processor.spark import _shutdown_gateway
from trend_processor.storage.mongo import connect
from trend_processor.storage.processing import EMBEDDINGS, write_embeddings


@unittest.skipUnless(os.environ.get("PROCESSOR_INTEGRATION") == "1", "needs MongoDB from docker-compose.test.yml")
class SparkVectorTests(unittest.TestCase):
    """Every check compares against the single-machine computation."""

    @classmethod
    def setUpClass(cls) -> None:
        """Store 150 vectors that share a strong common direction, like real posts do."""

        settings = Settings.from_env()
        cls.target = replace(settings.mongo, database="processor_spark_vectors_it")
        cls.client = connect(cls.target)
        cls.client.drop_database(cls.target.database)
        generator = np.random.default_rng(3)
        cls.vectors = unit_rows((generator.normal(size=(150, 16)) + 2).astype(np.float32))
        cls.ids = [f"doc-{index:03d}" for index in range(150)]
        write_embeddings(cls.client[cls.target.database][EMBEDDINGS], [(key, key, vector) for key, vector in zip(cls.ids, cls.vectors, strict=True)],
                         identity={"model": "fake"}, identity_key="fake", run_id="run", created_at=datetime.now(timezone.utc))
        cls.spark = SparkSession.builder.master("local[2]").appName("spark-vectors-it").config("spark.ui.enabled", "false").getOrCreate()

    @classmethod
    def tearDownClass(cls) -> None:
        """Stop Spark with its JVM, which lacks the Kafka connector later test classes need, and drop the database."""

        cls.spark.stop()
        _shutdown_gateway()
        cls.client.drop_database(cls.target.database)
        cls.client.close()

    def test_same_centering_and_neighbours_as_one_machine(self) -> None:
        """Blocks of uneven size, read by the executors, do not change any result."""

        expected, mean = center(self.vectors)
        similarity = expected @ expected.T
        np.fill_diagonal(similarity, -np.inf)
        best = np.argsort(-similarity, axis=1)[:, :5]
        for blocks in (load_blocks_from_mongo(self.spark, self.target, self.ids, "fake", block_size=40),
                       distribute_blocks(self.spark, self.vectors, block_size=64)):
            centered = center_blocks(blocks)
            self.assertEqual(centered.documents, 150)
            np.testing.assert_allclose(centered.mean, mean, atol=1e-6)
            matrix = np.concatenate([block.vectors for block in sorted(centered.blocks.collect(), key=lambda block: block.block_id)])
            np.testing.assert_allclose(matrix, expected, atol=1e-5)
            found = dict(nearest_neighbors(centered, k=5).collect())
            self.assertEqual([[index for index, _ in found[row]] for row in range(150)], best.tolist())
            strict = dict(nearest_neighbors(centered, k=150, min_similarity=0.5).collect())
            self.assertEqual(sum(len(entries) for entries in strict.values()), int((similarity >= 0.5).sum()))
            centered.unpersist()

    def test_invalid_input_is_refused(self) -> None:
        """Missing vectors, empty corpora and bad sizes fail loudly."""

        with self.assertRaisesRegex(Exception, "missing embeddings for 1 documents"):
            load_blocks_from_mongo(self.spark, self.target, [*self.ids[:3], "unknown"], "fake").collect()
        with self.assertRaisesRegex(ValueError, "empty corpus"):
            center_blocks(distribute_blocks(self.spark, np.zeros((0, 16), dtype=np.float32)))
        with self.assertRaises(ValueError):
            distribute_blocks(self.spark, self.vectors, block_size=0)
        with self.assertRaises(ValueError):
            nearest_neighbors(center_blocks(distribute_blocks(self.spark, self.vectors)), k=0)


if __name__ == "__main__":
    unittest.main()
