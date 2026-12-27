"""Read-only fetch of uniformly random posts per tested cluster, plus the analysis production stored for it.

Usage: (echo "WANT = $(cat want.json)"; cat fetch_random.py) | ssh homeserver python3 - > random.json
Record IDs end in a hashed content ID, so an ID-prefix range is a random sample of the cluster.
"""
import json
import random
import time
import urllib.parse
import urllib.request

BASE = "https://mongo-ui.giakiet.io.vn/db/trend_detection/expArr/"
POSTS = 30


def get(collection, query):
    """Return the documents of one collection query."""
    time.sleep(0.15)
    url = BASE + collection + "?" + urllib.parse.urlencode({"query": json.dumps(query)})
    return json.loads(urllib.request.urlopen(url, timeout=30).read())


out = {}
for run, label, size in WANT:  # noqa: F821 - prepended by the caller
    top = min(256, max(1, round(256 * 60 / size)))
    high = f"{run}:{top:02x}" if top < 256 else f"{run}:g"
    rows = get("run_documents", {"_id": {"$gte": run + ":0", "$lt": high}, "cluster_label": label})
    picked = random.Random(11).sample(rows, min(POSTS, len(rows)))
    items = {r["_id"]: (r.get("analysis_text") or "")[:400] for r in get("item_documents", {"_id": {"$in": [r["document_id"] for r in picked]}})}
    owners = get("topic_assignments", {"run_id": run, "document_id": {"$in": [r["document_id"] for r in picked]}})
    ids = [o["topic_id"] for o in owners]
    topic = max(set(ids), key=ids.count) if ids else None
    analysis = get("topic_analyses", {"topic_id": topic}) if topic else []
    out[f"{run[:8]}:{label}"] = {"pool": len(rows), "posts": list(items.values()), "topic": topic, "topic_share": ids.count(topic) / len(ids) if ids else None,
                                 "analyses": [{k: a.get(k) for k in ("run_id", "reason", "member_count", "name", "scope", "scope_probabilities", "coherence", "coherence_probabilities")} for a in analysis]}
print(json.dumps(out, ensure_ascii=False))
