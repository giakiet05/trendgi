"""Distributed, window-centered embedding blocks."""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass

import numpy as np
from pyspark import RDD, StorageLevel
from pyspark.sql import SparkSession

from trend_processor.config import MongoTarget
from trend_processor.processing.centering import center, unit_rows
from trend_processor.storage.mongo import connect
from trend_processor.storage.processing import load_embeddings


@dataclass(frozen=True)
class VectorBlock:
    """One contiguous slice of the corpus.

    Attributes:
        block_id: Zero-based block number.
        indices: Global document indices (`int32`), aligned with the rows.
        vectors: float32 vectors `(rows, d)`.
    """

    block_id: int
    indices: np.ndarray
    vectors: np.ndarray


@dataclass(frozen=True)
class CenteredVectors:
    """Persisted blocks of centered unit vectors.

    Attributes:
        blocks: RDD of `VectorBlock`.
        documents: Documents over all blocks.
        mean: Mean vector that was subtracted.
    """

    blocks: RDD
    documents: int
    mean: np.ndarray

    def unpersist(self) -> None:
        """Release the cached blocks."""

        self.blocks.unpersist(blocking=False)


def _load_block(block_id: int, start: int, document_ids: tuple[str, ...], target: MongoTarget, key: str) -> VectorBlock:
    """Load the vectors of one block from MongoDB on an executor.

    Raises:
        ValueError: A document has no vector under this key.
    """

    with connect(target) as client:
        vectors = load_embeddings(client[target.database]["document_embeddings"], document_ids, key)
    missing = [document_id for document_id in document_ids if document_id not in vectors]
    if missing:
        raise ValueError(f"missing embeddings for {len(missing)} documents in block {block_id}")
    matrix = np.stack([np.asarray(vectors[document_id], dtype=np.float32) for document_id in document_ids])
    return VectorBlock(block_id, np.arange(start, start + len(document_ids), dtype=np.int32), matrix)


def load_blocks_from_mongo(spark: SparkSession, target: MongoTarget, document_ids: Sequence[str], key: str, *, block_size: int = 512) -> RDD:
    """Return an RDD that reads the vectors on the executors, so the driver never holds the whole matrix.

    Args:
        spark: Active session.
        target: MongoDB reachable from the executors.
        document_ids: Documents in clustering order.
        key: Vector key of the encoder and compose recipe.
        block_size: Documents per block.

    Returns:
        RDD of `VectorBlock`.

    Raises:
        ValueError: `block_size` is not positive.
    """

    if block_size < 1:
        raise ValueError("block_size must be at least 1")
    specs = [(number, start, tuple(document_ids[start:start + block_size]))
             for number, start in enumerate(range(0, len(document_ids), block_size))]
    return spark.sparkContext.parallelize(specs, numSlices=max(1, len(specs))).map(lambda spec: _load_block(*spec, target, key))


def distribute_blocks(spark: SparkSession, vectors: np.ndarray, *, block_size: int = 512) -> RDD:
    """Slice an in-memory matrix into an RDD of `VectorBlock`.

    Raises:
        ValueError: `block_size` is not positive.
    """

    if block_size < 1:
        raise ValueError("block_size must be at least 1")
    matrix = np.asarray(vectors, dtype=np.float32)
    blocks = [VectorBlock(number, np.arange(start, min(start + block_size, len(matrix)), dtype=np.int32), matrix[start:start + block_size].copy())
              for number, start in enumerate(range(0, len(matrix), block_size))]
    return spark.sparkContext.parallelize(blocks, numSlices=max(1, len(blocks)))


def center_blocks(blocks: RDD) -> CenteredVectors:
    """Subtract the corpus mean from every vector, exactly like `processing.centering.center` does on one machine.

    Args:
        blocks: RDD of `VectorBlock` with original vectors.

    Returns:
        Persisted centered unit vectors.

    Raises:
        ValueError: There is no document.
    """

    cached = blocks.persist(StorageLevel.MEMORY_AND_DISK)
    try:
        total, count = cached.map(lambda block: (unit_rows(block.vectors).sum(axis=0, dtype=np.float64), len(block.indices))).fold(
            (0.0, 0), lambda left, right: (left[0] + right[0], left[1] + right[1]))
        if not count:
            raise ValueError("cannot center an empty corpus")
        mean = (total / count).astype(np.float32)
        shared = cached.context.broadcast(mean)
        centered = cached.map(lambda block: VectorBlock(block.block_id, block.indices, center(block.vectors, shared.value)[0])).persist(
            StorageLevel.MEMORY_AND_DISK)
        # Materialize before the original blocks and the broadcast are released.
        centered.count()
        shared.unpersist(blocking=False)
    finally:
        cached.unpersist(blocking=False)
    return CenteredVectors(centered, count, mean)
