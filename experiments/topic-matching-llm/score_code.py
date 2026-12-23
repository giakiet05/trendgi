"""Score what code alone can answer: (1) is a cluster one story, (2) does it continue an earlier topic.

Usage: python score_code.py SIGNALS.jsonl[,...] dev_cases dev_labels dev_posts holdout_cases holdout_labels holdout_posts
The one-story threshold is chosen on one set and scored on the other, in both directions.
"""
import base64
import json
import math
import re
import sys
from collections import Counter

import numpy as np

files, sets = sys.argv[1].split(","), [sys.argv[2:5], sys.argv[5:8]]
signals = {r["id"]: r["posts"] for f in files for r in map(json.loads, open(f))}


def decode(value):
    """Decode a stored little-endian float32 vector."""
    raw = value["$binary"]
    return np.frombuffer(base64.b64decode(raw["base64"] if isinstance(raw, dict) else raw), dtype="<f4").astype(float)


def unit(m):
    """Normalise rows."""
    return m / np.maximum(np.linalg.norm(m, axis=1, keepdims=True), 1e-9)


def words(text):
    """Return lower-case words plus adjacent word pairs."""
    w = re.findall(r"\w+", text.lower())
    return w + [f"{a} {b}" for a, b in zip(w, w[1:])]


mean = np.mean([decode(p["vector"]) for v in signals.values() for p in v if p["vector"]], axis=0)
data = []
for cases, labels, posts in sets:
    L, J, rows = json.load(open(labels)), {r["id"]: r for r in map(json.loads, open(posts))}, []
    for c in json.load(open(cases)):
        if c["id"] in signals:
            rows.append((c, L[c["id"]], J[c["id"]], signals[c["id"]]))
    data.append(rows)
texts = [set(words(t)) for rows in data for c, *_ in rows for t in c["posts"]]
df = Counter(w for t in texts for w in t)


def tfidf(text):
    """Return a unit TF-IDF dictionary."""
    v = {w: (1 + math.log(n)) * math.log(len(texts) / df[w]) for w, n in Counter(words(text)).items()}
    size = math.sqrt(sum(x * x for x in v.values())) or 1
    return {w: x / size for w, x in v.items()}


def auc(pos, neg):
    """Return the chance that a positive scores above a negative."""
    return sum((p > n) + 0.5 * (p == n) for p in pos for n in neg) / (len(pos) * len(neg)) if pos and neg else float("nan")


feats, pairs = [], {"embedding": ([], []), "words": ([], [])}
for rows in data:
    out = []
    for c, (kind, _), judged, sig in rows:
        by_text = {" ".join(p["text"].split()): p for p in sig if p["text"]}
        order = [by_text.get(" ".join(t.split())) for t in c["posts"]]
        E = unit(np.array([decode(p["vector"]) - mean if p and p["vector"] else np.zeros(1024) for p in order]))
        W = [tfidf(t) for t in c["posts"]]
        n = len(W)
        cos = E @ E.T
        lex = np.array([[sum(x * b.get(w, 0) for w, x in a.items()) for b in W] for a in W])
        off = ~np.eye(n, dtype=bool)
        for i in range(n):
            j = (i + 1) % n
            same = (judged["pair"].get(f"p{i + 1}_p{j + 1}") or 0) >= 0.5
            if order[i] and order[j]:
                pairs["embedding"][not same].append(cos[i, j])
            pairs["words"][not same].append(lex[i, j])
        out.append({"id": c["id"], "kind": kind, "embedding": float(cos[off].mean()), "words": float(lex[off].mean()), "matched": sum(o is not None for o in order)})
    feats.append(out)
print("clusters", [len(f) for f in feats], "posts matched", sum(r["matched"] for f in feats for r in f))
print("\n(1) one story or not, against labels")
for name in ("embedding", "words"):
    known = [[(r[name], r["kind"] == "ONE", r["id"]) for r in f if r["kind"] != "?"] for f in feats]
    allk = known[0] + known[1]
    line = [f"AUC {auc([v for v, y, _ in allk if y], [v for v, y, _ in allk if not y]):.2f}"]
    for a, b, tag in ((0, 1, "dev->holdout"), (1, 0, "holdout->dev")):
        cuts = sorted(v for v, *_ in known[a])
        cut = max(cuts, key=lambda t: (sum((v >= t) == y for v, y, _ in known[a]), t))
        line.append(f"{tag} cut {cut:.3f}: right {sum((v >= cut) == y for v, y, _ in known[b])}/{len(known[b])}, one-story found {sum(v >= cut and y for v, y, _ in known[b])}/{sum(y for _, y, _ in known[b])}, wrongly one-story {sum(v >= cut and not y for v, y, _ in known[b])}")
    print(name, "|", " | ".join(line))
    print("   one-story:", sorted(round(v, 3) for v, y, _ in allk if y), "\n   others top:", sorted((round(v, 3) for v, y, _ in allk if not y), reverse=True)[:12])
for name, (same, diff) in pairs.items():
    print(f"post pairs, against LLM answers: {name} AUC {auc(same, diff):.2f} (same {len(same)}, different {len(diff)})")
print("\n(2) share of sampled posts already in the candidate topic in the previous run")
rowsY, rowsN, new = [], [], []
for rows in data:
    for c, (kind, same), judged, sig in rows:
        prev = [p["topic"] for p in sig]
        new.append(sum(p["old_label"] is None for p in sig) / len(sig))
        for t, want in zip(c["candidates"], same):
            if t["name"] and want in "YN":
                tid = t["topic_id"].split(":")[0]
                share = sum(p == tid for p in prev) / len(prev)
                (rowsY if want == "Y" else rowsN).append((round(share, 2), kind, c["id"], t["name"][:40], t["scope"]))
print("posts new since previous run, mean", round(float(np.mean(new)), 3))
for cut in (0.3, 0.5, 0.7):
    print(f"cut {cut}: found one-story {sum(r[0] >= cut for r in rowsY if r[1] == 'ONE')}/{sum(r[1] == 'ONE' for r in rowsY)}, general {sum(r[0] >= cut for r in rowsY if r[1] != 'ONE')}/{sum(r[1] != 'ONE' for r in rowsY)}, false {sum(r[0] >= cut for r in rowsN)}/{len(rowsN)}")
print("missed Y:", [r for r in rowsY if r[0] < 0.5])
print("false N:", [r for r in rowsN if r[0] >= 0.3])
print("\n(1)+(2) shared posts decide, LLM pair answers only gate the cluster kind")
for cut in (0.5, 0.7):
    got, bad = Counter(), []
    for rows in data:
        for c, (kind, same), judged, sig in rows:
            one = sum((v or 0) >= 0.5 for v in judged["pair"].values()) / judged["posts"] >= 0.25
            for t, want in zip(c["candidates"], same):
                if t["name"] and want in "YN":
                    share = sum(p["topic"] == t["topic_id"].split(":")[0] for p in sig) / len(sig)
                    ok = share >= cut and one == (t["scope"] == "EVENT")
                    got[(want, kind == "ONE", ok)] += 1
                    if ok and want == "N":
                        bad.append((c["id"], t["name"][:40], t["scope"], round(share, 2)))
    print(f"cut {cut}: one-story {got['Y', True, True]}/{got['Y', True, True] + got['Y', True, False]}, general {got['Y', False, True]}/{got['Y', False, True] + got['Y', False, False]}, false {len(bad)}", bad)
