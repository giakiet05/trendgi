"""Score the advertising question: python score_ads.py (reads labels-ads.json, labels*.json and results/)."""
import json

labels = json.load(open("labels-ads.json"))
cases = {c["id"]: c for c in json.load(open("results/cases-ads.json"))}
rows = [json.loads(line) for line in open("results/judge-ads.jsonl")]
old = [json.loads(line) for line in open("results/judge-ads-old58.jsonl")]
print("label p(ad) p(one) prod-scope name")
for r in sorted(rows, key=lambda r: (labels[r["id"]], r["id"])):
    s, a = cases[r["id"]]["source"], r["answers"]
    print(f'{labels[r["id"]]:4} {a["advertising"]["ADVERTISING"]:.2f} {a["kind"]["ONE_STORY"]:.2f} {s["scope"]:8} {s["namespace"] or "prod":14} {r["id"]} {s["name"]}')
for label in ("AD", "NOT"):
    mine = [r for r in rows if labels[r["id"]] == label]
    hit = [r for r in mine if (r["answers"]["advertising"]["ADVERTISING"] >= 0.5) == (label == "AD")]
    print(label, f"{len(hit)}/{len(mine)} correct at 0.5")
kinds = {**json.load(open("labels.json")), **json.load(open("labels-holdout.json"))}
print("old clusters judged:", len(old), "flagged as advertising:")
for r in old:
    a = r["answers"]
    if a["advertising"]["ADVERTISING"] >= 0.3 or (kinds.get(r["id"]) or kinds.get(r["id"][:8] + ":" + r["id"].split(":")[1]) or "?")[0] == "ONE":
        k = kinds.get(r["id"]) or kinds.get(r["id"][:8] + ":" + r["id"].split(":")[1])
        print(r["id"], k, f'ad={a["advertising"]["ADVERTISING"]:.2f} one={a["kind"]["ONE_STORY"]:.2f}')
print("input tokens", sum(r["input_tokens"] for r in rows + old))
