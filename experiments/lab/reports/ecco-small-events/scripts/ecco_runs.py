"""Read-only: where ECCO posts land (HDBSCAN cluster, then topic) in each backtest run around 02-05/11."""
import json, sys, collections
from datetime import datetime, timezone
from trend_processor.config import Settings
from trend_processor.storage.mongo import connect
ecco = {json.loads(l)["content_item_id"] for l in open("/tmp/judge/labels.jsonl") if '"label": "ecco"' in l}
s = Settings.from_env()
lo, hi = datetime(2026, 11, 2, 6, tzinfo=timezone.utc), datetime(2026, 11, 5, 6, tzinfo=timezone.utc)
with connect(s.mongo) as c:
    db = c[s.mongo.database]
    for ns in sys.argv[1:]:
        print("=====", ns)
        for run in db.pipeline_runs.find({"parameters.topic_namespace": ns, "evaluated_at": {"$gte": lo, "$lte": hi}}).sort("evaluated_at", 1):
            p = run["parameters"]; rid = run["_id"]
            docs = list(db.run_documents.find({"run_id": rid}, {"content_item_id": 1, "cluster_label": 1, "excluded_reason": 1}))
            kept = [d for d in docs if not d.get("excluded_reason")]
            sizes = collections.Counter(d.get("cluster_label") for d in kept)
            ec = [d for d in kept if d["content_item_id"] in ecco]
            lab = collections.Counter(d.get("cluster_label") for d in ec)
            cl = ", ".join(f"c{k}:{v}/{sizes[k]}" if k != -1 else f"outlier:{v}" for k, v in lab.most_common(3))
            tas = collections.Counter(r["topic_id"] for r in db.topic_assignments.find({"run_id": rid, "content_item_id": {"$in": list(ecco)}}, {"topic_id": 1}))
            tp = []
            for tid, v in tas.most_common(2):
                size = db.topic_assignments.count_documents({"run_id": rid, "topic_id": tid})
                name = ((db.topics.find_one({"_id": tid}, {"name": 1, "analysis.name": 1}) or {}).get("analysis") or {}).get("name")
                tp.append(f"{v}/{size} '{(name or '')[:45]}'")
            vn = run["evaluated_at"].replace(tzinfo=timezone.utc).astimezone().strftime("%d/%m %H:%M")
            print(f"T={run['evaluated_at']:%d/%m %H:%M}Z docs={len(kept)} mcs={p.get('min_cluster_size')} burst={p.get('burst_mode')} ecco={len(ec)} clusters[{cl}] topics[{'; '.join(tp)}]")
