"""Wave 3 screening: Two-Scale Density-Valley Carving (`valley_carve_cluster`) + `SmartMatchConfig`.

Evaluates full 59-run flat-volume series on seed 42 against all 55 ground-truth expectations.
"""

from __future__ import annotations

import json
import sys
import time
from pathlib import Path

sys.path.insert(0, "/work/scripts")
sys.path.insert(0, "/gt")

from divisive_hybrid import cpm_agglom_cluster, valley_carve_cluster  # noqa: E402
from harness import (  # noqa: E402
    MatchConfig,
    format_summary_line,
    load_corpus,
    run_standard_series,
    score_goal,
    summarize_three_seeds,
)
from match_variants import SmartMatchConfig, run_smart_series  # noqa: E402
from screen_wave1 import CandidateStore  # noqa: E402
from trend_scoring import load_expectations, parse_labels  # noqa: E402


def main() -> int:
    """Run Wave 3 screening on seed 42."""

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
    print(f"Loaded corpus + store in {time.perf_counter() - t0:.1f}s", flush=True)

    # SmartMatch presets
    sm_base = SmartMatchConfig(
        min_overlap=0.20,
        min_topic_share=0.25,
        match_min_cos=0.60,
        join_min_overlap=0.50,
        join_min_cos=0.60,
        join_min_lex_cos=0.30,
        guard_min_items=30,
        guard_min_share=0.30,
        guard_trend_min_items=0,
        guard_drop_remnant_below=15,
    )
    sm_fb24 = SmartMatchConfig(
        min_overlap=0.20,
        min_topic_share=0.25,
        match_min_cos=0.60,
        join_min_overlap=0.50,
        join_min_cos=0.60,
        join_min_lex_cos=0.30,
        fallback_max_gap_hours=24,
        fallback_min_cos=0.80,
        fallback_min_lex_cos=0.35,
        guard_min_items=30,
        guard_min_share=0.30,
        guard_trend_min_items=0,
        guard_drop_remnant_below=15,
    )
    sm_tguard = SmartMatchConfig(
        min_overlap=0.20,
        min_topic_share=0.25,
        match_min_cos=0.60,
        join_min_overlap=0.50,
        join_min_cos=0.60,
        join_min_lex_cos=0.30,
        fallback_max_gap_hours=24,
        fallback_min_cos=0.80,
        fallback_min_lex_cos=0.35,
        guard_min_items=30,
        guard_min_share=0.30,
        guard_trend_min_items=15,
        guard_drop_remnant_below=15,
    )

    def make_vc(**kwargs):
        return lambda c, r, s: valley_carve_cluster(
            store.graph(r.index, k=20, lexical_weight=0.35, sim_min=0.35, graph_mode="snn"),
            store.features(r.index),
            seed=s,
            **kwargs,
        )

    vc_tight = make_vc(
        coarse_res=0.8, coarse_merge_emb=0.82, coarse_merge_lex=0.48,
        sub_gamma_cpm=0.01, min_sub_size=18, min_sub_cohesion=0.80,
        max_cond_r=0.055, max_emb_r=0.86, max_lex_r=0.42, min_coarse_keep=50,
    )
    vc_wide = make_vc(
        coarse_res=0.8, coarse_merge_emb=0.82, coarse_merge_lex=0.48,
        sub_gamma_cpm=0.01, min_sub_size=16, min_sub_cohesion=0.78,
        max_cond_r=0.070, max_emb_r=0.88, max_lex_r=0.48, min_coarse_keep=50,
    )
    vc_r06 = make_vc(
        coarse_res=0.6, coarse_merge_emb=0.82, coarse_merge_lex=0.48,
        sub_gamma_cpm=0.01, min_sub_size=16, min_sub_cohesion=0.78,
        max_cond_r=0.065, max_emb_r=0.88, max_lex_r=0.46, min_coarse_keep=50,
    )
    vc_r10 = make_vc(
        coarse_res=1.0, coarse_merge_emb=0.80, coarse_merge_lex=0.45,
        sub_gamma_cpm=0.01, min_sub_size=16, min_sub_cohesion=0.78,
        max_cond_r=0.065, max_emb_r=0.88, max_lex_r=0.46, min_coarse_keep=50,
    )
    vc_compact = make_vc(
        coarse_res=0.8, coarse_merge_emb=0.80, coarse_merge_lex=0.45,
        sub_gamma_cpm=0.01, min_sub_size=18, min_sub_cohesion=0.80,
        max_cond_r=0.070, max_emb_r=0.88, max_lex_r=0.48, min_coarse_keep=60,
        keep_remainder_min_size=55,
    )
    cpm06_fn = lambda c, r, s: cpm_agglom_cluster(
        store.graph(r.index, k=20, lexical_weight=0.35, sim_min=0.35, graph_mode="snn"),
        store.features(r.index), gamma_cpm=0.06, seed=s,
        min_micro_size=10, merge_emb_cos=0.65, merge_lex_cos=0.28,
        min_size_small=15, min_size_large=80, min_small_cohesion=0.68,
        reassign_small_micros=True, reassign_min_cos=0.68,
    )

    configs: list[tuple[str, object, SmartMatchConfig | None]] = [
        ("V1-vc-r08-tight-stdM", vc_tight, None),
        ("V2-vc-r08-wide-stdM", vc_wide, None),
        ("V3-vc-r06-mid-stdM", vc_r06, None),
        ("V4-vc-r10-mid-stdM", vc_r10, None),
        ("V5-vc-r08-compact-stdM", vc_compact, None),
        ("V6-vc-r08-wide-smBase", vc_wide, sm_base),
        ("V7-vc-r06-mid-smBase", vc_r06, sm_base),
        ("V8-vc-r08-compact-smFb", vc_compact, sm_fb24),
        ("V9-vc-r08-wide-smTguard", vc_wide, sm_tguard),
        ("V10-cpm06-smBase", cpm06_fn, sm_base),
    ]

    all_results = []
    for name, fn, sm_cfg in configs:
        if sm_cfg is None:
            out = run_standard_series(
                corpus, seed=42, cluster_fn=fn, match_cfg=MatchConfig(),
                namespace=f"w3-{name}", ecco_items=ecco_items,
            )
        else:
            out = run_smart_series(
                corpus, seed=42, cluster_fn=fn, match_cfg=sm_cfg,
                namespace=f"w3-{name}", ecco_items=ecco_items,
            )
        sc = score_goal(out, corpus, labels, expectations)
        agg = summarize_three_seeds(name, [sc])
        print(format_summary_line(agg), flush=True)
        sm = " ".join(f"{k[:4]}:{v['cov']:.2f}/{v['pur']:.2f}" for k, v in sc["small_labels"].items())
        lg_miss = [f"{k}:{v['missed']}" for k, v in sc["large_labels"].items() if v["missed"]]
        print(f"    SMALL: {sm}", flush=True)
        print(f"    LARGE_MISS: {lg_miss} | ECCO_CLUST: {sc['ecco_cluster_trace']} | ECCO_TOPIC: {sc['ecco_topic_trace']}", flush=True)
        all_results.append(agg)

    Path("/work/.cache/wave3_results.json").write_text(json.dumps(all_results, indent=2), encoding="utf-8")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
