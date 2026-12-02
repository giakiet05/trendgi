"""Read-only: ECCO posts per run of lab experiments, at cluster level (run_documents) and topic level."""
import json, sys, collections, os
from pymongo import MongoClient
ecco = {json.loads(l)["content_item_id"] for l in open("/gt/sets/trend-labels-20261127/labels.jsonl") if '"label": "ecco"' in l}
db = MongoClient(os.environ["LAB_MONGODB_URI"])["lab"]
for path in sys.argv[1:]:
    for line in open(path):
        run = json.loads(line); rid = run["run_id"]
        docs = list(db.run_documents.find({"run_id": rid}, {"content_item_id": 1, "cluster_label": 1, "excluded_reason": 1}))
        kept = [d for d in docs if not d.get("excluded_reason")]
        sizes = collections.Counter(d.get("cluster_label") for d in kept)
        lab = collections.Counter(d.get("cluster_label") for d in kept if d["content_item_id"] in ecco)
        cl = ", ".join(f"c{k}:{v}/{sizes[k]}" if k != -1 else f"out:{v}" for k, v in lab.most_common(3))
        tas = collections.Counter(r["topic_id"] for r in db.topic_assignments.find({"run_id": rid, "content_item_id": {"$in": list(ecco)}}, {"topic_id": 1}))
        tp = "; ".join(f"{v}/{db.topic_assignments.count_documents({'run_id': rid, 'topic_id': t})}" for t, v in tas.most_common(2))
        print(f"{run['name']:<16} seed={run['seed']} T={run['evaluated_at'][:16]} clusters={len(sizes)-1} ecco={sum(lab.values())} cluster[{cl}] topic[{tp}]")
