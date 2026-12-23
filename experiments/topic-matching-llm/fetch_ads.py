"""Read-only fetch of advertising-like clusters and brand clusters that are not advertising, 30 random posts each.

Usage: (echo 'WANT = [["topic prefix", "run prefix"], ...]'; cat fetch_ads.py) | ssh homeserver python3 - > part.jsonl
Prints one judge.py case per line. Backtest runs keep no clusters, so their case samples the whole topic instead
(id ends in :topic). In production runs a cluster belongs to a topic when most of its first three representatives do.
"""
import json
import random
import time
import urllib.parse
import urllib.request

BASE = "https://mongo-ui.giakiet.io.vn/db/trend_detection/expArr/"
POSTS = 30


def get(collection, query):
    """Return the documents of one collection query, retrying empty bodies."""
    url = BASE + collection + "?" + urllib.parse.urlencode({"query": json.dumps(query)})
    for _ in range(3):
        time.sleep(0.1)
        body = urllib.request.urlopen(url, timeout=30).read()
        if body:
            return json.loads(body)
    raise RuntimeError(f"empty response from {collection}")


clusters_of = {}
for topic_prefix, run_prefix in WANT:  # noqa: F821 - prepended by the caller
    rows = [a for a in get("topic_analyses", {"topic_id": {"$regex": "^" + topic_prefix}}) if a["run_id"].startswith(run_prefix)]
    analysis = rows[0]
    run = analysis["run_id"]
    if run not in clusters_of:
        clusters = get("run_clusters", {"run_id": run})
        reps = {d: c["label"] for c in clusters for d in c["representative_document_ids"][:3]}
        votes = {}
        for row in get("topic_assignments", {"run_id": run, "document_id": {"$in": list(reps)}}):
            votes.setdefault(reps[row["document_id"]], []).append(row["topic_id"])
        clusters_of[run] = clusters, {label: max(set(ids), key=ids.count) for label, ids in votes.items()}
    clusters, owner = clusters_of[run]
    mine = [c for c in clusters if owner.get(c["label"]) == analysis["topic_id"]]
    if mine:
        c = max(mine, key=lambda c: c["size"])
        top = min(256, max(1, round(256 * 50 / c["size"])))
        high = f"{run}:{top:02x}" if top < 256 else f"{run}:g"
        rows = get("run_documents", {"_id": {"$gte": run + ":0", "$lt": high}, "cluster_label": c["label"]})
    else:
        rows = get("topic_assignments", {"run_id": run, "topic_id": analysis["topic_id"]})
        c = {"label": "topic", "size": len(rows), "keywords": []}
    ids = [r["document_id"] for r in rows]
    ids = random.Random(11).sample(ids, min(POSTS, len(ids)))
    texts = {r["_id"]: (r.get("analysis_text") or "")[:400] for r in get("item_documents", {"_id": {"$in": ids}})}
    print(json.dumps({"id": f"{run[:13]}:{c['label']}" if mine else f"{run[:13]}:{topic_prefix}:topic", "size": c["size"], "keywords": [k["term"] for k in c["keywords"][:15]],
                      "posts": [texts[d] for d in ids if d in texts], "candidates": [],
                      "source": {"topic": topic_prefix, "namespace": analysis.get("namespace"), "name": analysis["name"], "scope": analysis["scope"],
                               "probabilities": analysis.get("scope_probabilities")}}, ensure_ascii=False), flush=True)
