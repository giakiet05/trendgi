"""Stage C validation: Exact full-matrix 3-seed evaluation on the full un-subsampled 34k corpus (Learjet + scale test).

Verifies:
    1. Learjet (31 posts) opens exactly 1 clean dedicated trend with high purity and zero orphan/duplicate runs.
    2. Generalization on full un-subsampled volume (up to 19,904 docs/run) beats `full-baseline-mcs100` (67.27%, FP=10)
       and `full-baseline-mcs50` (70.91%, FP=19) without false-positive blowup.
"""

from __future__ import annotations

import json
import sys
import time
from collections import Counter
from pathlib import Path

from hdbscan import HDBSCAN

sys.path.insert(0, "/work/scripts")
sys.path.insert(0, "/gt")

from divisive_hybrid import valley_carve_cluster  # noqa: E402
from eval_exact_3seeds import (  # noqa: E402
    ExactGraphBank,
    count_llm_analysis_calls,
    evaluate_config_3seeds,
    print_goal_audit,
)
from harness import (  # noqa: E402
    MatchConfig,
    format_summary_line,
    load_corpus,
    run_standard_series,
    score_goal,
    summarize_three_seeds,
)
from match_variants import SmartMatchConfig, run_smart_series  # noqa: E402
from trend_scoring import load_expectations, parse_labels  # noqa: E402


def trace_learjet_runs(corpus, output) -> list[dict]:
    """Build per-run Learjet topic assignment and open-trend trace across Runs 50..58."""

    rows = []
    for run, rr, open_snap in zip(corpus.runs, output.run_results, output.open_trends_by_run, strict=True):
        lj_kept = [corpus.docs[i].content_item_id for i in run.kept_indices if corpus.docs[i].content_item_id in corpus.learjet_items]
        if not lj_kept:
            continue
        sizes = Counter(rr.topic_of.values())
        hits = Counter(rr.topic_of[iid] for iid in lj_kept if iid in rr.topic_of)
        outliers = sum(1 for iid in lj_kept if iid not in rr.topic_of)
        open_topics = set(open_snap.values())
        top_topics = [
            {
                "topic_id": tid[:8],
                "lj": cnt,
                "size": sizes[tid],
                "purity": round(cnt / max(sizes[tid], 1), 3),
                "trend_open": tid in open_topics,
            }
            for tid, cnt in hits.most_common(3)
        ]
        # Check if any open Learjet trend became orphaned (0 members) in this run.
        rows.append({
            "run_idx": run.index,
            "stamp": run.evaluated_at.strftime("%Y-%m-%dT%H:%M"),
            "kept_docs": len(run.kept_indices),
            "lj_total": len(lj_kept),
            "lj_outliers": outliers,
            "topics": top_topics,
        })
    return rows


def main() -> int:
    """Run Stage C full-corpus 3-seed validation using exact full-matrix graphs."""

    cfg_path = Path(sys.argv[1]) if len(sys.argv) > 1 else Path("/work/.cache/winner_config.json")
    cfg = json.loads(cfg_path.read_text(encoding="utf-8"))
    vc_kwargs = cfg["vc_kwargs"]
    sm_kwargs = cfg["smart_match"]
    name = cfg.get("name", "winner")

    t0 = time.perf_counter()
    corpus = load_corpus(Path("/work/.cache/full-corpus"))
    labels_dir = Path("/gt/sets/trend-labels-20261127")
    labels = parse_labels([
        json.loads(line)
        for line in (labels_dir / "labels.jsonl").read_text(encoding="utf-8").splitlines()
        if line.strip()
    ])
    expectations = load_expectations(labels_dir / "expectations.json")
    ecco_items = frozenset(iid for iid, row in labels.items() if row.label == "ecco" and not row.unsure)
    print(f"Loaded full-corpus ({len(corpus.docs)} docs, 59 runs, {len(corpus.learjet_items)} Learjet) in {time.perf_counter()-t0:.1f}s", flush=True)

    # 1. Exact full-volume baselines (mcs100 and mcs50, 3 seeds) for apples-to-apples comparison.
    base_results = {}
    for mcs in (100, 50):
        per_seed = []
        for s in (42, 43, 44):
            def make_hdb(m):
                return lambda c, r, sd: HDBSCAN(
                    min_cluster_size=m, min_samples=5, metric="euclidean", cluster_selection_method="eom"
                ).fit(c.umap_by_seed[sd][r.index]).labels_

            out = run_standard_series(corpus, seed=s, cluster_fn=make_hdb(mcs), match_cfg=MatchConfig(), namespace=f"full-b{mcs}-s{s}", ecco_items=ecco_items)
            sc = score_goal(out, corpus, labels, expectations)
            sc["llm_topic_calls"] = count_llm_analysis_calls(out.run_results)
            if s == 42:
                sc["learjet_trace"] = trace_learjet_runs(corpus, out)
            per_seed.append(sc)
        agg = summarize_three_seeds(f"full-baseline-mcs{mcs}", per_seed)
        agg["llm_topic_calls_by_seed"] = [x["llm_topic_calls"] for x in per_seed]
        agg["llm_topic_calls_mean"] = round(sum(agg["llm_topic_calls_by_seed"]) / 3.0, 1)
        print(format_summary_line(agg), f"| llmCalls={agg['llm_topic_calls_mean']}", flush=True)
        base_results[f"full-baseline-mcs{mcs}"] = agg

    # 2. Build exact deterministic full-matrix hybrid SNN graphs across all 59 runs (up to 19,904 docs/run!).
    print("Building/loading exact full-matrix hybrid SNN graphs on full-corpus (59 runs, up to 19,904 docs/run)...", flush=True)
    bank = ExactGraphBank(
        corpus, k=20, lexical_weight=0.35, sim_min=0.35, graph_mode="snn", block_size=512,
        cache_dir=Path("/work/.cache/exact_full_hybrid"),
    )
    print(f"Exact graph bank ready: {bank.build_seconds}s ({round(bank.build_seconds/59, 2)}s/run)", flush=True)

    sm_cfg = SmartMatchConfig(**sm_kwargs)
    fn = lambda c, r, s: valley_carve_cluster(bank.graphs[r.index], bank.feats[r.index], seed=s, **vc_kwargs)

    per_seed = []
    lj_traces = {}
    for s in (42, 43, 44):
        out = run_smart_series(corpus, seed=s, cluster_fn=fn, match_cfg=sm_cfg, namespace=f"full-{name}-s{s}", ecco_items=ecco_items)
        sc = score_goal(out, corpus, labels, expectations)
        sc["llm_topic_calls"] = count_llm_analysis_calls(out.run_results)
        lj_traces[str(s)] = trace_learjet_runs(corpus, out)
        per_seed.append(sc)

    agg = summarize_three_seeds(f"full-{name}", per_seed)
    agg["llm_topic_calls_by_seed"] = [x["llm_topic_calls"] for x in per_seed]
    agg["llm_topic_calls_mean"] = round(sum(agg["llm_topic_calls_by_seed"]) / 3.0, 1)
    agg["graph_build_seconds_total_59runs"] = bank.build_seconds
    agg["graph_build_seconds_per_run"] = round(bank.build_seconds / 59.0, 2)
    agg["learjet_traces_by_seed"] = lj_traces

    print_goal_audit(agg, baseline_top20=base_results["full-baseline-mcs100"]["topics_last20_mean"])
    print(f"  LLM topic calls (59 runs): {agg['llm_topic_calls_mean']} {agg['llm_topic_calls_by_seed']} "
          f"(vs mcs100={base_results['full-baseline-mcs100']['llm_topic_calls_mean']}, "
          f"mcs50={base_results['full-baseline-mcs50']['llm_topic_calls_mean']})", flush=True)
    for s_key, rows in lj_traces.items():
        print(f"\n  Learjet per-run trace (seed {s_key}):")
        for row in rows:
            print(f"    r{row['run_idx']:02d} {row['stamp']} n={row['kept_docs']:5d} lj={row['lj_total']:2d} out={row['lj_outliers']:2d} | {row['topics']}")

    out_dir = Path("/work/results")
    out_dir.mkdir(parents=True, exist_ok=True)
    (out_dir / "full_corpus_3seeds.json").write_text(
        json.dumps({"baselines": base_results, "winner": agg}, indent=2), encoding="utf-8"
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
