"""Read-only: topic IDs that hold ECCO and its parent across runs, stored vs one-to-one replay (seed 42)."""
import json, os, sys
from collections import Counter
sys.path.insert(0, "/gt")
from pymongo import MongoClient
from trend_processor.rematch import load_clusters
from trend_processor.sticky import GuardSetting, guarded_replay, stored_rows
db = MongoClient(os.environ["LAB_MONGODB_URI"])["lab"]
ecco = {json.loads(l)["content_item_id"] for l in open("/gt/sets/trend-labels-20261127/labels.jsonl") if '"label": "ecco"' in l}
run_ids = [json.loads(l)["run_id"] for l in open("/output/flat-mcs50-s42/runs.jsonl")]
runs = load_clusters(db, run_ids)
for name, rows_by_run in (("stored", stored_rows(db, run_ids)), ("one-to-one", guarded_replay(runs, GuardSetting(0.2, None, None, 30, 0.3)).rows)):
    print("==", name)
    parent_items = None
    for run in runs:
        stamp = run.evaluated_at.strftime("%m-%d %H:%M")
        if stamp < "11-03 05:00":
            continue
        rows = rows_by_run[run.run_id]
        topic_of = {r["content_item_id"]: r["topic_id"] for r in rows}
        size = Counter(topic_of.values())
        top = Counter(topic_of[i] for i in ecco if i in topic_of).most_common(1)[0][0]
        members = {i for i, t in topic_of.items() if t == top}
        if parent_items is None:
            parent_items = members - ecco
        where = Counter(topic_of.get(i, "outlier") for i in parent_items).most_common(2)
        print(stamp, "ecco topic", top[:8], f"{len(members & ecco)}/{size[top]}", "| earlier labor members now in:", [(t[:8], n) for t, n in where])
