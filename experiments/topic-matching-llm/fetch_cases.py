"""Read-only fetch of two run transitions: clusters, the topics known before each run, and sample posts.

Runs on the homeserver (`ssh homeserver python3 - < fetch_cases.py > raw.json`). Queries are small and sequential.
"""
import json
import random
import time
import urllib.parse
import urllib.request

BASE = "https://mongo-ui.giakiet.io.vn/db/trend_detection/expArr/"
PAIRS = [("01a26342-2ee9-7a13-b89f-75bbfe07615f", "01a2648b-c636-7383-9dec-0e320058a41e"),
         ("01a28f08-2daa-7576-9d00-56d9b8728141", "01a29051-c4b1-7411-8e36-47a11f8c07a3")]
# Clusters that must be in the test: known hard cases. The rest are drawn at random.
MUST = ("u17", "italy", "hlv", "bóng đá", "man utd", "hậu hoàng", "hoàng", "jacky liang", "đầu bếp")
PER_RUN, POSTS = 13, 18


def get(collection, query):
    """Return the documents of one collection query."""
    time.sleep(0.3)
    url = BASE + collection + "?" + urllib.parse.urlencode({"query": json.dumps(query)})
    return json.loads(urllib.request.urlopen(url, timeout=30).read())


out = []
for before, after in PAIRS:
    old, new = get("run_clusters", {"run_id": before}), get("run_clusters", {"run_id": after})
    reps = {doc: c["label"] for c in old for doc in c["representative_document_ids"][:3]}
    votes = {}
    for row in get("topic_assignments", {"run_id": before, "document_id": {"$in": list(reps)}}):
        votes.setdefault(reps[row["document_id"]], []).append(row["topic_id"])
    owner = {label: max(set(ids), key=ids.count) for label, ids in votes.items()}
    analyses = [{k: a.get(k) for k in ("topic_id", "run_id", "name", "summary", "scope")}
                for a in get("topic_analyses", {"topic_id": {"$in": sorted(set(owner.values()))}}) if a["run_id"] <= before]
    must = [c for c in new if any(k["term"] in MUST for k in c["keywords"][:3])][:7]
    rest = sorted((c for c in new if c not in must), key=lambda c: c["label"])
    chosen = must + random.Random(7).sample(rest, PER_RUN - len(must))
    docs = {c["label"]: (c["representative_document_ids"][:6] + [d for d in c["sample_document_ids"]
                         if d not in c["representative_document_ids"][:6]])[:POSTS] for c in chosen}
    texts = {}
    wanted = [d for ids in docs.values() for d in ids]
    for start in range(0, len(wanted), 80):
        for row in get("item_documents", {"_id": {"$in": wanted[start:start + 80]}}):
            texts[row["_id"]] = (row.get("analysis_text") or "")[:400]
    out.append({"before": before, "after": after, "old": old, "new": new, "owner": owner, "analyses": analyses,
                "chosen": docs, "texts": texts})
print(json.dumps(out, ensure_ascii=False))
