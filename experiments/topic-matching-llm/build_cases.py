"""Build matching cases: each cluster with its three nearest earlier topics (run-centred centroid cosine).

Usage: python build_cases.py raw.json cases.json. An identity is the topic's latest name and summary from an
analysis at or before the previous run, so it cannot contain the answer.
"""
import base64
import json
import sys

import numpy as np

T1 = "ecb08eff"  # Hau Hoang topic whose members were overwritten by the chef story in the previous run.


def vector(cluster):
    """Decode a stored centroid into a unit vector."""
    value = cluster["centroid"]["$binary"]
    raw = base64.b64decode(value["base64"] if isinstance(value, dict) else value)
    vec = np.frombuffer(raw, dtype="<f4").astype(float)
    return vec / np.linalg.norm(vec)


cases = []
for pair in json.load(open(sys.argv[1])):
    old, new = pair["old"], {c["label"]: c for c in pair["new"]}
    mean = np.mean([vector(c) for c in old], axis=0)
    centred = lambda c: (vector(c) - mean) / np.linalg.norm(vector(c) - mean)
    history = {}
    for a in sorted(pair["analyses"], key=lambda a: a["run_id"]):
        history.setdefault(a["topic_id"], []).append(a)
    for label, docs in pair["chosen"].items():
        cluster, seen = new[int(label)], []
        for c in sorted(old, key=lambda c: -float(centred(c) @ centred(cluster))):
            topic = pair["owner"].get(str(c["label"]))
            if topic in history and topic not in [s["topic_id"] for s in seen]:
                a = history[topic][-1]
                seen.append({"topic_id": topic, "cos": round(float(centred(c) @ centred(cluster)), 2), "name": a["name"],
                             "summary": (a["summary"] or "")[:350], "scope": a["scope"]})
            if len(seen) == 3:
                break
        if any(k["term"] == "hậu hoàng qua đời" for k in cluster["keywords"]):
            first = [v[0] for t, v in history.items() if t.startswith(T1)]
            seen = [{"topic_id": f["topic_id"] + ":first", "cos": None, "name": f["name"], "summary": f["summary"][:350],
                     "scope": f["scope"]} for f in first] + seen[:2]
        cases.append({"id": f"{pair['after'][:8]}:{label}", "size": cluster["size"], "keywords": [k["term"] for k in cluster["keywords"][:10]],
                      "posts": [pair["texts"][d] for d in docs if d in pair["texts"]], "candidates": seen})
json.dump(cases, open(sys.argv[2], "w"), ensure_ascii=False, indent=1)
