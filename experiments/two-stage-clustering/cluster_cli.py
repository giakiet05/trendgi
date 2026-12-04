"""Cluster the exported window with one arm of the experiment and write document labels.

    python cluster_cli.py full --seed 42 --out data/runs/full-s42
    python cluster_cli.py sample --seed 42 --fraction 0.3 --out data/runs/sample30-s42
    python cluster_cli.py stage2 --stage1 data/runs/k3000-day-s42 --weighting posts --seed 42 --out data/runs/k3000-day-posts-s42
    python cluster_cli.py full --n 300000 --out data/cost/full-300000      # cost only: noisy copies of the window

Writes `<out>/labels.npy` (label per document, -1 outlier) and `<out>/cluster.json` (arm, timings, cluster count).
Cost runs (`--n` above the window size) skip writing labels: their quality is not measured.
"""

from __future__ import annotations

import argparse
import json
import logging
import sys
import time
from datetime import datetime, timezone
from pathlib import Path

import numpy as np

from twostage import copy_rows, full_clustering, load_window, map_back, sample_fit, stage2

logger = logging.getLogger("two_stage.cluster")


def window_matrix(window_dir: Path, total: int | None) -> tuple[np.ndarray, list[dict], np.ndarray]:
    """Load the window, optionally grown to `total` rows with synthetic copies.

    Args:
        window_dir: Export directory.
        total: Rows wanted; None keeps the window.

    Returns:
        Embeddings, metadata of the base rows and day index per row (copies keep their original's day).
    """

    window = load_window(window_dir)
    if total is None or total == len(window.meta):
        return window.embeddings, window.meta, window.days
    ids = np.arange(total, dtype=np.int64)
    return copy_rows(window.embeddings, ids), window.meta, window.days[ids % len(window.meta)]


def main(argv: list[str] | None = None) -> int:
    """Run one arm and write its labels.

    Args:
        argv: Command-line arguments; defaults to `sys.argv[1:]`.

    Returns:
        Process exit code.
    """

    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("arm", choices=["full", "sample", "stage2"])
    parser.add_argument("--window", type=Path, default=Path("data/window"))
    parser.add_argument("--seed", type=int, default=42)
    parser.add_argument("--n", type=int, help="documents including synthetic copies (cost runs only)")
    parser.add_argument("--fraction", type=float, default=0.3, help="sample share of the sample arm")
    parser.add_argument("--stage1", type=Path, help="stage-1 output directory (stage2 arm)")
    parser.add_argument("--weighting", choices=["repeat", "posts"], help="stage-2 weighting (stage2 arm)")
    parser.add_argument("--out", type=Path, required=True)
    args = parser.parse_args(argv)
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s %(message)s")
    started = time.perf_counter()
    facts: dict = {"arm": args.arm, "seed": args.seed}
    if args.arm == "stage2":
        if args.stage1 is None or args.weighting is None:
            parser.error("stage2 needs --stage1 and --weighting")
        # Stage 2 reads only centroids and sizes; the per-document assignment is just an index lookup.
        stage = np.load(args.stage1 / "stage1.npz")
        micro, facts["stage2"] = stage2(stage["centroids"], stage["sizes"], args.seed, args.weighting)
        labels = map_back(stage["assignment"], micro)
        facts.update({"stage1": args.stage1.name, "weighting": args.weighting, "micro_clusters": int(len(micro)),
                      "noise_micro_clusters": int((micro < 0).sum())})
    else:
        embeddings, meta, days = window_matrix(args.window, args.n)
        if args.arm == "full":
            labels, facts["phases"] = full_clustering(embeddings, args.seed)
        else:
            keys = [f"{meta[index % len(meta)]['source']}/{day}" for index, day in enumerate(days)]
            labels, facts["phases"] = sample_fit(embeddings, keys, args.seed, args.fraction)
            facts["fraction"] = args.fraction
    facts.update({"documents": int(len(labels)), "clusters": int(len(set(labels.tolist()) - {-1})),
                  "outliers": int((labels < 0).sum()), "seconds": round(time.perf_counter() - started, 1),
                  "finished_at": datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")})
    args.out.mkdir(parents=True, exist_ok=True)
    if args.n is None:
        np.save(args.out / "labels.npy", np.asarray(labels, dtype=np.int32))
    (args.out / "cluster.json").write_text(json.dumps(facts, indent=2) + "\n", encoding="utf-8")
    logger.info("clustered: %s", json.dumps(facts))
    return 0


if __name__ == "__main__":
    sys.exit(main())
