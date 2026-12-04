"""Wave 3B screening: Optimized Two-Scale Density-Valley Carving (`sub_gamma_cpm=0.02..0.03`) + Strict SmartMatch.

Tests the exact breakthrough combination discovered from `diagnose_ecco_early.py` and `task-494`:
    - `sub_gamma_cpm = 0.02..0.03` isolates ECCO right from Run 54 (18/22, 03/11 05:00) and Laos from Run 55 (21/27),
      while one-vs-rest `(cond_R, emb_R, lex_R)` keeps ALL 7 large topics 100% intact (ARI ~0.88).
    - Strict `SmartMatchConfig` (`join_min_cos=0.80, join_min_lex_cos=0.45` or `join_min_overlap=None`, plus
      anti-ID-hijacking `min_topic_share=0.25, match_min_cos=0.65`) prevents MATCH from re-swallowing carved
      sub-events back into containers.
    - Tighter `min_coarse_keep` / `min_sub_cohesion` controls `top20 <= 40` (<= 1.8x baseline LLM budget).
"""

from __future__ import annotations

import json
import sys
import time
from pathlib import Path

sys.path.insert(0, "/work/scripts")
sys.path.insert(0, "/gt")

from divisive_hybrid import valley_carve_cluster  # noqa: E402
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
    """Run Wave 3B screening on seed 42."""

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

    # SmartMatch presets: strict lexical+cosine join OR no split-join at all (since coarse merge handles large splits).
    sm_strict_join = SmartMatchConfig(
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
    sm_no_join = SmartMatchConfig(
        min_overlap=0.20,
        min_topic_share=0.25,
        match_min_cos=0.65,
        join_min_overlap=None,
        join_min_cos=None,
        join_min_lex_cos=None,
        guard_min_items=30,
        guard_min_share=0.30,
        guard_trend_min_items=0,
        guard_drop_remnant_below=15,
    )
    sm_strict_tguard = SmartMatchConfig(
        min_overlap=0.20,
        min_topic_share=0.25,
        match_min_cos=0.65,
        join_min_overlap=0.50,
        join_min_cos=0.80,
        join_min_lex_cos=0.45,
        fallback_max_gap_hours=24,
        fallback_min_cos=0.82,
        fallback_min_lex_cos=0.40,
        guard_min_items=30,
        guard_min_share=0.30,
        guard_trend_min_items=15,
        guard_drop_remnant_below=15,
    )
    sm_nojoin_tguard = SmartMatchConfig(
        min_overlap=0.20,
        min_topic_share=0.25,
        match_min_cos=0.65,
        join_min_overlap=None,
        join_min_cos=None,
        join_min_lex_cos=None,
        fallback_max_gap_hours=24,
        fallback_min_cos=0.82,
        fallback_min_lex_cos=0.40,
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

    vc_g02_base = make_vc(
        coarse_res=0.8, coarse_merge_emb=0.82, coarse_merge_lex=0.48,
        sub_gamma_cpm=0.02, sub_merge_cond=0.10, sub_merge_emb=0.62, sub_merge_lex=0.22,
        min_sub_size=16, min_sub_cohesion=0.78, max_cond_r=0.070, max_emb_r=0.88, max_lex_r=0.48,
        min_coarse_keep=60, keep_remainder_min_size=50,
    )
    vc_g02_compact = make_vc(
        coarse_res=0.8, coarse_merge_emb=0.82, coarse_merge_lex=0.48,
        sub_gamma_cpm=0.02, sub_merge_cond=0.10, sub_merge_emb=0.62, sub_merge_lex=0.22,
        min_sub_size=18, min_sub_cohesion=0.80, max_cond_r=0.070, max_emb_r=0.88, max_lex_r=0.48,
        min_coarse_keep=75, keep_remainder_min_size=60,
    )
    vc_g02_tight82 = make_vc(
        coarse_res=0.8, coarse_merge_emb=0.82, coarse_merge_lex=0.48,
        sub_gamma_cpm=0.02, sub_merge_cond=0.10, sub_merge_emb=0.62, sub_merge_lex=0.22,
        min_sub_size=18, min_sub_cohesion=0.82, max_cond_r=0.070, max_emb_r=0.88, max_lex_r=0.48,
        min_coarse_keep=80, keep_remainder_min_size=65,
    )
    vc_g03_compact = make_vc(
        coarse_res=0.8, coarse_merge_emb=0.82, coarse_merge_lex=0.48,
        sub_gamma_cpm=0.03, sub_merge_cond=0.10, sub_merge_emb=0.62, sub_merge_lex=0.22,
        min_sub_size=18, min_sub_cohesion=0.80, max_cond_r=0.070, max_emb_r=0.88, max_lex_r=0.48,
        min_coarse_keep=75, keep_remainder_min_size=60,
    )

    configs: list[tuple[str, object, SmartMatchConfig | None]] = [
        ("W3B-g02-stdM", vc_g02_base, None),
        ("W3B-g02-strictJ", vc_g02_base, sm_strict_join),
        ("W3B-g02-noJoin", vc_g02_base, sm_no_join),
        ("W3B-g02-comp-strictJ", vc_g02_compact, sm_strict_join),
        ("W3B-g02-comp-noJoin", vc_g02_compact, sm_no_join),
        ("W3B-g02-t82-strictJ", vc_g02_tight82, sm_strict_join),
        ("W3B-g02-comp-tguard", vc_g02_compact, sm_strict_tguard),
        ("W3B-g02-comp-njTguard", vc_g02_compact, sm_nojoin_tguard),
        ("W3B-g03-comp-strictJ", vc_g03_compact, sm_strict_join),
        ("W3B-g03-comp-noJoin", vc_g03_compact, sm_no_join),
    ]

    all_results = []
    for name, fn, sm_cfg in configs:
        if sm_cfg is None:
            out = run_standard_series(
                corpus, seed=42, cluster_fn=fn, match_cfg=MatchConfig(),
                namespace=f"w3b-{name}", ecco_items=ecco_items,
            )
        else:
            out = run_smart_series(
                corpus, seed=42, cluster_fn=fn, match_cfg=sm_cfg,
                namespace=f"w3b-{name}", ecco_items=ecco_items,
            )
        sc = score_goal(out, corpus, labels, expectations)
        agg = summarize_three_seeds(name, [sc])
        print(format_summary_line(agg), flush=True)
        sm = " ".join(f"{k[:4]}:{v['cov']:.2f}/{v['pur']:.2f}" for k, v in sc["small_labels"].items())
        lg_miss = [f"{k}:{v['missed']}" for k, v in sc["large_labels"].items() if v["missed"]]
        print(f"    SMALL: {sm}", flush=True)
        print(f"    LARGE_MISS: {lg_miss} | ECCO_CLUST: {sc['ecco_cluster_trace']} | ECCO_TOPIC: {sc['ecco_topic_trace']}", flush=True)
        all_results.append(agg)

    Path("/work/.cache/wave3b_results.json").write_text(json.dumps(all_results, indent=2), encoding="utf-8")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
