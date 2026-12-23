"""Where are points lost? Replace clustering by the event labels and replay the unchanged matching and trend steps.

`oracle`: every labeled event is exactly one cluster; other documents keep their valley_carve cluster (gate 18).
`vc`: valley_carve itself. Both run with the old matcher and with SmartMatch, at gates 0 and 100.
"""

from __future__ import annotations

import json
import statistics
from pathlib import Path

import numpy as np
from common import LARGE_LABELS, SMALL_LABELS, corpus_of, features_of, load_labels
from harness import run_standard_series, score_goal
from match_variants import SmartMatchConfig, run_smart_series

from trend_processor.processing.clustering_strategies import drop_small_clusters
from trend_processor.processing.graph_clustering import build_hybrid_knn_graph, valley_carve_cluster
from trend_processor.processing.story_fragments import merge_repeated_story_fragments

EVENTS = (*LARGE_LABELS, *SMALL_LABELS)
SEED = 42


def main() -> None:
    """Replay both partitions with both matchers and print failed checks."""

    corpus, (labels, expectations) = corpus_of("flat"), load_labels()
    match = SmartMatchConfig(**json.loads(Path("/scripts/winner_config.json").read_text())["smart_match"])
    parts: dict[str, dict[int, np.ndarray]] = {"vc": {}, "oracle": {}}
    for run in corpus.runs:
        features, texts = features_of(corpus, run)
        carve = merge_repeated_story_fragments(
            valley_carve_cluster(build_hybrid_knn_graph(features), features, seed=SEED), features, texts)
        perfect = np.asarray(carve).copy()
        for pos, i in enumerate(run.kept_indices):
            row = labels.get(corpus.docs[i].content_item_id)
            if row is not None and not row.unsure and row.label in EVENTS:
                perfect[pos] = 100_000 + EVENTS.index(row.label)
        # Events of under 3 documents cannot open a trend and would only add singleton topics.
        parts["vc"][run.index], parts["oracle"][run.index] = np.asarray(carve), drop_small_clusters(perfect, 3)
    report = []
    for part, matcher, gate in ((p, m, g) for p in parts for m in ("old", "smart") for g in (0, 100)):
        def cluster_fn(_corpus, run, _seed, part=part, gate=gate):
            """Return the prepared labels of a window after the size gate."""

            return drop_small_clusters(parts[part][run.index], gate)

        name = f"{part}-{matcher}-{gate}"
        output = (run_standard_series(corpus, seed=SEED, cluster_fn=cluster_fn, namespace=name) if matcher == "old" else
                  run_smart_series(corpus, seed=SEED, cluster_fn=cluster_fn, match_cfg=match, namespace=name))
        score = score_goal(output, corpus, labels, expectations)
        missed = {n: [c["check"] for c in row["checks"] if c["met"] is False]
                  for n, row in score["full_report"]["trends_by_label"].items()}
        row = {"arm": name, "percent": score["expectations_met"]["percent"], "ari": score["partition"]["ari"],
               "false_positives": score["false_positives"]["count"], "missed": {k: v for k, v in missed.items() if v}}
        report.append(row)
        print(json.dumps(row), flush=True)
    Path("/lab/results/oracle-flat.json").write_text(json.dumps(report, indent=1))


if __name__ == "__main__":
    main()
