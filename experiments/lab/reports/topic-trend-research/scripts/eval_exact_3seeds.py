"""Exact full-matrix 3-seed (42, 43, 44) x 59-run evaluator (ZERO candidate-cache approximation).

Computes exact `build_run_features` + `build_hybrid_knn_graph` once per run (deterministic, seed-independent)
and runs clustering + matching + exact `EVALUATE_TRENDS` across all 3 seeds on either `flat-corpus` or
`full-corpus`, saving official JSON reports for reproducibility.
"""

from __future__ import annotations

import json
import sys
import time
from dataclasses import asdict
from pathlib import Path
from typing import Callable

import numpy as np

sys.path.insert(0, "/work/scripts")
sys.path.insert(0, "/gt")

from divisive_hybrid import valley_carve_cluster  # noqa: E402
from graph_clustering import RunFeatures, build_hybrid_knn_graph, build_run_features  # noqa: E402
from harness import (  # noqa: E402
    FlatCorpus,
    MatchConfig,
    format_summary_line,
    load_corpus,
    run_standard_series,
    score_goal,
    summarize_three_seeds,
)
from match_variants import SmartMatchConfig, run_smart_series  # noqa: E402
from trend_scoring import load_expectations, parse_labels  # noqa: E402


def count_llm_analysis_calls(run_results: list, jaccard_threshold: float = 0.7) -> int:
    """Count exact `ANALYZE_TOPICS` LLM calls across a series using production Jaccard re-analysis logic."""

    last_analyzed: dict[str, set[str]] = {}
    calls = 0
    for rr in run_results:
        by_topic: dict[str, set[str]] = {}
        for iid, tid in rr.topic_of.items():
            by_topic.setdefault(tid, set()).add(iid)
        for tid, members in by_topic.items():
            prev = last_analyzed.get(tid)
            if prev is None:
                calls += 1
                last_analyzed[tid] = members
            else:
                union = prev | members
                jacc = len(prev & members) / len(union) if union else 1.0
                if jacc < jaccard_threshold:
                    calls += 1
                    last_analyzed[tid] = members
    return calls


class ExactGraphBank:
    """Precomputes and caches exact deterministic `RunFeatures` and hybrid SNN graphs across all 59 runs."""

    def __init__(
        self,
        corpus: FlatCorpus,
        *,
        k: int = 20,
        lexical_weight: float = 0.35,
        sim_min: float = 0.35,
        graph_mode: str = "snn",
        block_size: int = 512,
        cache_dir: Path | None = None,
    ) -> None:
        from scipy import sparse

        self.corpus = corpus
        self.k = k
        self.lexical_weight = lexical_weight
        self.sim_min = sim_min
        self.graph_mode = graph_mode
        self.block_size = block_size
        self.feats: list[RunFeatures] = []
        self.graphs: list = []

        t0 = time.perf_counter()
        if cache_dir is not None and (cache_dir / "meta.json").exists():
            meta = json.loads((cache_dir / "meta.json").read_text(encoding="utf-8"))
            if (
                meta.get("n_runs") == len(corpus.runs)
                and meta.get("k") == k
                and meta.get("lexical_weight") == lexical_weight
                and meta.get("sim_min") == sim_min
                and meta.get("graph_mode") == graph_mode
            ):
                for idx in range(len(corpus.runs)):
                    z = np.load(cache_dir / f"run_{idx:02d}.npz")
                    tfidf = sparse.csr_matrix(
                        (z["t_data"], z["t_indices"], z["t_indptr"]),
                        shape=tuple(int(x) for x in z["t_shape"]),
                    )
                    adj = sparse.csr_matrix(
                        (z["a_data"], z["a_indices"], z["a_indptr"]),
                        shape=tuple(int(x) for x in z["a_shape"]),
                    )
                    self.feats.append(RunFeatures(emb_centered=z["emb_c"], tfidf=tfidf))
                    self.graphs.append(adj)
                self.build_seconds = float(meta.get("build_seconds", round(time.perf_counter() - t0, 2)))
                return

        if cache_dir is not None:
            cache_dir.mkdir(parents=True, exist_ok=True)
        for idx, r in enumerate(corpus.runs):
            kept = list(r.kept_indices)
            emb = corpus.embeddings[kept]
            texts = [corpus.docs[i].analysis_text for i in kept]
            kw = [corpus.docs[i].keyword_tokens for i in kept]
            f = build_run_features(emb, texts, kw)
            adj = build_hybrid_knn_graph(
                f,
                k=k,
                lexical_weight=lexical_weight,
                sim_min=sim_min,
                graph_mode=graph_mode,
                block_size=block_size,
            )
            self.feats.append(f)
            self.graphs.append(adj)
            if cache_dir is not None:
                np.savez(
                    cache_dir / f"run_{idx:02d}.npz",
                    emb_c=f.emb_centered,
                    t_data=f.tfidf.data,
                    t_indices=f.tfidf.indices,
                    t_indptr=f.tfidf.indptr,
                    t_shape=np.array(f.tfidf.shape, dtype=np.int32),
                    a_data=adj.data,
                    a_indices=adj.indices,
                    a_indptr=adj.indptr,
                    a_shape=np.array(adj.shape, dtype=np.int32),
                )
        self.build_seconds = round(time.perf_counter() - t0, 2)
        if cache_dir is not None:
            (cache_dir / "meta.json").write_text(
                json.dumps({
                    "n_runs": len(corpus.runs),
                    "k": k,
                    "lexical_weight": lexical_weight,
                    "sim_min": sim_min,
                    "graph_mode": graph_mode,
                    "build_seconds": self.build_seconds,
                }, indent=2),
                encoding="utf-8",
            )


def evaluate_config_3seeds(
    name: str,
    corpus: FlatCorpus,
    bank: ExactGraphBank,
    labels: dict,
    expectations: dict,
    cluster_fn_factory: Callable[[ExactGraphBank], Callable],
    *,
    smart_match: SmartMatchConfig | None = None,
    std_match: MatchConfig = MatchConfig(),
    seeds: tuple[int, ...] = (42, 43, 44),
) -> dict:
    """Run one configuration on all specified seeds using exact full-matrix graphs and return 3-seed summary."""

    ecco_items = frozenset(iid for iid, row in labels.items() if row.label == "ecco" and not row.unsure)
    fn = cluster_fn_factory(bank)
    per_seed = []
    for seed in seeds:
        if smart_match is None:
            out = run_standard_series(
                corpus,
                seed=seed,
                cluster_fn=fn,
                match_cfg=std_match,
                namespace=f"ex-{name}-s{seed}",
                ecco_items=ecco_items,
            )
        else:
            out = run_smart_series(
                corpus,
                seed=seed,
                cluster_fn=fn,
                match_cfg=smart_match,
                namespace=f"ex-{name}-s{seed}",
                ecco_items=ecco_items,
            )
        sc = score_goal(out, corpus, labels, expectations)
        sc["llm_topic_calls"] = count_llm_analysis_calls(out.run_results)
        per_seed.append(sc)
    agg = summarize_three_seeds(name, per_seed)
    agg["llm_topic_calls_by_seed"] = [s["llm_topic_calls"] for s in per_seed]
    agg["llm_topic_calls_mean"] = round(sum(agg["llm_topic_calls_by_seed"]) / len(per_seed), 1)
    agg["graph_build_seconds_total_59runs"] = bank.build_seconds
    agg["graph_build_seconds_per_run"] = round(bank.build_seconds / len(corpus.runs), 2)
    return agg


def print_goal_audit(agg: dict, baseline_top20: float = 22.6) -> None:
    """Print full Goal acceptance criteria pass/fail table for a 3-seed exact result."""

    print(f"\n================ GOAL AUDIT: {agg['name']} ================")
    print(format_summary_line(agg))
    checks = [
        ("1. % met >= 76.0% (stretch >= 82%)", agg["percent_mean"] >= 76.0, f"{agg['percent_mean']}% {agg['percent_by_seed']}"),
        ("2. all_met >= 7/14 (stretch >= 9)", agg["all_met_mean"] >= 7.0, f"{agg['all_met_mean']} {agg['all_met_by_seed']}"),
        ("4. FP mean <= 5.7 & max <= 7", agg["fp_mean"] <= 5.7 and max(agg["fp_by_seed"]) <= 7, f"{agg['fp_mean']} {agg['fp_by_seed']}"),
        ("5. ARI mean >= 0.68", agg["ari_mean"] >= 0.68, f"{agg['ari_mean']} {agg['ari_by_seed']}"),
        ("6. ECCO pur>=0.60, cov>=0.60, frag<=1, delay<=22h",
         all(
             s["small_labels"]["ecco"]["pur"] >= 0.60
             and s["small_labels"]["ecco"]["cov"] >= 0.60
             and s["small_labels"]["ecco"]["frag"] <= 1
             and s["ecco_true_delay_hours"] is not None
             and s["ecco_true_delay_hours"] <= 22.0
             for s in agg["per_seed"]
         ),
         f"pur={agg['ecco_pur_by_seed']} delay={agg['ecco_true_delay_by_seed']}"),
        ("7. Small purity >= 4/7 mean", agg["small_purity_mean"] >= 4.0, f"{agg['small_purity_mean']}/7 {agg['small_purity_by_seed']}"),
        ("10. Active topics/run <= 1.8x (40.7)", agg["topics_last20_mean"] <= baseline_top20 * 1.8, f"{agg['topics_last20_mean']}"),
    ]
    for label, ok, val in checks:
        tag = "PASS" if ok else "FAIL"
        print(f"  [{tag}] {label:<50} -> {val}")

    # Check 3: Large label non-regression on coverage/purity/fragments across all seeds.
    print("  Per-label 3-seed breakdown:")
    for lbl in (
        "bigbang", "organ_donation", "olympia", "iphone_duo", "halloween", "france_unrest", "california_fitness",
        "ecco", "laos_na_visit", "a2_prison_escape", "binance_hack", "shark_binh_trial", "us_midterms", "quan_nha_haha",
    ):
        bucket = "large_labels" if lbl in agg["per_seed"][0]["large_labels"] else "small_labels"
        covs = [round(s[bucket][lbl]["cov"], 3) for s in agg["per_seed"]]
        purs = [round(s[bucket][lbl]["pur"], 3) for s in agg["per_seed"]]
        frags = [s[bucket][lbl]["frag"] for s in agg["per_seed"]]
        misses = [s[bucket][lbl]["missed"] for s in agg["per_seed"]]
        print(f"    {lbl:<18} cov={covs} pur={purs} frag={frags} miss={misses}")
    for s in agg["per_seed"]:
        print(f"  s{s['seed']} ECCO_TOPIC: {s['ecco_topic_trace']}")
        print(f"  s{s['seed']} LEARJET:    {s['learjet']['trends']} pur={s['learjet']['purity']} orph={s['orphan_trend_runs']}")
