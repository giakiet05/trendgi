"""Score the judge against the draft labels. Usage: python score.py cases.json judgements.jsonl labels.json"""
import json
import sys
from collections import defaultdict

cases = {c["id"]: c for c in json.load(open(sys.argv[1]))}
rows = [json.loads(line) for line in open(sys.argv[2])]
labels = json.load(open(sys.argv[3]))
KIND = {"ONE_STORY": "ONE", "ONE_FIELD": "FIELD", "MIXED": "MIXED"}
pairs, kinds, probs = [], [], defaultdict(list)
for row in rows:
    kind, same = labels[row["id"]]
    top = max(row["answers"]["kind"], key=row["answers"]["kind"].get)
    probs[row["id"], "kind"].append(row["answers"]["kind"]["ONE_STORY"])
    if row["repeat"] == 0:
        kinds.append((row["id"], kind, KIND[top], row["answers"]["kind"][top]))
    for i, want in enumerate(same, 1):
        answer = row["answers"].get(f"same_{i}")
        if answer:
            probs[row["id"], i].append(answer["SAME"])
            if row["repeat"] == 0:
                pairs.append((row["id"], i, want, answer["SAME"]))
known = [k for k in kinds if k[1] != "?"]
print("kind correct", sum(k[1] == k[2] for k in known), "/", len(known))
print("kind misses", [k for k in known if k[1] != k[2]])
print("kind unsure", [k for k in kinds if k[1] == "?"])
for cut in (0.5, 0.7, 0.9):
    yes, no = [p for p in pairs if p[2] == "Y"], [p for p in pairs if p[2] == "N"]
    print("cut", cut, "found same", sum(p[3] >= cut for p in yes), "/", len(yes), "false same", sum(p[3] >= cut for p in no), "/", len(no))
for p in pairs:
    name = cases[p[0]]["candidates"][p[1] - 1]["name"]
    if p[2] == "?" or (p[2] == "Y") != (p[3] >= 0.5) or 0.1 < p[3] < 0.9:
        print("  ", p, name, "| cluster:", ", ".join(cases[p[0]]["keywords"][:3]))
print("max change between repeats", max(max(v) - min(v) for v in probs.values()), "flips", sum((min(v) < .5) != (max(v) < .5) for v in probs.values()))
print("calls", len(rows), "input tokens", sum(r["input_tokens"] for r in rows), "per call", sum(r["input_tokens"] for r in rows) // len(rows), "output", sum(r["output_tokens"] for r in rows), "median s", sorted(r["seconds"] for r in rows)[len(rows) // 2])
