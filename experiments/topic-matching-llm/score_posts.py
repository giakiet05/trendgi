"""Count per-post answers into shares and score them. Usage: python score_posts.py cases.json posts.jsonl labels.json

Thresholds were fixed before the first full run: topic share >= 0.5, same-story pair rate >= 0.25.
"""
import json
import sys

cases = {c["id"]: c for c in json.load(open(sys.argv[1]))}
rows = {r["id"]: r for r in map(json.loads, open(sys.argv[2]))}
labels = json.load(open(sys.argv[3]))
SHARE, PAIR = 0.5, 0.25
kinds, found, false, misses, detail = [], [0, 0], [0, 0], [], []
gated_found, gated_false = 0, 0
for cid, case in cases.items():
    row, (kind, same) = rows[cid], labels[cid]
    n = row["posts"]
    pair = sum((v or 0) >= 0.5 for v in row["pair"].values()) / n
    one = pair >= PAIR
    kinds.append((cid, kind, round(pair, 2), one))
    for t, want in enumerate(same, 1):
        topic = case["candidates"][t - 1] if t <= len(case["candidates"]) else None
        if not topic or not topic["name"]:
            continue
        share = sum((row["member"].get(f"p{i}_t{t}") or 0) >= 0.5 for i in range(1, n + 1)) / n
        join = share >= SHARE
        gated = join and one == (topic["scope"] == "EVENT")
        if want == "Y":
            found[1] += 1; found[0] += join; gated_found += gated
        elif want == "N":
            false[1] += 1; false[0] += join; gated_false += gated
        if (want == "Y") != join or 0.3 <= share <= 0.7 or want == "?":
            detail.append((cid, topic["name"][:45], topic["scope"], want, "share", round(share, 2), "pair", round(pair, 2)))
known = [k for k in kinds if k[1] != "?"]
print("one story vs not:", sum((k[1] == "ONE") == k[3] for k in known), "/", len(known), "| wrong:", [k for k in known if (k[1] == "ONE") != k[3]])
print("ONE pair rates", sorted(k[2] for k in known if k[1] == "ONE"), "| others", sorted(k[2] for k in known if k[1] != "ONE")[-8:], "| unsure", [k[::2] for k in kinds if k[1] == "?"])
print("share rule: found", *found, "false", *false, "| with kind gate: found", gated_found, "false", gated_false)
for d in detail:
    print("  ", d)
print("tokens", sum(sum(r["tokens"]) for r in rows.values()), "per cluster", sum(sum(r["tokens"]) for r in rows.values()) // len(rows))
