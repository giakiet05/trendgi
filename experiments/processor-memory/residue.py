"""Measure what the worker still holds after clustering, once every result is dropped and memory was returned."""

from __future__ import annotations

import sys
from pathlib import Path


def resident_mb() -> int:
    """Return the current resident size in mebibytes."""

    line = next(line for line in Path("/proc/self/status").read_text().splitlines() if line.startswith("VmRSS:"))
    return int(line.split()[1]) // 1024


def main() -> None:
    """Import the libraries, cluster twice at different sizes and print the resident size after each stage."""

    from measure import vector
    from trend_processor.spark import release_process_memory

    print("start", resident_mb())
    import hdbscan.validity  # noqa: F401
    import numpy as np
    import sklearn.metrics  # noqa: F401
    import umap  # noqa: F401
    from trend_processor.processing.clustering import cluster_documents
    from trend_processor.worker.schemas import ProcessingParameters

    print("libraries", resident_mb())
    for count in map(int, sys.argv[1:]):
        cluster_documents(np.stack([vector(index) for index in range(count)]), ProcessingParameters())
        release_process_memory()
        print("after", count, resident_mb())


if __name__ == "__main__":
    main()
