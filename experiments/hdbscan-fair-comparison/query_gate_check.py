"""Count labelled event posts and noise posts that FILTER_OFF_QUERY drops, from an exported table (host, stdlib only).

Usage: python3 query_gate_check.py gate.tsv  (columns: evaluated_at, content_item_id, source, query_relevance, excluded_reason)
"""

import json
import random
import sys
from collections import Counter, defaultdict
from pathlib import Path

SET = Path(__file__).resolve().parents[1] / "ground-truth/sets/trend-labels-20261127"
labels = {r["content_item_id"]: r for r in map(json.loads, (SET / "labels.jsonl").open())}
rows = [line.rstrip("\n").split("\t") for line in open(sys.argv[1]) if not line.startswith("RUNS")]
per_run, dropped = defaultdict(Counter), {}
gated, events = {}, defaultdict(set)
for at, item, source, score, reason in rows:
    label = labels.get(item)
    kind = "unlabelled" if not label else "unsure" if label["unsure"] else "noise" if label["label"] == "noise" else "event"
    per_run[at][kind] += 1
    per_run[at]["scored"] += score != ""
    if kind == "event":
        events[label["label"]].add(item)
    if score:
        gated[item] = (kind, source)
    if reason == "off_query":
        per_run[at]["dropped"] += 1
        per_run[at]["dropped_" + kind] += 1
        dropped[item] = (kind, source, label["label"] if label else None)
for at, c in sorted(per_run.items()):
    print(at[:13], dict(c))
summary = {"runs": len(per_run), "gated_items": len(gated), "gated_kinds": Counter(k for k, _ in gated.values()),
           "dropped_items": len(dropped), "dropped_kinds": Counter(k for k, *_ in dropped.values()),
           "dropped_sources": Counter(s for _, s, _ in dropped.values()),
           "events": {n: [sum(1 for v in dropped.values() if v[0] == "event" and v[2] == n), len(ids)] for n, ids in sorted(events.items())}}
print(json.dumps(summary, ensure_ascii=False, indent=1))
Path(__file__).with_name("results").joinpath("query-gate.json").write_text(json.dumps(summary, ensure_ascii=False, indent=1))
texts = {r["content_item_id"]: r for r in map(json.loads, (SET / "texts.jsonl").open())}
random.seed(1)
for kind in ("event", "noise"):
    pool = sorted(i for i, v in dropped.items() if v[0] == kind)
    for item in random.sample(pool, min(9, len(pool))):
        r = texts.get(item, {})
        print(kind, dropped[item][1:], "|", str(r.get("text") or r).replace("\n", " ")[:170])
