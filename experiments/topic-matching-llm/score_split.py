"""Compare one call against two calls on the same cases: python score_split.py (offline, uses results/ only)."""
import json


def rows(path):
    """Read JSON lines keyed by id."""
    return {r["id"]: r for r in map(json.loads, open(path))}


def keep(answers):
    """Return whether the cluster stays: one story and not advertising."""
    return answers["kind"]["ONE_STORY"] >= 0.7 and answers["advertising"]["ADVERTISING"] < 0.7


labels = {**json.load(open("labels.json")), **json.load(open("labels-holdout.json"))}
cases = {c["id"]: c for c in json.load(open("results/cases-old58.json"))}
one, two = rows("results/judge-ads-old58.jsonl"), rows("results/judge-split-old58.jsonl")
for name, judged in (("one call", one), ("two calls", two)):
    kind = [(labels[k][0] == "ONE", judged[k]["answers"]["kind"]["ONE_STORY"] >= 0.7) for k in cases if labels[k][0] != "?"]
    pairs = [(want, judged[k]["answers"][f"same_{i}"]["SAME"] >= 0.7, keep(judged[k]["answers"]), labels[k][0]) for k, c in cases.items()
             for i, (t, want) in enumerate(zip(c["candidates"], labels[k][1]), 1) if t["name"] and want in "YN"]
    print(name, "| kind", sum(a == b for a, b in kind), "/", len(kind), "| kept", sum(keep(judged[k]["answers"]) for k in cases),
          "| kept pairs same", sum(p[1] for p in pairs if p[0] == "Y" and p[2]), "/", sum(p[0] == "Y" and p[2] for p in pairs),
          "wrong", sum(p[1] for p in pairs if p[0] == "N" and p[2]), "/", sum(p[0] == "N" and p[2] for p in pairs),
          "| all pairs same", sum(p[1] for p in pairs if p[0] == "Y"), "wrong", sum(p[1] for p in pairs if p[0] == "N"),
          "| tokens", sum(r["input_tokens"] for r in judged.values()))
for label, a, b in (("old58", one, two), ("ads", rows("results/judge-ads.jsonl"), rows("results/judge-split-ads.jsonl"))):
    print(label, "keep/drop flips:", [(k, a[k]["answers"]["kind"]["ONE_STORY"], b[k]["answers"]["kind"]["ONE_STORY"], a[k]["answers"]["advertising"]["ADVERTISING"],
          b[k]["answers"]["advertising"]["ADVERTISING"]) for k in a if keep(a[k]["answers"]) != keep(b[k]["answers"])])
    deltas = [(abs(a[k]["answers"][q]["SAME"] - b[k]["answers"][q]["SAME"]), k, q, a[k]["answers"][q]["SAME"], b[k]["answers"][q]["SAME"])
              for k in a for q in a[k]["answers"] if q.startswith("same")]
    print("  same flips:", [d[1:] for d in deltas if (d[3] >= .7) != (d[4] >= .7)], "of", len(deltas), "max change", max((d[0] for d in deltas), default=None))
    print("  kind max change", max(abs(a[k]["answers"]["kind"]["ONE_STORY"] - b[k]["answers"]["kind"]["ONE_STORY"]) for k in a))
    print("  tokens", sum(r["input_tokens"] for r in a.values()), sum(r["input_tokens"] for r in b.values()))
for k in ("01a29051:50", "01a29051:6", "01a27692:2", "01a29d31:24", "01a27692:54", "01a27692:37"):
    print(k, cases[k]["size"], "one story", one[k]["answers"]["kind"], "keep", keep(one[k]["answers"]), "->", two[k]["answers"]["kind"]["ONE_STORY"], cases[k]["keywords"][:6])
