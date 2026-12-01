"""Stage 1 of the two-stage clustering experiment: KMeans micro-clusters per partition with Spark MLlib.

    python stage1_spark.py --window data/window --k 3000 --partition day --seed 42 --out data/runs/k3000-day-s42
    python stage1_spark.py --window data/window --k 10000 --partition day --n 300000 --out data/cost/...

Documents are split into partitions (UTC publication day, or random with as many partitions as days). Each partition
gets k x its share of documents micro-clusters (at least 1, at most its document count), fitted by MLlib KMeans in
`local[--cores]` (default 4, like the homeserver). Partitions run one after another, so only one partition's vectors are in the
JVM at a time; on a real cluster they would run side by side. `--n` above the window size adds noisy copies of the
window (`twostage.copy_rows`), for cost runs only.

Writes `<out>/stage1.npz` (assignment per document, centroids, sizes) and `<out>/stage1.json` (timings, facts).
"""

from __future__ import annotations

import argparse
import json
import logging
import sys
import time
from pathlib import Path

import numpy as np

from twostage import copy_rows, load_window

logger = logging.getLogger("two_stage.stage1")
ROWS_PER_TASK = 4000


def partition_keys(days: np.ndarray, total: int, mode: str, seed: int) -> np.ndarray:
    """Return the partition key of every (synthetic) document.

    Args:
        days: UTC day index of each base document.
        total: Number of documents including synthetic copies (copy `g // n` of base row `g % n`).
        mode: `day` (publication day) or `random` (uniform over as many partitions as there are days).
        seed: Seed of the random split.

    Returns:
        Integer key per document, 0..P-1.

    Raises:
        ValueError: Unknown mode.
    """

    _, day_keys = np.unique(days, return_inverse=True)
    if mode == "day":
        return day_keys[np.arange(total) % len(days)]
    if mode == "random":
        return np.random.default_rng(seed).integers(0, int(day_keys.max()) + 1, total)
    raise ValueError(f"unknown partition mode {mode}")


def micro_counts(sizes: np.ndarray, k: int) -> np.ndarray:
    """Spread k micro-clusters over partitions in proportion to their size.

    Args:
        sizes: Documents per partition.
        k: Total micro-clusters wanted over the window.

    Returns:
        Micro-clusters per partition, each between 1 and the partition's document count.
    """

    share = np.rint(k * sizes / sizes.sum()).astype(np.int64)
    return np.minimum(np.maximum(share, 1), sizes)


def run(window_dir: Path, k: int, mode: str, seed: int, total: int | None, out: Path, driver_memory: str, cores: int) -> dict:
    """Fit the micro-clusters of every partition and write them.

    Args:
        window_dir: Export directory of export_window.py.
        k: Micro-clusters over the whole window.
        mode: Partition mode (`day` or `random`).
        seed: KMeans and split seed.
        total: Number of documents (default: the window size; more adds synthetic copies).
        out: Output directory.
        driver_memory: Spark driver memory (local mode runs executors in the driver JVM).
        cores: Local Spark cores (4 for cost runs, like the homeserver).

    Returns:
        Facts written to `stage1.json`.
    """

    from pyspark.ml.clustering import KMeans
    from pyspark.ml.linalg import Vectors, VectorUDT
    from pyspark.sql import SparkSession
    from pyspark.sql.types import LongType, StructField, StructType

    window = load_window(window_dir, mmap=True)
    base_n = len(window.days)
    total = total or base_n
    keys = partition_keys(window.days, total, mode, seed)
    partitions = np.bincount(keys)
    counts = micro_counts(partitions, k)
    started = time.perf_counter()
    spark = (SparkSession.builder.master(f"local[{cores}]").appName("two-stage-stage1")
             .config("spark.driver.memory", driver_memory).config("spark.ui.enabled", "false")
             .config("spark.ui.showConsoleProgress", "false")
             .config("spark.sql.shuffle.partitions", "8").getOrCreate())
    spark.sparkContext.setLogLevel("ERROR")
    session_seconds = time.perf_counter() - started
    path = str(window_dir / "embeddings.npy")
    schema = StructType([StructField("id", LongType(), False), StructField("features", VectorUDT(), False)])

    def rows(chunk):
        """Build Spark rows for a chunk of synthetic row IDs inside an executor task."""

        ids = np.fromiter(chunk, dtype=np.int64)
        if not len(ids):
            return []
        vectors = copy_rows(np.load(path, mmap_mode="r"), ids)
        return [(int(row_id), Vectors.dense(vector.astype(np.float64))) for row_id, vector in zip(ids, vectors, strict=True)]

    assignment = np.full(total, -1, dtype=np.int32)
    centroids, sizes, per_partition = [], [], []
    for key in range(len(partitions)):
        ids = np.flatnonzero(keys == key)
        part_started = time.perf_counter()
        slices = max(4, len(ids) // ROWS_PER_TASK)
        frame = spark.createDataFrame(spark.sparkContext.parallelize(ids.tolist(), slices).mapPartitions(rows), schema).cache()
        model = KMeans(k=int(counts[key]), seed=seed, maxIter=20).fit(frame)
        predicted = model.transform(frame).select("id", "prediction").collect()
        frame.unpersist()
        local = np.zeros(len(predicted), dtype=np.int64)
        local_ids = np.zeros(len(predicted), dtype=np.int64)
        for position, row in enumerate(predicted):
            local_ids[position], local[position] = row["id"], row["prediction"]
        used, remapped = np.unique(local, return_inverse=True)
        centers = np.asarray(model.clusterCenters(), dtype=np.float32)[used]
        assignment[local_ids] = len(sizes) + remapped
        sizes.extend(np.bincount(remapped).tolist())
        centroids.append(centers)
        per_partition.append({"key": key, "documents": int(len(ids)), "k": int(counts[key]), "non_empty": int(len(used)),
                              "seconds": round(time.perf_counter() - part_started, 1)})
        logger.info("partition clustered: %s", json.dumps(per_partition[-1]))
    spark.stop()
    if (assignment < 0).any():
        raise RuntimeError("some documents got no micro-cluster")
    out.mkdir(parents=True, exist_ok=True)
    np.savez(out / "stage1.npz", assignment=assignment, centroids=np.concatenate(centroids), sizes=np.asarray(sizes, dtype=np.int32))
    facts = {"cores": cores, "k": k, "partition": mode, "seed": seed, "documents": int(total), "base_documents": base_n,
             "micro_clusters": len(sizes), "session_seconds": round(session_seconds, 1),
             "seconds": round(time.perf_counter() - started, 1), "partitions": per_partition}
    (out / "stage1.json").write_text(json.dumps(facts, indent=2) + "\n", encoding="utf-8")
    return facts


def main(argv: list[str] | None = None) -> int:
    """Parse arguments and run stage 1.

    Args:
        argv: Command-line arguments; defaults to `sys.argv[1:]`.

    Returns:
        Process exit code.
    """

    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--window", type=Path, default=Path("data/window"))
    parser.add_argument("--k", type=int, required=True)
    parser.add_argument("--partition", choices=["day", "random"], required=True)
    parser.add_argument("--seed", type=int, default=42)
    parser.add_argument("--n", type=int, help="documents including synthetic copies (cost runs only)")
    parser.add_argument("--driver-memory", default="2g")
    parser.add_argument("--cores", type=int, default=4)
    parser.add_argument("--out", type=Path, required=True)
    args = parser.parse_args(argv)
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s %(message)s")
    facts = run(args.window, args.k, args.partition, args.seed, args.n, args.out, args.driver_memory, args.cores)
    logger.info("stage 1 done: %s", json.dumps({key: value for key, value in facts.items() if key != "partitions"}))
    return 0


if __name__ == "__main__":
    sys.exit(main())
