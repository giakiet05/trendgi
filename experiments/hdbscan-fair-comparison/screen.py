"""Cluster-level comparison on a few windows: every partition is scored before any topic matching or trend rule."""

from __future__ import annotations

import argparse
import itertools
import json
import statistics
from collections import defaultdict
from pathlib import Path

import numpy as np
from common import CACHE, LARGE_LABELS, corpus_of, event_scores, features_of, load_labels
from hdbscan import HDBSCAN
from sklearn.metrics import adjusted_rand_score

from trend_processor.processing.clustering_strategies import drop_small_clusters
from trend_processor.processing.graph_clustering import (
    build_hybrid_knn_graph,
    conductance_agglomerative_merge,
    louvain_communities,
    valley_carve_cluster,
)
from trend_processor.processing.story_fragments import merge_repeated_story_fragments


def merged(labels: np.ndarray, graph, features) -> np.ndarray:
    """Join HDBSCAN pieces with valley_carve's own macro merge rule (same thresholds as its coarse stage)."""

    groups = [np.flatnonzero(labels == value).astype(np.int32) for value in np.unique(labels[labels >= 0])]
    groups = conductance_agglomerative_merge(groups, graph, features, merge_min_cond=0.01, merge_emb_cos=0.82, merge_lex_cos=0.48)
    result = np.full(len(labels), -1, dtype=int)
    for value, group in enumerate(groups):
        result[group] = value
    return result


def main() -> None:
    """Score every configuration on the requested windows and write rows plus a summary."""

    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--corpus", default="flat")
    parser.add_argument("--runs", nargs="+", type=int, default=[18, 26, 34, 42, 50, 58])
    parser.add_argument("--neighbors", type=int, default=10)
    parser.add_argument("--spaces", nargs="+", default=["raw", "centered", "hybrid"])
    parser.add_argument("--out", type=Path, required=True)
    args = parser.parse_args()
    corpus, (truth, _) = corpus_of(args.corpus), load_labels()
    rows: dict[str, list[dict]] = defaultdict(list)
    seeds_of: dict[tuple[str, int], list[np.ndarray]] = defaultdict(list)
    for run_index in args.runs:
        run = corpus.runs[run_index]
        features, texts = features_of(corpus, run)
        graph = build_hybrid_knn_graph(features)
        names = []
        for i in run.kept_indices:
            row = truth.get(corpus.docs[i].content_item_id)
            names.append(None if row is None or row.unsure else row.label)

        def record(name: str, labels: np.ndarray) -> None:
            """Score a partition as is and with the production size gate of 100."""

            for gate in (0, 100):
                kept = drop_small_clusters(labels, gate) if gate else labels
                key = f"{name}|gate{gate}"
                rows[key].append({"run": run_index, **event_scores(kept, names)})
                seeds_of[key, run_index].append(kept)

        for seed in (42, 43, 44):
            carve = valley_carve_cluster(graph, features, seed=seed)
            record("valley_carve", merge_repeated_story_fragments(carve, features, texts))
            record("louvain_only", drop_small_clusters(louvain_communities(graph, resolution=0.8, seed=seed), 18))
            for space in args.spaces:
                reduced = np.load(CACHE / f"{args.corpus}-{space}-n{args.neighbors}-r{run_index:02d}-s{seed}.npy")
                for size, samples, method in itertools.product((18, 30, 50, 100), (5, 15), ("eom", "leaf")):
                    labels = HDBSCAN(min_cluster_size=size, min_samples=samples, cluster_selection_method=method).fit(reduced).labels_
                    record(f"hdbscan-{space}-m{size}-s{samples}-{method}", labels)
                    if space == "hybrid" and size < 100:
                        record(f"hdbscan-{space}-m{size}-s{samples}-{method}+merge", merged(labels, graph, features))
        print("run", run_index, "done", flush=True)
    summary = []
    for key, items in rows.items():
        events = [(name, e) for item in items for name, e in item["events"].items()]
        def clean(group: list) -> str:
            return f"{sum(e['purity'] >= 0.7 and e['coverage'] >= 0.5 for _, e in group)}/{len(group)}"
        big, small = [x for x in events if x[0] in LARGE_LABELS], [x for x in events if x[0] not in LARGE_LABELS]
        stability = [adjusted_rand_score(a, b) for r in args.runs for a, b in itertools.combinations(seeds_of[key, r], 2)]
        summary.append({"config": key, "clean": clean(events), "clean_large": clean(big), "clean_small": clean(small),
                        "f1_large": round(statistics.mean(e["f1"] for _, e in big), 3),
                        "f1_small": round(statistics.mean(e["f1"] for _, e in small), 3),
                        "pieces_large": round(statistics.mean(e["pieces"] for _, e in big), 2),
                        "clusters": round(statistics.mean(i["clusters"] for i in items), 1),
                        "outliers": round(statistics.mean(i["outliers"] for i in items), 3),
                        "seed_ari": round(statistics.mean(stability), 3)})
    summary.sort(key=lambda s: -(s["f1_large"] + s["f1_small"]))
    args.out.parent.mkdir(exist_ok=True)
    args.out.write_text(json.dumps({"runs": args.runs, "corpus": args.corpus, "neighbors": args.neighbors, "summary": summary, "rows": rows}))
    for s in summary:
        print(*s.values(), sep="\t")


if __name__ == "__main__":
    main()
