"""Check the 35% source cap on centered HDBSCAN: event quality and how news-heavy the clusters are.

Two mixes per window: `real` as collected, `news60` with social posts sampled down until news is 60% (the skew
seen in production on 05/12). Each mix is clustered without a cap and with the 35% cap. No LLM, no database.
"""

import json
import warnings
from collections import Counter
from multiprocessing import get_context
from pathlib import Path

import numpy as np
from common import corpus_of, event_scores, load_labels
from hdbscan import HDBSCAN
from umap import UMAP

from trend_processor.processing.source_balance import cap_source_share

state = {}


def init() -> None:
    """Load the corpus and event labels once per worker."""

    warnings.filterwarnings("ignore")
    state["corpus"], (labels, _) = corpus_of("full"), load_labels()
    state["truth"] = {i: (None if row.unsure else row.label) for i, row in labels.items()}


def job(args: tuple[int, int, str, float | None]) -> dict:
    """Cluster one window, seed, mix and cap; return cluster make-up and event scores."""

    run_index, seed, mix, cap = args
    corpus = state["corpus"]
    kept = np.array(corpus.runs[run_index].kept_indices)
    news = np.array([corpus.docs[i].source == "news" for i in kept])
    if mix == "news60":
        social = np.flatnonzero(~news)
        size = min(len(social), round(news.sum() * 40 / 60))
        keep = np.sort(np.concatenate([np.flatnonzero(news), np.random.default_rng(seed).choice(social, size, replace=False)]))
        kept = kept[keep]
    documents, dropped = cap_source_share([corpus.docs[i] for i in kept], cap, salt="42")
    before = Counter(corpus.docs[i].source for i in kept)
    matrix = corpus.embeddings[[d.index for d in documents]]
    matrix = matrix / np.linalg.norm(matrix, axis=1, keepdims=True)
    matrix = matrix - matrix.mean(axis=0)
    matrix /= np.linalg.norm(matrix, axis=1, keepdims=True)
    reduced = UMAP(n_neighbors=10, n_components=5, min_dist=0.0, metric="cosine", random_state=seed, n_jobs=1).fit_transform(matrix)
    found = HDBSCAN(min_cluster_size=100, min_samples=5).fit(np.nan_to_num(reduced)).labels_
    shares = []
    for c in range(found.max() + 1):
        members = np.flatnonzero(found == c)
        shares.append(sum(documents[i].source == "news" for i in members) / len(members))
    scores = event_scores(found, [state["truth"].get(d.content_item_id) for d in documents])
    clean = sorted(n for n, e in scores["events"].items() if e["purity"] >= 0.7 and e["coverage"] >= 0.5)
    return {"run": run_index, "seed": seed, "mix": mix, "cap": cap, "docs": len(documents), "before": dict(before), "dropped": dropped,
            "clusters": len(shares), "news_only": sum(s >= 0.9 for s in shares), "social_led": sum(s < 0.5 for s in shares),
            "events": len(scores["events"]), "clean": clean, "outliers": round(scores["outliers"], 3)}


if __name__ == "__main__":
    jobs = [(r, s, m, c) for r in (30, 58) for s in (42, 43) for m in ("real", "news60") for c in (None, 0.35)]
    rows = []
    with get_context("spawn").Pool(5, initializer=init) as pool:
        for row in pool.imap(job, jobs, chunksize=1):
            rows.append(row)
            print({k: v for k, v in row.items() if k != "clean"}, "clean", len(row["clean"]), flush=True)
    Path("results/source-cap.json").write_text(json.dumps(rows, indent=1))
