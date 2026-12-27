"""Count posts and channels in the last 24 hours of every HDBSCAN (centered, mcs 100) cluster of the 66k replay.

No topic matching, no LLM filter: general clusters are included. Run: dk.sh heat24.py full
"""

from __future__ import annotations

import json
import sys
from collections import Counter, defaultdict
from datetime import timedelta
from pathlib import Path

import numpy as np
from common import CACHE, LARGE_LABELS, SMALL_LABELS, corpus_of, load_labels
from hdbscan import HDBSCAN

THRESHOLDS = (20, 30, 40, 60, 80, 100, 150)


def main() -> None:
    """Write one row per cluster and window, and per-event daily heat, then print the summary."""

    name = sys.argv[1]
    corpus, (labels, _) = corpus_of(name), load_labels()
    rows, events = [], defaultdict(list)
    for run in corpus.runs:
        kept = list(run.kept_indices)
        found = HDBSCAN(min_cluster_size=100, min_samples=5).fit(np.load(CACHE / f"{name}-centered-n10-r{run.index:02d}-s42.npy")).labels_
        since = run.evaluated_at - timedelta(hours=24)
        fresh = [since < corpus.docs[i].published_at <= run.evaluated_at for i in kept]
        truth = [labels[corpus.docs[i].content_item_id].label if corpus.docs[i].content_item_id in labels else None for i in kept]
        for cluster in sorted(set(found.tolist()) - {-1}):
            where = np.flatnonzero(found == cluster)
            recent = [corpus.docs[kept[p]] for p in where if fresh[p]]
            top, hits = Counter(truth[p] for p in where if truth[p] in (*LARGE_LABELS, *SMALL_LABELS)).most_common(1)[0] if any(
                truth[p] in (*LARGE_LABELS, *SMALL_LABELS) for p in where) else (None, 0)
            rows.append({"run": run.index, "size": len(where), "items24": len(recent), "channels24": len({d.channel for d in recent if d.channel}),
                         "social24": sum(d.source != "news" for d in recent), "event": top if hits >= 0.5 * len(where) else None})
        for event in (*LARGE_LABELS, *SMALL_LABELS):
            at = [p for p, value in enumerate(truth) if value == event]
            events[event].append((len(at), sum(fresh[p] for p in at)))
    Path(f"results/heat24-{name}.json").write_text(json.dumps({"clusters": rows, "events": events}))
    size, items = np.array([r["size"] for r in rows]), np.array([r["items24"] for r in rows])
    runs = len(corpus.runs)
    print(name, "clusters/run", round(len(rows) / runs, 1), "size median", np.median(size), "items24 quartiles", np.percentile(items, [10, 25, 50, 75, 90]),
          "docs last 24h median", np.median([sum((r.evaluated_at - timedelta(hours=24)) < corpus.docs[i].published_at for i in r.kept_indices) for r in corpus.runs]))
    small = (size < 200)
    for t in THRESHOLDS:
        ok = np.array([r["items24"] >= t and r["channels24"] >= 10 and r["social24"] >= 3 for r in rows])
        story = np.array([r["event"] is not None for r in rows])
        print(f">={t}: items only {np.mean(items >= t):.0%} | with channels+social {ok.mean():.0%} = {ok.sum() / runs:.1f}/run | size<200 {ok[small].mean():.0%} | tracked events {ok[story].mean():.0%} (n={story.sum()})")
    for event, series in events.items():
        total = max(n for n, _ in series)
        first = {t: next((r for r, (_, h) in enumerate(series) if h >= t), None) for t in (40, 60, 100)}
        hundred = next((r for r, (n, _) in enumerate(series) if n >= 100), None)
        print(f"{event:<20} max in window {total:>5} peak24h {max(h for _, h in series):>4} first run with 100 posts {hundred} heat then {series[hundred][1] if hundred is not None else '-'} first run >=40/60/100 per day {first}")


if __name__ == "__main__":
    main()
