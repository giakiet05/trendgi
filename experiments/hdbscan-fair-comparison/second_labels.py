"""Score the last `full` window with topic-labels-20261105: another annotator, and gold/stocks/crypto topics never used for tuning.

Only 439 sampled documents are labeled, so purity counts labeled documents only (`in_cluster`), not the whole cluster.
"""

from __future__ import annotations

import json
import statistics
from collections import Counter, defaultdict
from pathlib import Path

import numpy as np
from common import CACHE, corpus_of, features_of
from hdbscan import HDBSCAN
from sklearn.metrics import adjusted_rand_score

from trend_processor.processing.clustering_strategies import drop_small_clusters
from trend_processor.processing.graph_clustering import build_hybrid_knn_graph, valley_carve_cluster
from trend_processor.processing.story_fragments import merge_repeated_story_fragments

corpus = corpus_of("full")
run = corpus.runs[58]
rows = [json.loads(line) for line in Path("/gt/sets/topic-labels-20261105/labels.jsonl").read_text().splitlines() if line.strip()]
truth = {row["content_item_id"]: row["label"] for row in rows if not row["unsure"]}
names = np.array([truth.get(corpus.docs[i].content_item_id, "") for i in run.kept_indices])
targets = sorted(set(truth.values()) - {"other_meaningful", "out_of_scope"})
features, texts = features_of(corpus, run)
graph = build_hybrid_knn_graph(features)
scores = defaultdict(list)
for seed in (42, 43, 44):
    reduced = np.load(CACHE / f"full-hybrid-n10-r58-s{seed}.npy")
    arms = {"vc": merge_repeated_story_fragments(valley_carve_cluster(graph, features, seed=seed), features, texts)}
    for size, samples in ((18, 15), (50, 5)):
        arms[f"hybrid:{size}:{samples}"] = HDBSCAN(min_cluster_size=size, min_samples=samples).fit(reduced).labels_
    for arm, labels in arms.items():
        for gate in (0, 100):
            kept = drop_small_clusters(np.asarray(labels), gate)
            mask = np.isin(names, targets)
            unique = np.where(kept < 0, -np.arange(len(kept)) - 1, kept)
            topics = {}
            for name in targets:
                hits = Counter(kept[(names == name) & (kept >= 0)].tolist())
                best, count = hits.most_common(1)[0] if hits else (None, 0)
                inside = int(((kept == best) & (names != "")).sum()) if hits else 0
                topics[name] = (round(count / max((names == name).sum(), 1), 2), round(count / inside, 2) if inside else 0.0)
            scores[arm, gate].append((adjusted_rand_score(names[mask], unique[mask]), topics))
print("targets", {n: int((names == n).sum()) for n in targets})
for key, items in scores.items():
    mean = {n: tuple(round(statistics.mean(t[n][k] for _, t in items), 2) for k in (0, 1)) for n in targets}
    print(key, "ARI", round(statistics.mean(a for a, _ in items), 3), "(coverage, purity)", mean)
