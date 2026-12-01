"""Run one stage of the daily clustering experiment on an exported window and write its output.

    python daily_cli.py stage-a --min-cluster-size 30 --seed 42 --out data/runs/stage-a-m30-s42
    python daily_cli.py stage-b --stage-a data/runs/stage-a-m30-s42 --link cc0.85 --seed 42 --runs data/runs

Stage A writes `<out>/stage_a.npz` (daily-cluster ID per document, centroids, sizes, days) and `<out>/stage_a.json`.
Stage B writes two arms under `--runs`, `d<m>-<link>-out-s<seed>` (daily outliers stay outliers) and
`d<m>-<link>-asg-s<seed>` (outliers join the nearest topic at centered cosine >= `--assign-threshold`), each with
`labels.npy` (-1 outlier) and `cluster.json` in the layout evaluate.py of the two-stage lab reads.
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
from twostage import load_window

from daily import assign_noise, center, centroids_of, document_topics, link_components, link_hdbscan, stage_a

logger = logging.getLogger("daily_hdbscan.cli")
# Chosen from the stage-A output of the 19k window (m30, seed 42) before scoring: about the 25th percentile of the
# centered cosine between a clustered post and its own daily-cluster centroid (see REPORT.md).
DEFAULT_ASSIGN_THRESHOLD = 0.55


def now() -> str:
    """Return the current UTC time as `YYYY-MM-DDTHH:MM:SSZ`."""

    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def write_arm(directory: Path, labels: np.ndarray, facts: dict) -> None:
    """Write one arm's labels and facts.

    Args:
        directory: Arm run directory.
        labels: Topic per document (-1 outlier).
        facts: Arm facts; document, cluster and outlier counts are added.
    """

    directory.mkdir(parents=True, exist_ok=True)
    np.save(directory / "labels.npy", np.asarray(labels, dtype=np.int32))
    sizes = np.bincount(labels[labels >= 0]) if (labels >= 0).any() else np.zeros(0, dtype=np.int64)
    facts = {**facts, "documents": int(len(labels)), "clusters": int((sizes > 0).sum()), "outliers": int((labels < 0).sum()),
             "topic_size_quantiles": [int(value) for value in np.quantile(sizes[sizes > 0], [0, 0.5, 0.9, 1])] if len(sizes) else [],
             "finished_at": now()}
    (directory / "cluster.json").write_text(json.dumps(facts, indent=2) + "\n", encoding="utf-8")
    logger.info("arm written: %s", json.dumps({key: facts[key] for key in ("arm", "clusters", "outliers")}))


def run_stage_a(args: argparse.Namespace) -> int:
    """Cluster every day and save the daily clusters."""

    window = load_window(args.window)
    started = time.perf_counter()
    assignment, centroids, sizes, cluster_days, days = stage_a(window.embeddings, window.days, args.seed, args.min_cluster_size)
    seconds = round(time.perf_counter() - started, 1)
    args.out.mkdir(parents=True, exist_ok=True)
    np.savez(args.out / "stage_a.npz", assignment=assignment, centroids=centroids, sizes=sizes, days=cluster_days)
    # Cosine of each clustered post to its own daily centroid: the scale the noise-assignment threshold lives on.
    clustered = assignment >= 0
    own = np.einsum("ij,ij->i", np.asarray(window.embeddings[clustered], dtype=np.float32), centroids[assignment[clustered]])
    facts = {"stage": "a", "seed": args.seed, "min_cluster_size": args.min_cluster_size, "documents": int(len(assignment)),
             "daily_clusters": int(len(sizes)), "outliers": int((assignment < 0).sum()), "seconds": seconds,
             "own_centroid_cosine_quantiles": {str(q): round(float(np.quantile(own, q)), 4) for q in (0.05, 0.1, 0.25, 0.5)} if len(own) else {},
             "days": days, "finished_at": now()}
    (args.out / "stage_a.json").write_text(json.dumps(facts, indent=2) + "\n", encoding="utf-8")
    logger.info("stage a done: %s", json.dumps({key: facts[key] for key in ("daily_clusters", "outliers", "seconds")}))
    return 0


def run_stage_b(args: argparse.Namespace) -> int:
    """Link the daily clusters of one stage-A output and write both noise variants."""

    window = load_window(args.window)
    stage = np.load(args.stage_a / "stage_a.npz")
    stage_facts = json.loads((args.stage_a / "stage_a.json").read_text(encoding="utf-8"))
    started = time.perf_counter()
    centered = center(window.embeddings)
    if args.link == "hdb":
        # UMAP sees raw centroids, like the pipeline's UMAP sees raw post vectors.
        topic_of, link_facts = link_hdbscan(stage["centroids"], stage["sizes"], args.seed)
    else:
        threshold = float(args.link.removeprefix("cc"))
        centered_centroids, _ = centroids_of(centered, stage["assignment"], len(stage["sizes"]))
        topic_of, link_facts = link_components(centered_centroids, threshold), {"threshold": threshold, "cosine": "centered"}
    labels = document_topics(stage["assignment"], topic_of)
    link_seconds = round(time.perf_counter() - started, 2)
    multi_day = {}
    for topic, day in zip(topic_of.tolist(), stage["days"].tolist(), strict=True):
        multi_day.setdefault(topic, set()).add(day)
    base = {"stage_a": args.stage_a.name, "seed": args.seed, "daily_min_cluster_size": stage_facts["min_cluster_size"],
            "link": args.link, **link_facts, "daily_clusters": int(len(topic_of)),
            "multi_day_topics": sum(len(found) > 1 for found in multi_day.values()), "link_seconds": link_seconds}
    name = f"d{stage_facts['min_cluster_size']}-{args.link.replace('.', '')}"
    out = args.runs / f"{name}-out-s{args.seed}"
    write_arm(out, labels, {**base, "arm": f"{name}-out", "noise": "outlier"})
    started = time.perf_counter()
    assigned, count = assign_noise(centered, labels, args.assign_threshold)
    write_arm(args.runs / f"{name}-asg-s{args.seed}", assigned,
              {**base, "arm": f"{name}-asg", "noise": "assign", "assign_threshold": args.assign_threshold,
               "assigned": count, "assign_seconds": round(time.perf_counter() - started, 2)})
    return 0


def main(argv: list[str] | None = None) -> int:
    """Parse arguments and run the chosen stage.

    Args:
        argv: Command-line arguments; defaults to `sys.argv[1:]`.

    Returns:
        Process exit code.
    """

    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("stage", choices=["stage-a", "stage-b"])
    parser.add_argument("--window", type=Path, default=Path("data/window"))
    parser.add_argument("--seed", type=int, default=42)
    parser.add_argument("--min-cluster-size", type=int, default=30, help="daily HDBSCAN min_cluster_size (stage-a)")
    parser.add_argument("--out", type=Path, help="stage-a output directory")
    parser.add_argument("--stage-a", type=Path, help="stage-a output to link (stage-b)")
    parser.add_argument("--link", help="cc<cosine> (connected components) or hdb (stage-b)")
    parser.add_argument("--assign-threshold", type=float, default=DEFAULT_ASSIGN_THRESHOLD)
    parser.add_argument("--runs", type=Path, default=Path("data/runs"), help="where stage-b writes its arms")
    args = parser.parse_args(argv)
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s %(message)s")
    if args.stage == "stage-a":
        if args.out is None:
            parser.error("stage-a needs --out")
        return run_stage_a(args)
    if args.stage_a is None or args.link is None or not (args.link == "hdb" or args.link.startswith("cc")):
        parser.error("stage-b needs --stage-a and --link cc<cosine>|hdb")
    return run_stage_b(args)


if __name__ == "__main__":
    sys.exit(main())
