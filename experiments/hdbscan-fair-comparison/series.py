"""End-to-end replay (59 windows, 3 seeds): clustering differs, matching and trend rules are identical for every arm."""

from __future__ import annotations

import argparse
import json
import statistics
from pathlib import Path

import numpy as np
from common import CACHE, corpus_of, features_of, load_labels
from harness import score_goal
from hdbscan import HDBSCAN
from match_variants import SmartMatchConfig, run_smart_series
from screen import merged

from trend_processor.processing.clustering_strategies import drop_small_clusters
from trend_processor.processing.graph_clustering import build_hybrid_knn_graph, valley_carve_cluster
from trend_processor.processing.story_fragments import merge_repeated_story_fragments


def main() -> None:
    """Label all windows for each arm, replay the series and write scores."""

    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--corpus", default="flat")
    parser.add_argument("--neighbors", type=int, default=10)
    parser.add_argument("--arms", nargs="+", required=True,
                        help="`vc` or `<space>:<min_cluster_size>:<min_samples>:<eom|leaf>[:merge]`; every arm runs with gates")
    parser.add_argument("--gates", nargs="+", type=int, default=[0, 100])
    parser.add_argument("--out", type=Path, required=True)
    args = parser.parse_args()
    corpus, (labels, expectations) = corpus_of(args.corpus), load_labels()
    match = SmartMatchConfig(**json.loads(Path("/scripts/winner_config.json").read_text())["smart_match"])
    ecco = frozenset(i for i, row in labels.items() if row.label == "ecco" and not row.unsure)
    partitions: dict[tuple[str, int, int], np.ndarray] = {}
    for run in corpus.runs:
        features, texts = features_of(corpus, run)
        graph = build_hybrid_knn_graph(features)
        for arm in args.arms:
            for seed in (42, 43, 44):
                if arm == "vc":
                    found = merge_repeated_story_fragments(valley_carve_cluster(graph, features, seed=seed), features, texts)
                else:
                    space, size, samples, method, *join = arm.split(":")
                    reduced = np.load(CACHE / f"{args.corpus}-{space}-n{args.neighbors}-r{run.index:02d}-s{seed}.npy")
                    found = HDBSCAN(min_cluster_size=int(size), min_samples=int(samples), cluster_selection_method=method).fit(reduced).labels_
                    if join:
                        found = merged(found, graph, features)
                partitions[arm, seed, run.index] = found
        print("labels", run.index, flush=True)
    report = []
    for arm in args.arms:
        for gate in args.gates:
            scores = []
            for seed in (42, 43, 44):
                output = run_smart_series(corpus, seed=seed, match_cfg=match, namespace=f"{arm}-{gate}-{seed}", ecco_items=ecco,
                                          cluster_fn=lambda _c, run, s, a=arm, g=gate: drop_small_clusters(partitions[a, s, run.index], g))
                scores.append(score_goal(output, corpus, labels, expectations))
            row = {"arm": arm, "gate": gate, "expectations": [s["expectations_met"]["percent"] for s in scores],
                   "all_met": [s["expectations_met"]["labels_all_met"] for s in scores],
                   "ari": [s["partition"]["ari"] for s in scores], "false_positives": [s["false_positives"]["count"] for s in scores],
                   "small_purity_met": [s["small_purity_met_count"] for s in scores],
                   "topics_per_run": [s["topics_per_run_mean"] for s in scores],
                   "labels": [{n: {k: v[k] for k in ("coverage", "purity", "fragments", "met", "checked", "all_met")}
                               for n, v in s["full_report"]["trends_by_label"].items()} for s in scores]}
            report.append(row)
            args.out.write_text(json.dumps(report, indent=1))
            print(arm, gate, *(round(statistics.mean(row[k]), 3) for k in ("expectations", "all_met", "ari", "false_positives", "small_purity_met", "topics_per_run")), row["expectations"], flush=True)


if __name__ == "__main__":
    main()
