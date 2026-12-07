"""Distributed window-centered embeddings and sparse TF-IDF feature blocks for Spark clustering."""

from __future__ import annotations

import logging
import math
from collections import Counter
from collections.abc import Iterable, Sequence
from dataclasses import dataclass

import numpy as np
from pyspark import RDD, StorageLevel
from pyspark.sql import SparkSession
from scipy import sparse

from trend_processor.config import MongoTarget
from trend_processor.processing.keywords import analyze_tokens, keyword_documents
from trend_processor.storage.mongo import connect
from trend_processor.storage.processing import load_embeddings

logger = logging.getLogger("trend_processor.processing.spark_clustering.features")


@dataclass(frozen=True)
class RawFeatureBlock:
    """One contiguous slice of raw embeddings and prepared keyword-token strings.

    Attributes:
        block_id: Zero-based block identifier.
        doc_indices: Global document indices (`int32`) in original input order.
        embeddings: Raw float32 embeddings `(bsz, d)`.
        kw_docs: Tokenized/prepared keyword document strings aligned with `doc_indices`.
    """

    block_id: int
    doc_indices: np.ndarray
    embeddings: np.ndarray
    kw_docs: tuple[str, ...]


@dataclass(frozen=True)
class FeatureBlock:
    """One contiguous slice of centered unit embeddings and L2-normalized sparse TF-IDF rows.

    Attributes:
        block_id: Zero-based block identifier.
        doc_indices: Global document indices (`int32`) aligned with the block rows.
        emb_centered: Window-centered float32 unit embeddings `(bsz, d)`.
        tfidf: L2-normalized float32 CSR TF-IDF matrix `(bsz, vocab_size)`.
    """

    block_id: int
    doc_indices: np.ndarray
    emb_centered: np.ndarray
    tfidf: sparse.csr_matrix


@dataclass(frozen=True)
class DistributedFeatures:
    """Spark-backed distributed feature blocks for one clustering run.

    Attributes:
        blocks_rdd: Persisted RDD of `(block_id, FeatureBlock)` pairs.
        n_docs: Total number of documents across all blocks.
        n_blocks: Total number of feature blocks.
        emb_dim: Embedding vector dimensionality.
        vocab_size: TF-IDF vocabulary size (at least 1 to match baseline empty-vocab shape).
    """

    blocks_rdd: RDD
    n_docs: int
    n_blocks: int
    emb_dim: int
    vocab_size: int

    def unpersist(self) -> None:
        """Release cached block partitions from cluster memory and disk."""

        self.blocks_rdd.unpersist(blocking=False)


def _normalize_rows(matrix: np.ndarray) -> np.ndarray:
    """L2-normalize every row of a 2-D float32 array, leaving zero rows as zeros."""

    arr = np.asarray(matrix, dtype=np.float32)
    norms = np.linalg.norm(arr, axis=1, keepdims=True)
    return np.divide(arr, norms, out=np.zeros_like(arr), where=norms > 0)


def _block_embedding_stats(block: RawFeatureBlock) -> tuple[np.ndarray, int]:
    """Compute sum of L2-normalized embeddings and document count for one block."""

    raw = _normalize_rows(block.embeddings)
    return raw.sum(axis=0, dtype=np.float64), int(raw.shape[0])


def _merge_embedding_stats(
    left: tuple[np.ndarray, int],
    right: tuple[np.ndarray, int],
) -> tuple[np.ndarray, int]:
    """Reduce two `(emb_sum, count)` tuples."""

    return left[0] + right[0], left[1] + right[1]


def _block_term_counts(block: RawFeatureBlock) -> Iterable[tuple[str, tuple[int, int]]]:
    """Emit `(term, (df_increment, total_tf_increment))` per unique term within a block."""

    df_counts: dict[str, int] = {}
    tf_counts: dict[str, int] = {}
    for doc in block.kw_docs:
        counts = Counter(analyze_tokens(doc))
        for term, tf in counts.items():
            df_counts[term] = df_counts.get(term, 0) + 1
            tf_counts[term] = tf_counts.get(term, 0) + tf
    return [(term, (df_counts[term], tf_counts[term])) for term in df_counts]


def _merge_term_counts(left: tuple[int, int], right: tuple[int, int]) -> tuple[int, int]:
    """Sum `(df, total_tf)` pairs across blocks."""

    return left[0] + right[0], left[1] + right[1]


def _select_vocabulary(
    term_stats: list[tuple[str, tuple[int, int]]],
    *,
    n_docs: int,
    min_df: int,
    max_df: float,
    max_features: int,
) -> tuple[dict[str, int], np.ndarray]:
    """Filter terms by DF bounds, apply `max_features`, and compute sklearn-compatible smooth IDF.

    Args:
        term_stats: Global `(term, (df, total_tf))` records.
        n_docs: Total number of documents in the window.
        min_df: Minimum document frequency required to keep a term.
        max_df: Maximum document frequency share (float in `(0, 1]`) or absolute count (int).
        max_features: Maximum vocabulary size kept by descending corpus term frequency.

    Returns:
        `(vocab, idf)` where `vocab` maps term to alphabetical column index and `idf` is float64.
    """

    max_doc_count = max_df if isinstance(max_df, int) else max_df * n_docs
    eligible = [
        (term, df, total_tf)
        for term, (df, total_tf) in term_stats
        if df >= min_df and df <= max_doc_count
    ]
    if not eligible:
        return {}, np.zeros(0, dtype=np.float64)

    if max_features > 0 and len(eligible) > max_features:
        # Match scikit-learn CountVectorizer._limit_features: highest corpus TF first, alphabetical tie-break.
        eligible.sort(key=lambda item: (-item[2], item[0]))
        eligible = eligible[:max_features]

    eligible.sort(key=lambda item: item[0])
    vocab = {term: idx for idx, (term, _df, _tf) in enumerate(eligible)}
    dfs = np.array([df for _term, df, _tf in eligible], dtype=np.float64)
    idf = np.log((1.0 + float(n_docs)) / (1.0 + dfs)) + 1.0
    return vocab, idf


def _transform_block(
    block: RawFeatureBlock,
    global_mean: np.ndarray,
    vocab: dict[str, int],
    idf: np.ndarray,
) -> tuple[int, FeatureBlock]:
    """Center embeddings using the global mean and build the L2-normalized CSR TF-IDF block."""

    raw = _normalize_rows(block.embeddings)
    centered = raw - global_mean
    emb_c = _normalize_rows(centered).astype(np.float32)

    bsz = len(block.kw_docs)
    n_vocab = len(vocab)
    if n_vocab == 0:
        tfidf = sparse.csr_matrix((bsz, 1), dtype=np.float32)
    else:
        indptr = [0]
        indices: list[int] = []
        data: list[float] = []
        for doc in block.kw_docs:
            counts = Counter(analyze_tokens(doc))
            row_cols: list[int] = []
            row_vals: list[float] = []
            for term, tf in counts.items():
                col = vocab.get(term)
                if col is not None:
                    row_cols.append(col)
                    row_vals.append((1.0 + math.log(tf)) * float(idf[col]))
            if row_cols:
                order = np.argsort(row_cols)
                norm = math.sqrt(sum(v * v for v in row_vals))
                inv_norm = 1.0 / norm if norm > 0.0 else 0.0
                for pos in order:
                    indices.append(int(row_cols[pos]))
                    data.append(row_vals[pos] * inv_norm)
            indptr.append(len(indices))
        tfidf = sparse.csr_matrix(
            (
                np.asarray(data, dtype=np.float32),
                np.asarray(indices, dtype=np.int32),
                np.asarray(indptr, dtype=np.int32),
            ),
            shape=(bsz, n_vocab),
            dtype=np.float32,
        )
    return block.block_id, FeatureBlock(
        block_id=block.block_id,
        doc_indices=block.doc_indices,
        emb_centered=emb_c,
        tfidf=tfidf,
    )


def _load_mongo_block(
    spec: tuple[int, int, tuple[str, ...], tuple[str, ...]],
    target: MongoTarget,
    vec_key: str,
) -> RawFeatureBlock:
    """Load one block's embeddings from MongoDB on a Spark executor (avoids driver closure bloat)."""

    block_id, start_idx, doc_ids, kw_docs = spec
    with connect(target) as client:
        db = client[target.database]
        vectors = load_embeddings(db["document_embeddings"], doc_ids, vec_key)
    missing = [doc_id for doc_id in doc_ids if doc_id not in vectors]
    if missing:
        raise ValueError(f"missing embeddings for {len(missing)} documents in block {block_id}")
    emb = np.stack([np.asarray(vectors[doc_id], dtype=np.float32) for doc_id in doc_ids]).astype(np.float32)
    doc_indices = np.arange(start_idx, start_idx + len(doc_ids), dtype=np.int32)
    return RawFeatureBlock(
        block_id=block_id,
        doc_indices=doc_indices,
        embeddings=emb,
        kw_docs=kw_docs,
    )


def load_raw_blocks_from_mongo(
    spark: SparkSession,
    target: MongoTarget,
    doc_ids: Sequence[str],
    texts: Sequence[str],
    keyword_tokens: Sequence[str | None] | None,
    vec_key: str,
    *,
    block_size: int = 512,
) -> tuple[RDD, int, int]:
    """Create a Spark RDD that loads document embeddings directly on executors from MongoDB.

    Only lightweight `(block_id, start_idx, doc_ids, kw_docs)` metadata travels in the Spark
    task descriptor (keeping task closures small and avoiding driver-side `(n, d)` matrix RAM).

    Args:
        spark: Active Spark session.
        target: Picklable `MongoTarget` reachable from executors.
        doc_ids: Kept document IDs in clustering order.
        texts: Document texts aligned with `doc_ids`.
        keyword_tokens: Optional stored keyword tokens aligned with `doc_ids`.
        vec_key: Composite vector key (`vector_key(identity_key, compose_recipe)`).
        block_size: Documents per feature block.

    Returns:
        `(raw_blocks_rdd, n_docs, n_blocks)`.

    Raises:
        ValueError: `doc_ids` and `texts` differ in length or `block_size < 1`.
    """

    n = len(doc_ids)
    if len(texts) != n:
        raise ValueError("doc_ids and texts must have the same length")
    if block_size < 1:
        raise ValueError("block_size must be at least 1")
    if n == 0:
        return spark.sparkContext.parallelize([], numSlices=1), 0, 0

    kw_docs = keyword_documents(list(texts), None if keyword_tokens is None else list(keyword_tokens))
    specs: list[tuple[int, int, tuple[str, ...], tuple[str, ...]]] = []
    for block_id, start in enumerate(range(0, n, block_size)):
        end = min(start + block_size, n)
        specs.append((block_id, start, tuple(doc_ids[start:end]), tuple(kw_docs[start:end])))

    specs_rdd = spark.sparkContext.parallelize(specs, numSlices=len(specs))
    raw_rdd = specs_rdd.map(lambda spec: _load_mongo_block(spec, target, vec_key))
    return raw_rdd, n, len(specs)


def distribute_raw_blocks(
    spark: SparkSession,
    embeddings: np.ndarray,
    texts: Sequence[str],
    keyword_tokens: Sequence[str | None] | None = None,
    *,
    block_size: int = 512,
    num_slices: int | None = None,
) -> tuple[RDD, int, int]:
    """Slice embeddings and prepared texts into contiguous `RawFeatureBlock` partitions on Spark.

    Args:
        spark: Active Spark session.
        embeddings: Raw float32 embeddings `(n, d)`.
        texts: Document texts aligned with `embeddings`.
        keyword_tokens: Optional pre-segmented keyword token strings per document.
        block_size: Maximum rows per block.
        num_slices: Optional RDD partition count; defaults to number of blocks.

    Returns:
        `(raw_blocks_rdd, n_docs, n_blocks)`.

    Raises:
        ValueError: `embeddings` and `texts` differ in length or `block_size < 1`.
    """

    emb = np.asarray(embeddings, dtype=np.float32)
    n = int(emb.shape[0])
    if len(texts) != n:
        raise ValueError("embeddings and texts must have the same length")
    if block_size < 1:
        raise ValueError("block_size must be at least 1")

    kw_docs = keyword_documents(list(texts), None if keyword_tokens is None else list(keyword_tokens))
    blocks: list[RawFeatureBlock] = []
    for block_id, start in enumerate(range(0, n, block_size)):
        end = min(start + block_size, n)
        blocks.append(
            RawFeatureBlock(
                block_id=block_id,
                doc_indices=np.arange(start, end, dtype=np.int32),
                embeddings=emb[start:end].copy(),
                kw_docs=tuple(kw_docs[start:end]),
            )
        )
    slices = max(1, num_slices if num_slices is not None else len(blocks))
    return spark.sparkContext.parallelize(blocks, numSlices=slices), n, len(blocks)


def build_distributed_features(
    spark: SparkSession,
    raw_blocks_rdd: RDD,
    *,
    n_docs: int,
    n_blocks: int,
    emb_dim: int,
    min_df: int = 3,
    max_df: float = 0.35,
    max_features: int = 30000,
) -> DistributedFeatures:
    """Compute window-centered embeddings and global TF-IDF across Spark executors.

    Args:
        spark: Active Spark session.
        raw_blocks_rdd: RDD of `RawFeatureBlock` items.
        n_docs: Total number of documents across all blocks.
        n_blocks: Total number of blocks.
        emb_dim: Embedding dimensionality.
        min_df: Minimum document frequency for TF-IDF terms.
        max_df: Maximum document frequency share for TF-IDF terms.
        max_features: Maximum TF-IDF vocabulary size.

    Returns:
        `DistributedFeatures` with persisted `blocks_rdd` (`StorageLevel.MEMORY_AND_DISK`).
    """

    if n_docs == 0 or n_blocks == 0:
        empty_rdd = spark.sparkContext.parallelize([], numSlices=1)
        return DistributedFeatures(
            blocks_rdd=empty_rdd,
            n_docs=0,
            n_blocks=0,
            emb_dim=emb_dim,
            vocab_size=1,
        )

    raw_cached = raw_blocks_rdd.persist(StorageLevel.MEMORY_AND_DISK)
    try:
        emb_sum, total_count = raw_cached.map(_block_embedding_stats).reduce(_merge_embedding_stats)
        global_mean = (emb_sum / float(max(total_count, 1))).astype(np.float32)

        term_stats = raw_cached.flatMap(_block_term_counts).reduceByKey(_merge_term_counts).collect()
        vocab, idf = _select_vocabulary(
            term_stats,
            n_docs=n_docs,
            min_df=min_df,
            max_df=max_df,
            max_features=max_features,
        )
        vocab_size = max(len(vocab), 1)

        bc_mean = spark.sparkContext.broadcast(global_mean)
        bc_vocab = spark.sparkContext.broadcast(vocab)
        bc_idf = spark.sparkContext.broadcast(idf)

        blocks_rdd = raw_cached.map(
            lambda blk: _transform_block(blk, bc_mean.value, bc_vocab.value, bc_idf.value)
        ).persist(StorageLevel.MEMORY_AND_DISK)
        # Materialize transformed blocks before releasing raw blocks and broadcasts.
        blocks_rdd.count()
        bc_mean.unpersist(blocking=False)
        bc_vocab.unpersist(blocking=False)
        bc_idf.unpersist(blocking=False)
    finally:
        raw_cached.unpersist(blocking=False)

    logger.info(
        "distributed features built",
        extra={
            "step": "CLUSTER_DOCUMENTS",
            "n_docs": n_docs,
            "n_blocks": n_blocks,
            "emb_dim": emb_dim,
            "vocab_size": vocab_size,
        },
    )
    return DistributedFeatures(
        blocks_rdd=blocks_rdd,
        n_docs=n_docs,
        n_blocks=n_blocks,
        emb_dim=emb_dim,
        vocab_size=vocab_size,
    )
