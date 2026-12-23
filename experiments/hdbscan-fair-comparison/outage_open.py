"""Opening threshold while one source is silent: missed and extra openings on the 66k set.

Every (window, silent source) pair assumes the source has been silent for the whole last 24 hours. Two populations: the labelled
events, and every HDBSCAN cluster (centered, mcs 100, seed 42; clusters are not refitted without the source). A case is hot when
all sources give 40 posts in 24 hours. Run: dk.sh outage_open.py full
"""

from __future__ import annotations

import sys
from collections import Counter
from datetime import timedelta

import numpy as np
from common import CACHE, LARGE_LABELS, SMALL_LABELS, corpus_of, load_labels
from hdbscan import HDBSCAN

SOURCES = ("news", "threads", "tiktok", "youtube")
OPEN = 40
RULES = {"keep 40": lambda s: 40, "40-5": lambda s: 35, "40-10": lambda s: 30, "40 x live share of all posts": lambda s: 40 * (1 - s)}


def main() -> None:
    """Print, per silent source and rule, hot cases still opened and cold cases opened by mistake."""

    corpus, (labels, _) = corpus_of(sys.argv[1]), load_labels()
    events = {*LARGE_LABELS, *SMALL_LABELS}
    groups = {"events": [], "clusters": []}
    shares = []
    for run in corpus.runs:
        kept = list(run.kept_indices)
        since = run.evaluated_at - timedelta(hours=24)
        fresh = [corpus.docs[i].published_at > since for i in kept]
        total = Counter(corpus.docs[i].source for i, new in zip(kept, fresh) if new)
        shares.append({s: total[s] / max(1, sum(total.values())) for s in SOURCES})
        found = HDBSCAN(min_cluster_size=100, min_samples=5).fit(np.load(CACHE / f"{sys.argv[1]}-centered-n10-r{run.index:02d}-s42.npy")).labels_
        by_event, by_cluster = {}, {}
        for i, new, cluster in zip(kept, fresh, found):
            if not new:
                continue
            known = labels.get(corpus.docs[i].content_item_id)
            if known and known.label in events:
                by_event.setdefault(known.label, Counter())[corpus.docs[i].source] += 1
            if cluster >= 0:
                by_cluster.setdefault(cluster, Counter())[corpus.docs[i].source] += 1
        groups["events"].append(list(by_event.values()))
        groups["clusters"].append(list(by_cluster.values()))
    print("mean share of posts", {s: round(float(np.mean([x[s] for x in shares])), 2) for s in SOURCES})
    for population, runs in groups.items():
        for off in (*SOURCES, "all four"):
            for name, rule in RULES.items():
                hot = opened = cold = extra = 0
                for share, counters in zip(shares, runs):
                    for source in SOURCES if off == "all four" else (off,):
                        for counter in counters:
                            full, live = sum(counter.values()), sum(counter.values()) - counter[source]
                            passes = live >= rule(share[source])
                            hot += full >= OPEN
                            opened += full >= OPEN and passes
                            cold += full < OPEN
                            extra += full < OPEN and passes
                print(f"{population:<8} off {off:<8} {name:<28} hot still open {opened}/{hot} ({opened / max(1, hot):.0%}) | cold opened {extra}/{cold} ({extra / max(1, cold):.1%})")


if __name__ == "__main__":
    main()
