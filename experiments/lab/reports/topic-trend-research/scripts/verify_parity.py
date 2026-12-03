"""Verify exact parity between `harness.py` and stored lab reports for flat-mcs100 and flat-mcs50."""

from __future__ import annotations

import json
import sys
from pathlib import Path

from hdbscan import HDBSCAN

sys.path.insert(0, "/work/scripts")
sys.path.insert(0, "/gt")

from harness import (  # noqa: E402
    MatchConfig,
    format_summary_line,
    load_corpus,
    run_standard_series,
    score_goal,
    summarize_three_seeds,
)
from trend_scoring import load_expectations, parse_labels  # noqa: E402


def main() -> int:
    """Run flat-mcs100 and flat-mcs50 across 3 seeds and diff against stored trend-report-detect.json."""

    corpus = load_corpus(Path("/work/.cache/flat-corpus"))
    labels_dir = Path("/gt/sets/trend-labels-20261127")
    labels = parse_labels([
        json.loads(line)
        for line in (labels_dir / "labels.jsonl").read_text(encoding="utf-8").splitlines()
        if line.strip()
    ])
    expectations = load_expectations(labels_dir / "expectations.json")
    ecco_items = frozenset(iid for iid, row in labels.items() if row.label == "ecco" and not row.unsure)

    for mcs in (100, 50):
        def make_cluster(min_size: int):
            def _cluster(c, run, seed):
                reduced = c.umap_by_seed[seed][run.index]
                model = HDBSCAN(
                    min_cluster_size=min_size,
                    min_samples=5,
                    metric="euclidean",
                    cluster_selection_method="eom",
                    prediction_data=True,
                )
                model.fit(reduced)
                return model.labels_
            return _cluster

        scores = []
        for seed in (42, 43, 44):
            out = run_standard_series(
                corpus,
                seed=seed,
                cluster_fn=make_cluster(mcs),
                match_cfg=MatchConfig(),
                namespace=f"flat-mcs{mcs}-s{seed}",
                ecco_items=ecco_items,
            )
            sc = score_goal(out, corpus, labels, expectations)
            scores.append(sc)

            ref_path = Path(f"/lab-runs/flat-mcs{mcs}-s{seed}/trend-report-detect.json")
            ref = json.loads(ref_path.read_text(encoding="utf-8"))
            print(
                f"PARITY mcs={mcs} s{seed}: "
                f"sim pct={sc['expectations_met']['percent']} vs ref={ref['expectations_met']['percent']} | "
                f"sim all={sc['expectations_met']['labels_all_met']} vs ref={ref['expectations_met']['labels_all_met']} | "
                f"sim ari={sc['partition']['ari']} vs ref={ref['partition']['ari']} | "
                f"sim fp={sc['false_positives']['count']}/{sc['false_positives']['trends']} "
                f"vs ref={ref['false_positives']['count']}/{ref['false_positives']['trends']}"
            )
        agg = summarize_three_seeds(f"baseline-flat-mcs{mcs}", scores)
        print("SUMMARY:", format_summary_line(agg))
        for s in scores:
            if s["seed"] == 42:
                print("  s42 small labels:")
                for name, info in s["small_labels"].items():
                    print(f"    {name:18s} cov={info['cov']:.3f} pur={info['pur']:.3f} frag={info['frag']} delay={info['delay']} missed={info['missed']}")
                print("  s42 ecco topic trace:", s["ecco_topic_trace"])
                print("  s42 learjet:", s["learjet"])
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
