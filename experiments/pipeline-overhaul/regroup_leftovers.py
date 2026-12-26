"""Cluster again only what a run left over: outliers and clusters the language model dropped as not one story.

Read only, no language model. Compares ways to cluster the leftovers over several seeds and prints JSON lines:
one per run, method and seed. `found` lists labelled events that got a cluster of their own.

Usage: python regroup_leftovers.py SERIES LABELS.jsonl RUN,RUN,... SEED,SEED,... METHOD,METHOD,... [WORKERS]
"""

import json
import os
import sys
from collections import Counter, defaultdict
from concurrent.futures import ProcessPoolExecutor
from datetime import timedelta

import numpy as np
from pymongo import MongoClient

from trend_processor.processing.clustering import center, cluster, reduce, unit_rows
from trend_processor.worker.schemas import ProcessingParameters

MIN_SIZE, OWN_SHARE = 40, 0.6


def database():
    """Open the lab database named by the processor environment."""

    return MongoClient(os.environ["PROCESSOR_MONGODB_URI"])[os.environ["PROCESSOR_MONGODB_DATABASE"]]


def leftovers(db, run_id):
    """Return the leftover posts of a run in a fixed order, with their vectors and the evaluation time."""

    rows = list(db.run_documents.find({"run_id": run_id, "excluded_reason": None}).sort("document_id", 1))
    dropped = {c["label"] for c in db.run_clusters.find({"run_id": run_id}, {"label": 1, "decision": 1})
               if (c.get("decision") or {}).get("reason") == "NOT_ONE_STORY"}
    # A loose post already counts for a topic, so it is not a leftover.
    left = [r for r in rows if not r.get("topic_id") and (r["cluster_label"] in (None, -1) or r["cluster_label"] in dropped)]
    ids, vectors = [r["document_id"] for r in left], {}
    for start in range(0, len(ids), 2000):
        for e in db.document_embeddings.find({"document_id": {"$in": ids[start:start + 2000]}, "identity.model": {"$regex": "e5-large"}},
                                             {"document_id": 1, "vector": 1}):
            vectors[e["document_id"]] = np.frombuffer(e["vector"], dtype="<f4")
    left = [r for r in left if r["document_id"] in vectors]
    return left, np.stack([vectors[r["document_id"]] for r in left]), rows[0]["evaluated_at"]


def tree_labels(vectors, distance):
    """Merge posts bottom up by mean cosine distance of the centred vectors; no UMAP and no random seed."""

    from sklearn.cluster import AgglomerativeClustering

    labels = AgglomerativeClustering(n_clusters=None, metric="cosine", linkage="average",
                                     distance_threshold=distance).fit(vectors).labels_
    sizes = Counter(labels.tolist())
    return np.asarray([label if sizes[label] >= MIN_SIZE else -1 for label in labels.tolist()])


def group(vectors, method, seed):
    """Return a cluster label per leftover post; -1 is no cluster."""

    if method.startswith("tree"):
        return tree_labels(vectors, float(method[4:]))
    params = ProcessingParameters(seed=seed, min_cluster_size=MIN_SIZE,
                                  cluster_selection_method="leaf" if method.startswith("leaf") else "eom",
                                  umap_components=int(method[4:] or 5) if method.startswith("umap") else 5)
    return cluster(reduce(vectors, params), params)


def heat(rows, at):
    """Count posts, channels and sources of the last 24 hours."""

    day = [r for r in rows if at - timedelta(hours=24) < r["published_at"] <= at]
    return [len(day), len({r["channel"] for r in day}), len({r["source"] for r in day})]


def is_hot(counts):
    """Tell whether the counts pass the opening gate of a trend."""

    return counts[0] >= 40 and counts[1] >= 10 and counts[2] >= 3


def central_posts(db, members, index, vectors, count=6):
    """Return the opening words of the posts nearest the middle of a cluster, for reading by hand."""

    places = [index[r["document_id"]] for r in members]
    order = np.argsort(-(vectors[places] @ vectors[places].mean(axis=0)))[:count]
    ids = [members[i]["document_id"] for i in order]
    texts = {d["_id"]: d for d in db.item_documents.find({"_id": {"$in": ids}}, {"analysis_text": 1})}
    return [" ".join((texts.get(i) or {}).get("analysis_text", "").split())[:110] for i in ids]


def one_run(task):
    """Cluster the leftovers of one run with every method and seed."""

    series, labels_path, number, seeds, methods = task
    db = database()
    run_id = db.backtest_series.find_one({"name": series})["run_ids"][number - 1]
    label = {r["content_item_id"]: r["label"] for r in map(json.loads, open(labels_path))}
    rows, raw, at = leftovers(db, run_id)
    vectors, _mean = center(unit_rows(raw))
    index = {r["document_id"]: i for i, r in enumerate(rows)}
    total = Counter(label.get(r["content_item_id"]) for r in rows)
    lines = []
    for method in methods:
        for seed in seeds[:1] if method.startswith("tree") else seeds:
            clusters = defaultdict(list)
            for row, value in zip(rows, group(vectors, method, seed), strict=True):
                if value >= 0:
                    clusters[int(value)].append(row)
            found, hot, shown = {}, 0, []
            for members in clusters.values():
                counts = heat(members, at)
                if is_hot(counts):
                    hot += 1
                    shown.append([len(members), *counts, central_posts(db, members, index, vectors)])
                name, n = Counter(label.get(r["content_item_id"]) for r in members).most_common(1)[0]
                if name not in ("noise", None) and n >= OWN_SHARE * len(members) and n > found.get(name, [0])[0]:
                    found[name] = [n, len(members), total[name], *counts]
            lines.append({"run": number, "method": method, "seed": seed, "posts": len(rows), "clusters": len(clusters),
                          "hot": hot, "largest": max(map(len, clusters.values()), default=0), "found": found, "hot_clusters": shown,
                          "present": {k: v for k, v in total.items() if k not in ("noise", None) and v >= MIN_SIZE}})
    return lines


if __name__ == "__main__":
    series, labels_path, runs, seeds, methods = sys.argv[1:6]
    tasks = [(series, labels_path, n, list(map(int, seeds.split(","))), methods.split(",")) for n in map(int, runs.split(","))]
    with ProcessPoolExecutor(int(sys.argv[6]) if len(sys.argv) > 6 else 4) as pool:
        for lines in pool.map(one_run, tasks):
            for line in lines:
                print(json.dumps(line), flush=True)
