"""Time CLUSTER_DOCUMENTS on repeated posts to see what a larger window costs in seconds and memory.

Posts of one run are repeated with a little noise until the wanted size. Cluster quality means nothing here.

    python cluster_large.py SERIES SIZE OUT_JSON
"""

from __future__ import annotations

import json
import os
import resource
import sys
import time

import numpy as np
from pymongo import MongoClient
from trend_processor.config import Settings
from trend_processor.processing.clustering import cluster_documents
from trend_processor.processing.embedding import identity_of
from trend_processor.storage.processing import EMBEDDINGS, load_embeddings, selected_documents
from trend_processor.worker.schemas import ProcessingParameters

NOISE = 0.01


def main() -> None:
    """Cluster the repeated window once and store the time per phase and the peak memory."""

    series, size, out = sys.argv[1], int(sys.argv[2]), sys.argv[3]
    settings = Settings.from_env()
    db = MongoClient(os.environ["PROCESSOR_MONGODB_URI"], tz_aware=True)[os.environ["PROCESSOR_MONGODB_DATABASE"]]
    run_id = db["backtest_series"].find_one({"name": series})["run_ids"][-1]
    documents = selected_documents(db, run_id, kept_only=True, with_text=False)
    vectors = load_embeddings(db[EMBEDDINGS], [document.id for document in documents], identity_of(settings.embedding).key)
    base = np.stack(list(vectors.values())).astype(np.float32)
    rng = np.random.default_rng(42)
    matrix = base[np.arange(size) % len(base)]
    # Exact copies would sit at distance zero, which no real window does.
    matrix = matrix + rng.normal(0, NOISE / np.sqrt(base.shape[1]), matrix.shape).astype(np.float32)
    matrix /= np.linalg.norm(matrix, axis=1, keepdims=True)
    phases: dict[str, float] = {}
    before = resource.getrusage(resource.RUSAGE_SELF).ru_maxrss
    started = time.perf_counter()
    result = cluster_documents(matrix, ProcessingParameters(), on_phase=lambda name, seconds: phases.__setitem__(name, round(seconds, 1)))
    report = {"posts": size, "distinct_posts": len(base), "seconds": round(time.perf_counter() - started, 1), "phases": phases,
              "clusters": len(result.clusters), "peak_memory_mb": resource.getrusage(resource.RUSAGE_SELF).ru_maxrss // 1024,
              "memory_before_mb": before // 1024}
    print(json.dumps(report))
    with open(out, "w") as handle:
        json.dump(report, handle, indent=2)


if __name__ == "__main__":
    main()
