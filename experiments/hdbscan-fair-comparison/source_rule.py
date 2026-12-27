"""Compare source rules for opening a trend on hot clusters and on labelled events (corpus `full`, no LLM, no database).

A hot group has at least 40 posts from 10 channels in the last 24 hours. Rules: `social3` = 3 social posts;
`src2x3` = 2 platforms with 3 posts each; `src2x5`, `src3x3` likewise.
"""

import json
import sys
import warnings
from collections import Counter, defaultdict
from datetime import timedelta
from multiprocessing import get_context
from pathlib import Path

import numpy as np
from common import corpus_of, load_labels
from hdbscan import HDBSCAN
from umap import UMAP

RULES = {"social3": lambda c: sum(v for s, v in c.items() if s != "news") >= 3,
         "src2x3": lambda c: sum(v >= 3 for v in c.values()) >= 2,
         "src2x5": lambda c: sum(v >= 5 for v in c.values()) >= 2,
         "src3x3": lambda c: sum(v >= 3 for v in c.values()) >= 3}
state = {}


def init() -> None:
    """Load the corpus once per worker."""

    warnings.filterwarnings("ignore")
    state["corpus"] = corpus_of("full")


def hot(docs: list, now) -> Counter | None:
    """Return posts per source of the last 24 hours when the group is hot, else None."""

    recent = [d for d in docs if now - timedelta(hours=24) < d.published_at <= now]
    return Counter(d.source for d in recent) if len(recent) >= 40 and len({d.channel for d in recent}) >= 10 else None


def clusters(run_index: int) -> list[dict]:
    """Cluster one window like the chosen setup and return its hot clusters with three titles each."""

    corpus = state["corpus"]
    run = corpus.runs[run_index]
    docs = [corpus.docs[i] for i in run.kept_indices]
    m = corpus.embeddings[list(run.kept_indices)]
    m = m / np.linalg.norm(m, axis=1, keepdims=True)
    m = m - m.mean(axis=0)
    m /= np.linalg.norm(m, axis=1, keepdims=True)
    red = UMAP(n_neighbors=10, n_components=5, min_dist=0.0, metric="cosine", random_state=42, n_jobs=1).fit_transform(m)
    found = HDBSCAN(min_cluster_size=100, min_samples=5).fit(np.nan_to_num(red)).labels_
    out = []
    for c in range(found.max() + 1):
        idx = np.flatnonzero(found == c)
        counts = hot([docs[i] for i in idx], run.evaluated_at)
        if counts:
            order = idx[np.argsort(-(m[idx] @ m[idx].mean(axis=0)))][:3]
            out.append({"run": run_index, "counts": dict(counts), "pass": {n: r(counts) for n, r in RULES.items()},
                        "titles": [docs[i].analysis_text.replace("\n", " ")[:90] for i in order]})
    return out


if __name__ == "__main__":
    with get_context("spawn").Pool(5, initializer=init) as pool:
        rows = [x for part in pool.imap_unordered(clusters, [18, 28, 38, 48, 58]) for x in part]
    print("hot clusters", len(rows), {n: sum(r["pass"][n] for r in rows) for n in RULES})
    for r in rows:
        if len(set(r["pass"].values())) > 1 or not r["pass"]["social3"]:
            print(r["run"], r["counts"], [n for n, v in r["pass"].items() if v], "|", r["titles"][0], "|", r["titles"][1])
    corpus, (labels, _) = corpus_of("full"), load_labels()
    events = defaultdict(list)
    for d in corpus.docs:
        row = labels.get(d.content_item_id)
        if row and not row.unsure and row.label != "noise":
            events[row.label].append(d)
    first = {}
    for name, docs in events.items():
        seen = [(run.index, hot(docs, run.evaluated_at)) for run in corpus.runs]
        seen = [(i, c) for i, c in seen if c]
        if seen:
            first[name] = {"hot_runs": len(seen), **{n: next((i for i, c in seen if r(c)), None) for n, r in RULES.items()}, "at_first": dict(seen[0][1])}
            print(name, first[name])
    Path("results/source-rule.json").write_text(json.dumps({"clusters": rows, "events": first}, ensure_ascii=False, indent=1))
