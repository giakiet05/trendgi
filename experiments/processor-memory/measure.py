"""Measure the peak memory of the heavy processing steps on synthetic vectors, one step per process.

Run it once with the old sources and once with the new ones on PYTHONPATH (see REPORT.md), then compare the numbers and
the digests of the results. MongoDB is replaced by a generator, so only the worker's own memory is counted.
"""

from __future__ import annotations

import argparse
import hashlib
import inspect
import json
import resource
import time
from collections.abc import Iterator

import numpy as np

DIMENSIONS, STORIES, GATED_EVERY = 1024, 60, 19
KEY = "encoder"


def vector(index: int) -> np.ndarray:
    """Return the stored vector of one document: a shared direction, a story and noise."""

    rng = np.random.default_rng(index)
    base = np.random.default_rng(10**9).normal(0, 1, DIMENSIONS)
    # A third of the documents belongs to no story.
    story = np.random.default_rng(10**8 + index % STORIES).normal(0, 1, DIMENSIONS) if index % 3 else 0
    row = 3 * base + story + rng.normal(0, 0.6, DIMENSIONS)
    return (row / np.linalg.norm(row)).astype(np.float32)


class Collection:
    """Stand in for `document_embeddings`."""

    def find(self, query: dict, projection: dict | None = None) -> Iterator[dict]:
        """Yield one stored row per requested ID."""

        from trend_processor.processing.embedding import to_binary

        for identifier in query["_id"]["$in"]:
            name = identifier[:10]
            yield {"document_id": name, "vector": to_binary(vector(int(name)))}


def digest(*arrays: np.ndarray) -> str:
    """Hash results, so two versions can be compared without storing them."""

    return hashlib.sha256(b"".join(np.ascontiguousarray(array).tobytes() for array in arrays)).hexdigest()[:16]


def main() -> None:
    """Run one step and print its peak, duration and result digest."""

    parser = argparse.ArgumentParser()
    parser.add_argument("step", choices=("idle", "load", "filter", "cluster"))
    parser.add_argument("documents", type=int)
    arguments = parser.parse_args()

    from trend_processor.processing.clustering import cluster_documents
    from trend_processor.processing.relevance import query_relevance
    from trend_processor.steps.embed_documents import load_matrix
    from trend_processor.storage.processing import EMBEDDINGS, EligibleDocument
    from trend_processor.worker.schemas import ProcessingParameters

    started, result, phases = time.perf_counter(), "", {}
    if arguments.step != "idle":
        documents = [EligibleDocument(f"{index:010d}", str(index), "news", None, "", None) for index in range(arguments.documents)]
        matrix = load_matrix({EMBEDDINGS: Collection()}, documents, KEY)
        result = digest(matrix)
        started = time.perf_counter()
        if arguments.step == "filter":
            queries = {f"q{number}": vector(10**7 + number) for number in range(300)}
            own = [(f"q{index % 300}",) if index % GATED_EVERY == 0 else () for index in range(len(documents))]
            result = digest(np.round(query_relevance(matrix, own, queries), 6))
        if arguments.step == "cluster":
            options = {}
            if "restore" in inspect.signature(cluster_documents).parameters:
                from trend_processor.steps.embed_documents import reload_matrix

                options["restore"] = lambda target: reload_matrix({EMBEDDINGS: Collection()}, documents, KEY, target)
            found = cluster_documents(matrix, ProcessingParameters(), on_phase=lambda name, seconds: phases.__setitem__(name, round(seconds, 1)),
                                      **options)
            result = digest(np.asarray(found.labels), *(cluster.centroid for cluster in found.clusters)) + f" {len(found.clusters)} clusters"
    print(json.dumps({"step": arguments.step, "documents": arguments.documents, "seconds": round(time.perf_counter() - started, 1),
                      "peak_mb": resource.getrusage(resource.RUSAGE_SELF).ru_maxrss // 1024, "result": result, "phases": phases}))


if __name__ == "__main__":
    main()
