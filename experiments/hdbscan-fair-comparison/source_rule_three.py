"""Measure "at least 3 platforms, each with k posts" for k = 1, 2, 3 on the hot groups of `source_rule.py`."""

import json
from collections import defaultdict
from pathlib import Path

from common import corpus_of, load_labels
from source_rule import hot

path = Path("results/source-rule.json")
clusters = json.loads(path.read_text())["clusters"]
corpus, (labels, _) = corpus_of("full"), load_labels()
events = defaultdict(list)
for d in corpus.docs:
    row = labels.get(d.content_item_id)
    if row and not row.unsure and row.label != "noise":
        events[row.label].append(d)
heat = {n: [(r.index, c) for r in corpus.runs if (c := hot(docs, r.evaluated_at))] for n, docs in events.items()}
heat = {n: h for n, h in heat.items() if h}
out = {}
for k in (1, 2, 3):
    ok = lambda c, k=k: sum(v >= k for v in c.values()) >= 3
    late = {n: next((i for i, c in h if ok(c)), None) for n, h in heat.items()}
    late = {n: None if v is None else v - heat[n][0][0] for n, v in late.items()}
    blocked = [c for c in clusters if not ok(c["counts"])]
    out[k] = {"clusters_open": len(clusters) - len(blocked), "events_on_time": sum(v == 0 for v in late.values()),
              "delay_runs": {n: v for n, v in late.items() if v != 0},
              "blocked_mostly_news": sum(c["counts"].get("news", 0) > sum(c["counts"].values()) / 2 for c in blocked)}
    print(k, out[k])
    if k == 2:
        for c in blocked: print("   ", c["run"], c["counts"], c["titles"][0][:70])
Path("results/source-rule-three.json").write_text(json.dumps({"clusters": len(clusters), "events": len(heat), "rules": out}, indent=1))
