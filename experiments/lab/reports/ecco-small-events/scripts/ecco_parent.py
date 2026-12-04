"""Read-only: share of the ECCO parent cluster published inside the burst window (48h before T)."""
import json, sys, collections, os
from datetime import datetime, timedelta, timezone
from pymongo import MongoClient
ecco = {json.loads(l)["content_item_id"] for l in open("/gt/sets/trend-labels-20261127/labels.jsonl") if '"label": "ecco"' in l}
db = MongoClient(os.environ["LAB_MONGODB_URI"])["lab"]
for path in sys.argv[1:]:
    for line in open(path):
        run = json.loads(line); rid = run["run_id"]
        T = datetime.fromisoformat(run["evaluated_at"])
        docs = list(db.run_documents.find({"run_id": rid, "excluded_reason": None}, {"content_item_id": 1, "cluster_label": 1, "published_at": 1}))
        lab = collections.Counter(d["cluster_label"] for d in docs if d["content_item_id"] in ecco)
        parent = lab.most_common(1)[0][0]
        members = [d for d in docs if d["cluster_label"] == parent]
        recent = lambda d, h: d["published_at"].replace(tzinfo=timezone.utc) >= T - timedelta(hours=h)
        window = sum(recent(d, 48) for d in docs)
        print(f"{run['name']:<16} seed={run['seed']} parent={len(members)} recent48={sum(recent(d,48) for d in members)/len(members):.2f} recent24={sum(recent(d,24) for d in members)/len(members):.2f} docs48h={window} burst_size={min(40,max(15,round(0.01*window)))}")
