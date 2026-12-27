"""Read-only fetch of the holdout: clusters drawn at random from unseen runs, with 30 random posts each.

Usage: (echo "PAIRS = $(cat pairs.json)"; cat fetch_holdout.py) | ssh homeserver python3 - > holdout-raw.json
Output has the shape `build_cases.py` reads.
"""
import json
import random
import time
import urllib.parse
import urllib.request

BASE = "https://mongo-ui.giakiet.io.vn/db/trend_detection/expArr/"
PER_RUN, POSTS = 16, 30


def get(collection, query):
    """Return the documents of one collection query."""
    time.sleep(0.1)
    url = BASE + collection + "?" + urllib.parse.urlencode({"query": json.dumps(query)})
    return json.loads(urllib.request.urlopen(url, timeout=30).read())


out = []
for before, after in PAIRS:  # noqa: F821 - prepended by the caller
    old, new = get("run_clusters", {"run_id": before}), get("run_clusters", {"run_id": after})
    reps = {doc: c["label"] for c in old for doc in c["representative_document_ids"][:3]}
    votes = {}
    for row in get("topic_assignments", {"run_id": before, "document_id": {"$in": list(reps)}}):
        votes.setdefault(reps[row["document_id"]], []).append(row["topic_id"])
    owner = {label: max(set(ids), key=ids.count) for label, ids in votes.items()}
    analyses = [{k: a.get(k) for k in ("topic_id", "run_id", "name", "summary", "scope")}
                for a in get("topic_analyses", {"topic_id": {"$in": sorted(set(owner.values()))}}) if a["run_id"] <= before]
    chosen = random.Random(23).sample(sorted(new, key=lambda c: c["label"]), PER_RUN)
    docs = {}
    for c in chosen:
        top = min(256, max(1, round(256 * 50 / c["size"])))
        high = f"{after}:{top:02x}" if top < 256 else f"{after}:g"
        rows = get("run_documents", {"_id": {"$gte": after + ":0", "$lt": high}, "cluster_label": c["label"]})
        docs[c["label"]] = [r["document_id"] for r in random.Random(11).sample(rows, min(POSTS, len(rows)))]
    wanted, texts = [d for ids in docs.values() for d in ids], {}
    for start in range(0, len(wanted), 80):
        for row in get("item_documents", {"_id": {"$in": wanted[start:start + 80]}}):
            texts[row["_id"]] = (row.get("analysis_text") or "")[:400]
    out.append({"before": before, "after": after, "old": old, "new": new, "owner": owner, "analyses": analyses, "chosen": docs, "texts": texts})
print(json.dumps(out, ensure_ascii=False))
