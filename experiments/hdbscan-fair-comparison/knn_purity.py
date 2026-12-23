"""k-NN purity (k=15) per event before and after UMAP 5D, holding the feature space fixed (does UMAP lose small events?)."""

from __future__ import annotations

import argparse

import numpy as np
from common import CACHE, LARGE_LABELS, SMALL_LABELS, corpus_of, features_of, hybrid_knn, load_labels
from sklearn.neighbors import NearestNeighbors

parser = argparse.ArgumentParser(description=__doc__)
parser.add_argument("--runs", nargs="+", type=int, default=[58])
args = parser.parse_args()
corpus, (truth, _) = corpus_of("flat"), load_labels()
total: dict[tuple[str, str], list[float]] = {}
for r in args.runs:
    run = corpus.runs[r]
    rows = [truth.get(corpus.docs[i].content_item_id) for i in run.kept_indices]
    names = np.array(["?" if row is None or row.unsure else row.label for row in rows])
    features, _ = features_of(corpus, run)
    raw = corpus.embeddings[list(run.kept_indices)]
    neighbors = {"raw": NearestNeighbors(metric="cosine").fit(raw).kneighbors(n_neighbors=15, return_distance=False),
                 "centered": NearestNeighbors(metric="cosine").fit(features.emb_centered).kneighbors(n_neighbors=15, return_distance=False),
                 "hybrid": hybrid_knn(features, 16)[0][:, 1:]}
    for space in ("raw", "centered", "hybrid"):
        reduced = np.load(CACHE / f"flat-{space}-n10-r{r:02d}-s42.npy")
        neighbors[space + "+umap"] = NearestNeighbors().fit(reduced).kneighbors(n_neighbors=15, return_distance=False)
    for space, index in neighbors.items():
        same = names[index] == names[:, None]
        for name in (*LARGE_LABELS, *SMALL_LABELS):
            if (names == name).sum() >= 20:
                total.setdefault((name, space), []).append(float(same[names == name].mean()))
spaces = ["raw", "raw+umap", "centered", "centered+umap", "hybrid", "hybrid+umap"]
print("event", *spaces, sep="\t")
for name in (*LARGE_LABELS, *SMALL_LABELS):
    if (name, "raw") in total:
        print(name, *(f"{np.mean(total[name, s]):.3f}" for s in spaces), sep="\t")
for title, group in (("MEAN large", LARGE_LABELS), ("MEAN small", SMALL_LABELS)):
    print(title, *(f"{np.mean([np.mean(total[n, s]) for n in group if (n, s) in total]):.3f}" for s in spaces), sep="\t")
