"""Wave 4 decisive validation: Exact full-matrix 3-seed (42, 43, 44) x 59-run evaluation and 4-way ablation.

Runs with ZERO candidate-cache approximation (`build_run_features` + exact `build_hybrid_knn_graph`) on
`flat-corpus`, plus computes exact `ANALYZE_TOPICS` simulated LLM calls (`jaccard < 0.7`) for all baselines
and ablations.
"""

from __future__ import annotations

import json
import sys
import time
from dataclasses import asdict
from pathlib import Path

from hdbscan import HDBSCAN

sys.path.insert(0, "/work/scripts")
sys.path.insert(0, "/gt")

from divisive_hybrid import conductance_agglomerative_merge, valley_carve_cluster  # noqa: E402
from eval_exact_3seeds import (  # noqa: E402
    ExactGraphBank,
    count_llm_analysis_calls,
    evaluate_config_3seeds,
    print_goal_audit,
)
from graph_clustering import community_cohesion, louvain_communities  # noqa: E402
from harness import (  # noqa: E402
    MatchConfig,
    format_summary_line,
    load_corpus,
    run_standard_series,
    score_goal,
    summarize_three_seeds,
)
from match_variants import SmartMatchConfig  # noqa: E402
from trend_scoring import load_expectations, parse_labels  # noqa: E402


def coarse_only_cluster(adj, features, *, seed: int = 42, coarse_res: float = 0.8, min_keep: int = 75):
    """Ablation helper: Coarse hybrid SNN Louvain + macro consolidation WITHOUT density-valley carving."""

    import numpy as np

    n = adj.shape[0]
    raw = louvain_communities(adj, resolution=coarse_res, seed=seed)
    by_c: dict[int, list[int]] = {}
    for i, c in enumerate(raw):
        by_c.setdefault(int(c), []).append(i)
    groups = [np.asarray(v, dtype=np.int32) for v in by_c.values() if len(v) >= 18]
    if len(groups) >= 2:
        groups = conductance_agglomerative_merge(
            groups, adj, features, merge_min_cond=0.01, merge_emb_cos=0.82, merge_lex_cos=0.48
        )
    labels = np.full(n, -1, dtype=int)
    nid = 0
    for g in sorted(groups, key=lambda x: -len(x)):
        if len(g) >= min_keep:
            labels[g] = nid
            nid += 1
        elif len(g) >= 18:
            coh, _ = community_cohesion(features.emb_centered, g)
            if coh >= 0.82:
                labels[g] = nid
                nid += 1
    return labels


def run_baselines(corpus, labels, expectations) -> dict[str, dict]:
    """Run exact 3-seed flat-mcs100 and flat-mcs50 baselines with simulated LLM call counts."""

    ecco_items = frozenset(iid for iid, row in labels.items() if row.label == "ecco" and not row.unsure)
    out_map: dict[str, dict] = {}
    for mcs in (100, 50):
        per_seed = []
        for s in (42, 43, 44):
            def make_hdb(m):
                return lambda c, r, sd: HDBSCAN(
                    min_cluster_size=m, min_samples=5, metric="euclidean", cluster_selection_method="eom"
                ).fit(c.umap_by_seed[sd][r.index]).labels_

            out = run_standard_series(
                corpus, seed=s, cluster_fn=make_hdb(mcs), match_cfg=MatchConfig(),
                namespace=f"base-mcs{mcs}-s{s}", ecco_items=ecco_items,
            )
            sc = score_goal(out, corpus, labels, expectations)
            sc["llm_topic_calls"] = count_llm_analysis_calls(out.run_results)
            per_seed.append(sc)
        agg = summarize_three_seeds(f"flat-mcs{mcs}", per_seed)
        agg["llm_topic_calls_by_seed"] = [x["llm_topic_calls"] for x in per_seed]
        agg["llm_topic_calls_mean"] = round(sum(agg["llm_topic_calls_by_seed"]) / 3.0, 1)
        print(format_summary_line(agg), f"| llmCalls={agg['llm_topic_calls_mean']}", flush=True)
        out_map[f"flat-mcs{mcs}"] = agg
    return out_map


def main() -> int:
    """Run Wave 4 exact 3-seed validation and 4-way ablation study."""

    cfg_path = Path(sys.argv[1]) if len(sys.argv) > 1 else Path("/work/.cache/wave4_configs.json")
    cfg = json.loads(cfg_path.read_text(encoding="utf-8"))

    t0 = time.perf_counter()
    corpus = load_corpus(Path("/work/.cache/flat-corpus"))
    labels_dir = Path("/gt/sets/trend-labels-20261127")
    labels = parse_labels([
        json.loads(line)
        for line in (labels_dir / "labels.jsonl").read_text(encoding="utf-8").splitlines()
        if line.strip()
    ])
    expectations = load_expectations(labels_dir / "expectations.json")
    print(f"Loaded flat-corpus in {time.perf_counter() - t0:.1f}s", flush=True)

    # 1. Exact baselines
    baselines = run_baselines(corpus, labels, expectations)
    base_top20 = baselines["flat-mcs100"]["topics_last20_mean"]
    base_llm = baselines["flat-mcs100"]["llm_topic_calls_mean"]

    # 2. Exact full-matrix graph banks (ZERO candidate approximation, cached on disk for fast reuse!)
    print("\nBuilding/loading exact hybrid SNN graph bank (59 runs)...", flush=True)
    bank_hybrid = ExactGraphBank(
        corpus, k=20, lexical_weight=0.35, sim_min=0.35, graph_mode="snn", block_size=512,
        cache_dir=Path("/work/.cache/exact_flat_hybrid"),
    )
    print(f"Hybrid bank ready: {bank_hybrid.build_seconds}s ({round(bank_hybrid.build_seconds/59, 2)}s/run)", flush=True)

    print("Building/loading exact embeddings-only SNN graph bank (59 runs, for ablation)...", flush=True)
    bank_embonly = ExactGraphBank(
        corpus, k=20, lexical_weight=0.0, sim_min=0.35, graph_mode="snn", block_size=512,
        cache_dir=Path("/work/.cache/exact_flat_embonly"),
    )
    print(f"Emb-only bank ready: {bank_embonly.build_seconds}s ({round(bank_embonly.build_seconds/59, 2)}s/run)", flush=True)

    results = []
    # 3. Main winner candidates
    for cand in cfg["candidates"]:
        vc_kw = cand["vc_kwargs"]
        sm_cfg = SmartMatchConfig(**cand["smart_match"]) if cand.get("smart_match") else None
        agg = evaluate_config_3seeds(
            cand["name"],
            corpus,
            bank_hybrid,
            labels,
            expectations,
            lambda b, kw=vc_kw: (lambda c, r, s: valley_carve_cluster(b.graphs[r.index], b.feats[r.index], seed=s, **kw)),
            smart_match=sm_cfg,
        )
        print_goal_audit(agg, baseline_top20=base_top20)
        print(f"  LLM topic calls (59 runs): {agg['llm_topic_calls_mean']} {agg['llm_topic_calls_by_seed']} "
              f"({round(agg['llm_topic_calls_mean']/base_llm, 2)}x vs flat-mcs100={base_llm})", flush=True)
        results.append(agg)

    # 4. Ablations on the primary winner's parameters
    primary = cfg["candidates"][0]
    vc_kw = primary["vc_kwargs"]
    sm_primary = SmartMatchConfig(**primary["smart_match"])

    # Ablation A: Embeddings-only graph (lex_w = 0.0)
    ab_emb = evaluate_config_3seeds(
        "ABL-emb-only",
        corpus,
        bank_embonly,
        labels,
        expectations,
        lambda b, kw=vc_kw: (lambda c, r, s: valley_carve_cluster(b.graphs[r.index], b.feats[r.index], seed=s, **kw)),
        smart_match=sm_primary,
    )
    print(format_summary_line(ab_emb), f"| llmCalls={ab_emb['llm_topic_calls_mean']}", flush=True)

    # Ablation B: Coarse hybrid Louvain only (no density-valley carving, standard MATCH)
    ab_coarse = evaluate_config_3seeds(
        "ABL-coarse-only-stdM",
        corpus,
        bank_hybrid,
        labels,
        expectations,
        lambda b: (lambda c, r, s: coarse_only_cluster(
            b.graphs[r.index], b.feats[r.index], seed=s,
            coarse_res=vc_kw.get("coarse_res", 0.8), min_keep=vc_kw.get("min_coarse_keep", 80)
        )),
        smart_match=None,
    )
    print(format_summary_line(ab_coarse), f"| llmCalls={ab_coarse['llm_topic_calls_mean']}", flush=True)

    # Ablation C: Full valley carving + unmodified production MATCH
    ab_stdm = evaluate_config_3seeds(
        "ABL-vc-stdM",
        corpus,
        bank_hybrid,
        labels,
        expectations,
        lambda b, kw=vc_kw: (lambda c, r, s: valley_carve_cluster(b.graphs[r.index], b.feats[r.index], seed=s, **kw)),
        smart_match=None,
    )
    print(format_summary_line(ab_stdm), f"| llmCalls={ab_stdm['llm_topic_calls_mean']}", flush=True)

    out_dir = Path("/work/results")
    out_dir.mkdir(parents=True, exist_ok=True)
    payload = {
        "baselines": baselines,
        "candidates": results,
        "ablations": [ab_emb, ab_coarse, ab_stdm],
        "config": cfg,
    }
    (out_dir / "flat_exact_3seeds.json").write_text(json.dumps(payload, indent=2), encoding="utf-8")
    print(f"\nSaved /work/results/flat_exact_3seeds.json", flush=True)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
