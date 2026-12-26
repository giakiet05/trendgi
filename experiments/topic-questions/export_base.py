"""Dump the light structure of one backtest series. Read-only on MongoDB; runs inside the processor container.

Reads the series name on stdin and prints JSON: runs, topics, cluster decisions, checks, the posts each topic held in each
run, cluster centroids and the mean vector of every window. No post text. Only runs listed in `backtest_series.run_ids`
are read, because a cancelled run left rows behind.
"""

import base64
import json
import sys

import numpy as np
from pymongo import MongoClient

from trend_processor.config import Settings
from trend_processor.processing.embedding import from_binary
from trend_processor.storage.processing import vector_key

DATABASE, BATCH = "trend_overhaul", 2000
TOPIC_FIELDS = ("name", "subject", "matter", "domain", "created_at", "created_by_run_id", "removed", "anchor_document_ids")


def encoded(vector):
    """Return a vector as base64 float32."""

    return base64.b64encode(np.asarray(vector, "float32").tobytes()).decode()


def main():
    """Print the dump of the series named on stdin."""

    name = sys.stdin.readline().strip()
    db = MongoClient(Settings.from_env().mongo.uri)[DATABASE]
    series = db.backtest_series.find_one({"name": name})
    runs = series["run_ids"]
    at = {row["_id"]: row["evaluated_at"] for row in db.pipeline_runs.find({"_id": {"$in": runs}}, {"evaluated_at": 1})}
    topics = [{"id": row["_id"], **{key: row.get(key) for key in TOPIC_FIELDS}}
              for row in db.topics.find({"namespace": name}, dict.fromkeys(TOPIC_FIELDS, 1)).sort([("created_at", 1), ("_id", 1)])]
    clusters, centroids, identity = [], {}, None
    for number, run_id in enumerate(runs):
        for row in db.run_clusters.find({"run_id": run_id}).sort("label", 1):
            identity, decision = row["identity_key"], row["decision"]
            entry = {"run": number, "label": row["label"], "size": row["size"], "regrouped": bool(row.get("regrouped")), "decision": decision}
            if decision.get("topic_id"):
                entry["sample_document_ids"] = row["sample_document_ids"]
                entry["representative_document_ids"] = row["representative_document_ids"]
                centroids[f"{number}:{row['label']}"] = encoded(from_binary(bytes(row["centroid"])))
            clusters.append(entry)
    checks = [{**row, "run": runs.index(row["run_id"])} for row in db.topic_checks.find({"run_id": {"$in": runs}}, {"before": 0}).sort("order", 1)]

    index, content, windows, sizes, posts = {}, [], {}, [], {}
    for number, run_id in enumerate(runs):
        held, size = {}, 0
        for row in db.run_documents.find({"run_id": run_id, "excluded_reason": None}, {
                "_id": 0, "document_id": 1, "content_item_id": 1, "topic_id": 1, "assigned_by": 1, "cluster_label": 1, "regroup_label": 1,
                "moved_from": 1}, batch_size=BATCH):
            document, size = row["document_id"], size + 1
            windows[document] = windows.get(document, 0) | (1 << number)
            if not row.get("topic_id"):
                continue
            if document not in index:
                index[document] = len(content)
                content.append([document, row["content_item_id"]])
            label = row["regroup_label"] if row.get("regroup_label") is not None else row["cluster_label"]
            slot = str(label) if row["assigned_by"] == "CLUSTER" else "loose"
            # A merge moved posts after matching: keep both owners, the review of that run still saw the first one.
            owner = f"{row.get('moved_from') or row['topic_id']}>{row['topic_id']}"
            held.setdefault(owner, {}).setdefault(slot, []).append(index[document])
        sizes.append(size)
        posts[number] = held

    slot, sums, ids = vector_key(identity, series["parameters"].get("compose_recipe")), np.zeros((len(runs), 1024)), list(windows)
    for start in range(0, len(ids), BATCH):
        wanted = [f"{document}:{slot}" for document in ids[start:start + BATCH]]
        for row in db.document_embeddings.find({"_id": {"$in": wanted}}, {"vector": 1, "document_id": 1}):
            vector, mask = from_binary(bytes(row["vector"])), windows[row["document_id"]]
            for number in range(len(runs)):
                if mask >> number & 1:
                    sums[number] += vector
    json.dump({"series": name, "runs": [{"id": run_id, "at": at[run_id]} for run_id in runs], "topics": topics, "clusters": clusters,
               "checks": checks, "documents": content, "posts": posts, "centroids": centroids,
               "means": [encoded(total / max(size, 1)) for total, size in zip(sums, sizes)]}, sys.stdout, ensure_ascii=False, default=str)


main()
