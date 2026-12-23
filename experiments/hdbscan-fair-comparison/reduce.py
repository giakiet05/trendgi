"""Cache UMAP projections of every requested window, seed and feature space.

Spaces: `raw` (embeddings only, the old production input), `centered` (window-centered embeddings) and `hybrid`
(exact neighbors under valley_carve's 0.65 centered + 0.35 TF-IDF similarity). Everything after the space is equal.
"""

from __future__ import annotations

import argparse
import time
import warnings
from multiprocessing import get_context

import numpy as np
from common import CACHE, corpus_of, features_of, hybrid_knn
from umap import UMAP

_corpus = None


def _init(name: str) -> None:
    """Load the corpus once per worker process."""

    global _corpus
    warnings.filterwarnings("ignore")
    _corpus = corpus_of(name)


def _reduce(job: tuple[str, str, int, int, tuple[int, ...]]) -> str:
    """Reduce one window in one space for every missing seed and save the arrays."""

    name, space, run_index, neighbors, seeds = job
    run = _corpus.runs[run_index]
    started = time.perf_counter()
    todo = [(seed, CACHE / f"{name}-{space}-n{neighbors}-r{run_index:02d}-s{seed}.npy") for seed in seeds]
    todo = [(seed, path) for seed, path in todo if not path.exists()]
    if not todo:
        return f"{job} cached"
    knn = None
    if space == "raw":
        matrix = _corpus.embeddings[list(run.kept_indices)]
    else:
        features, _ = features_of(_corpus, run)
        matrix = features.emb_centered
        if space == "hybrid":
            knn = hybrid_knn(features, neighbors)
    for seed, path in todo:
        extra = {} if knn is None else {"precomputed_knn": knn, "force_approximation_algorithm": True}
        reduced = UMAP(n_neighbors=neighbors, n_components=5, min_dist=0.0, metric="cosine", random_state=seed, n_jobs=1,
                       **extra).fit_transform(matrix)
        np.save(path, np.nan_to_num(reduced).astype(np.float32))
    return f"{name} {space} n{neighbors} r{run_index} docs={len(matrix)} seeds={len(todo)} {time.perf_counter() - started:.0f}s"


def main() -> None:
    """Reduce the requested windows in parallel worker processes."""

    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--corpus", required=True)
    parser.add_argument("--spaces", nargs="+", required=True)
    parser.add_argument("--runs", nargs="+", type=int, default=list(range(59)))
    parser.add_argument("--seeds", nargs="+", type=int, default=[42, 43, 44])
    parser.add_argument("--neighbors", type=int, default=10)
    parser.add_argument("--workers", type=int, default=4)
    args = parser.parse_args()
    jobs = [(args.corpus, space, r, args.neighbors, tuple(args.seeds)) for r in args.runs for space in args.spaces]
    with get_context("spawn").Pool(args.workers, initializer=_init, initargs=(args.corpus,)) as pool:
        for message in pool.imap_unordered(_reduce, jobs):
            print(message, flush=True)


if __name__ == "__main__":
    main()
