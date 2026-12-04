"""Wave 3C 3-seed tuning: verify FP <= 5.0, all_met >= 7.5, top20 <= 40 across ALL 3 SEEDS (42, 43, 44).

Tests principled SmartMatch split-join calibration (`join_min_cos=0.65, join_min_lex_cos=0.35` vs `0.55/0.30`
vs `0.72/0.38`) and non-flickering `min_coarse_keep` (60-75) + slightly cleaner valley gate (`max_cond_r=0.08`).
"""

from __future__ import annotations

import json
import sys
import time
from pathlib import Path

sys.path.insert(0, "/work/scripts")
sys.path.insert(0, "/gt")

from divisive_hybrid import valley_carve_cluster  # noqa: E402
from eval_exact_3seeds import count_llm_analysis_calls  # noqa: E402
from harness import (  # noqa: E402
    format_summary_line,
    load_corpus,
    score_goal,
    summarize_three_seeds,
)
from match_variants import SmartMatchConfig, run_smart_series  # noqa: E402
from screen_wave1 import CandidateStore  # noqa: E402
from trend_scoring import load_expectations, parse_labels  # noqa: E402


def main() -> int:
    """Run 3-seed (42, 43, 44) Wave 3C screening on CandidateStore."""

    t0 = time.perf_counter()
    corpus = load_corpus(Path("/work/.cache/flat-corpus"))
    store = CandidateStore(corpus, Path("/work/.cache/flat-candidates"))
    labels_dir = Path("/gt/sets/trend-labels-20261127")
    labels = parse_labels([
        json.loads(line)
        for line in (labels_dir / "labels.jsonl").read_text(encoding="utf-8").splitlines()
        if line.strip()
    ])
    expectations = load_expectations(labels_dir / "expectations.json")
    ecco_items = frozenset(iid for iid, row in labels.items() if row.label == "ecco" and not row.unsure)

    # Pre-cache store features & graphs once for all 59 runs so 3-seed configs fly in ~25s each!
    feats_list = [store.features(i) for i in range(len(corpus.runs))]
    graphs_list = [store.graph(i, k=20, lexical_weight=0.35, sim_min=0.35, graph_mode="snn") for i in range(len(corpus.runs))]
    print(f"Loaded + pre-cached 59 graphs in {time.perf_counter() - t0:.1f}s", flush=True)

    sm_mid65 = SmartMatchConfig(
        min_overlap=0.20,
        min_topic_share=0.20,
        match_min_cos=0.60,
        join_min_overlap=0.50,
        join_min_cos=0.65,
        join_min_lex_cos=0.35,
        guard_min_items=30,
        guard_min_share=0.30,
        guard_trend_min_items=0,
        guard_drop_remnant_below=15,
    )
    sm_soft55 = SmartMatchConfig(
        min_overlap=0.20,
        min_topic_share=0.20,
        match_min_cos=0.60,
        join_min_overlap=0.50,
        join_min_cos=0.55,
        join_min_lex_cos=0.30,
        guard_min_items=30,
        guard_min_share=0.30,
        guard_trend_min_items=0,
        guard_drop_remnant_below=15,
    )
    sm_strict80 = SmartMatchConfig(
        min_overlap=0.20,
        min_topic_share=0.25,
        match_min_cos=0.65,
        join_min_overlap=0.50,
        join_min_cos=0.80,
        join_min_lex_cos=0.45,
        guard_min_items=30,
        guard_min_share=0.30,
        guard_trend_min_items=0,
        guard_drop_remnant_below=15,
    )

    def make_vc(**kw):
        return lambda c, r, s: valley_carve_cluster(graphs_list[r.index], feats_list[r.index], seed=s, **kw)

    base_vc = dict(
        coarse_res=0.8, coarse_merge_emb=0.82, coarse_merge_lex=0.48,
        sub_gamma_cpm=0.02, sub_merge_cond=0.10, sub_merge_emb=0.62, sub_merge_lex=0.22,
        min_sub_size=18, min_sub_cohesion=0.80, max_cond_r=0.070, max_emb_r=0.88, max_lex_r=0.48,
        min_coarse_keep=75, keep_remainder_min_size=60,
    )

    configs = [
        ("C1-bal-smMid65", make_vc(**base_vc), sm_mid65),
        ("C2-bal-smSoft55", make_vc(**base_vc), sm_soft55),
        ("C3-bal-smStrict80", make_vc(**base_vc), sm_strict80),
        ("C4-r07-mc70-smMid65", make_vc(**{**base_vc, "coarse_res": 0.7, "min_coarse_keep": 70, "keep_remainder_min_size": 55}), sm_mid65),
        ("C5-mc60-h80-smSoft55", make_vc(**{**base_vc, "min_coarse_keep": 60, "keep_remainder_min_size": 50}), sm_soft55),
        ("C6-cond08-mc75-smMid65", make_vc(**{**base_vc, "max_cond_r": 0.080, "max_lex_r": 0.52}), sm_mid65),
        ("C7-mc75-h81-smSoft55", make_vc(**{**base_vc, "min_sub_cohesion": 0.81, "min_coarse_keep": 75, "keep_remainder_min_size": 60}), sm_soft55),
    ]

    results = []
    for name, fn, sm in configs:
        per_seed = []
        for s in (42, 43, 44):
            out = run_smart_series(corpus, seed=s, cluster_fn=fn, match_cfg=sm, namespace=f"w3c-{name}-s{s}", ecco_items=ecco_items)
            sc = score_goal(out, corpus, labels, expectations)
            sc["llm_topic_calls"] = count_llm_analysis_calls(out.run_results)
            per_seed.append(sc)
        agg = summarize_three_seeds(name, per_seed)
        agg["llm_calls_mean"] = round(sum(x["llm_topic_calls"] for x in per_seed) / 3.0, 1)
        print(format_summary_line(agg), f"| llm={agg['llm_calls_mean']}", flush=True)
        lg_miss = [
            [f"{k}:{v['missed']}" for k, v in s["large_labels"].items() if v["missed"]]
            for s in per_seed
        ]
        print(f"    LARGE_MISS={lg_miss}", flush=True)
        results.append(agg)

    Path("/work/.cache/wave3c_3seeds.json").write_text(json.dumps(results, indent=2), encoding="utf-8")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
