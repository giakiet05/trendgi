"""Attach documents outside every cluster to topics known earlier, scored on the labelled events.

The topic library of run r is the clusters of run r - lag (lag 4: topic seen a day ago; lag 28: seven days ago).
Tested documents are outliers of run r published in its last 24 hours. Run: dk.sh loose_docs.py full
With a second argument `all`, every document of the last 24 hours is tested, as if no cluster had formed (cooled topics).
"""

from __future__ import annotations

import sys
from collections import Counter
from datetime import timedelta

import numpy as np
from common import CACHE, LARGE_LABELS, SMALL_LABELS, corpus_of, load_labels
from hdbscan import HDBSCAN

EVENTS = {*LARGE_LABELS, *SMALL_LABELS}
STEP, TOP = 4, 5


def main() -> None:
    """Print precision and recall per rule, threshold and library age."""

    name, everything = sys.argv[1], sys.argv[2:] == ["all"]
    corpus, (labels, _) = corpus_of(name), load_labels()
    raw = corpus.embeddings / np.linalg.norm(corpus.embeddings, axis=1, keepdims=True)
    truth = [labels[d.content_item_id].label if d.content_item_id in labels else None for d in corpus.docs]
    runs = {run.index: run for run in corpus.runs}
    wanted = range(2, len(corpus.runs), STEP)
    found = {r: HDBSCAN(min_cluster_size=100, min_samples=5).fit(np.load(CACHE / f"{name}-centered-n10-r{r:02d}-s42.npy")).labels_ for r in wanted}
    for lag in (4, 28):
        rows, reachable, tested = [], 0, 0
        for r in wanted:
            if r - lag not in found:
                continue
            run, kept, old = runs[r], np.array(runs[r].kept_indices), np.array(runs[r - lag].kept_indices)
            mean = raw[kept].mean(axis=0)
            unit = lambda idx: (lambda v: v / np.linalg.norm(v, axis=1, keepdims=True))(raw[idx] - mean)  # noqa: E731
            since = run.evaluated_at - timedelta(hours=24)
            loose = np.array([i for i, c in zip(kept, found[r]) if (everything or c < 0) and corpus.docs[i].published_at > since])
            groups = [old[found[r - lag] == c] for c in range(found[r - lag].max() + 1)]
            events = []
            for group in groups:
                top, hits = Counter(truth[i] for i in group).most_common(1)[0]
                events.append(top if top in EVENTS and hits >= 0.5 * len(group) else None)
            docs = unit(loose)
            centroid = np.stack([(lambda c: docs @ (c / np.linalg.norm(c)))(unit(g).mean(axis=0)) for g in groups], axis=1)
            near = np.stack([np.sort(docs @ unit(g).T, axis=1)[:, -TOP:].mean(axis=1) for g in groups], axis=1)
            tested += len(loose)
            reachable += sum(truth[i] in events and truth[i] in EVENTS for i in loose)
            for p, i in enumerate(loose):
                row = [truth[i]]
                for score in (centroid, near):
                    best = int(score[p].argmax())
                    row += [score[p, best], events[best], score[p, best] - np.partition(score[p], -2)[-2]]
                rows.append(row)
        print(f"\nlag {lag}: loose docs {tested}, labelled event with a known topic {reachable}")
        for rule, at in (("centroid", 1), ("5 nearest posts", 4)):
            for t in (0.4, 0.5, 0.55, 0.6, 0.65, 0.7, 0.75, 0.8):
                for margin in (0.0, 0.05):
                    taken = [x for x in rows if x[at] >= t and x[at + 2] >= margin]
                    on_event = [x for x in taken if x[at + 1] is not None]
                    good = sum(x[0] == x[at + 1] for x in on_event)
                    bad = sum(x[0] is not None and x[0] != x[at + 1] for x in on_event)
                    print(f"{rule:<16} >= {t:.2f} margin {margin:.2f}: attached {len(taken) / max(1, tested):.0%} | on events right {good} wrong {bad} unlabelled {len(on_event) - good - bad} | recall {good / max(1, reachable):.0%}")


if __name__ == "__main__":
    main()
