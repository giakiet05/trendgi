"""Sweep the shared-post cut on kept clusters: python sweep_overlap.py (offline, uses results/ only).

Kept: one story >= 0.7 and advertising < 0.7. Shared share is measured on the 30 sampled posts.
"""
import json


def rows(path):
    """Read JSON lines keyed by id."""
    return {r["id"]: r for r in map(json.loads, open(path))}


judged, previous = rows("results/judge-ads-old58.jsonl"), rows("results/previous-topics.jsonl")
labels = {**json.load(open("labels.json")), **json.load(open("labels-holdout.json"))}
cases = {c["id"]: c for c in json.load(open("results/cases-old58.json"))}
pairs = {"kept": [], "all": []}
for key, case in cases.items():
    answers = judged[key]["answers"]
    keep = answers["kind"]["ONE_STORY"] >= 0.7 and answers["advertising"]["ADVERTISING"] < 0.7
    posts = previous[key]["posts"]
    for i, (topic, want) in enumerate(zip(case["candidates"], labels[key][1]), 1):
        if topic["name"] and want in "YN":
            share = sum(p["topic"] == topic["topic_id"].split(":")[0] for p in posts) / len(posts)
            row = (want, share, answers[f"same_{i}"]["SAME"], key, topic["name"][:45])
            pairs["all"].append(row)
            if keep:
                pairs["kept"].append(row)
for name, data in pairs.items():
    yes, no = [r for r in data if r[0] == "Y"], [r for r in data if r[0] == "N"]
    print(name, "same", len(yes), "different", len(no))
    for cut in (0.5, 0.6, 0.7, 0.8, 0.9):
        print(f"  cut {cut}: code {sum(r[1] >= cut for r in yes)}/{len(yes)} wrong {sum(r[1] >= cut for r in no)}"
              f" | code or LLM {sum(r[1] >= cut or r[2] >= 0.7 for r in yes)}/{len(yes)} wrong {sum(r[1] >= cut or r[2] >= 0.7 for r in no)}")
print("kept, same:", *sorted((round(r[1], 2), round(r[2], 2), r[4]) for r in pairs["kept"] if r[0] == "Y"), sep="\n  ")
print("different with share >= 0.3 (kept):", *sorted((round(r[1], 2), round(r[2], 2), r[3], r[4]) for r in pairs["kept"] if r[0] == "N" and r[1] >= .3), sep="\n  ")
print("different with share >= 0.5 (all):", *sorted((round(r[1], 2), round(r[2], 2), r[3], r[4]) for r in pairs["all"] if r[0] == "N" and r[1] >= .5), sep="\n  ")
