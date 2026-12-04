"""Wave 2 screening: Resolution-free CPM + Agglomerative Merge, Divisive Hybrid, Sparse HDBSCAN, and Two-Tier.

Runs full 59-run flat-volume evaluation on seed 42 (exact pipeline matching + trend detection + 55 checks).
"""

from __future__ import annotations

import json
import sys
import time
from pathlib import Path

import numpy as np
from hdbscan import HDBSCAN
from scipy import sparse

sys.path.insert(0, "/work/scripts")
sys.path.insert(0, "/gt")

from divisive_hybrid import (  # noqa: E402
    agglomerative_merge,
    cpm_agglom_cluster,
    divisive_hybrid_cluster,
)
from graph_clustering import (  # noqa: E402
    community_cohesion,
    filter_and_merge_communities,
)
from harness import (  # noqa: E402
    MatchConfig,
    format_summary_line,
    load_corpus,
    run_standard_series,
    score_goal,
    summarize_three_seeds,
)
from screen_wave1 import CandidateStore, two_tier_fast  # noqa: E402
from trend_scoring import load_expectations, parse_labels  # noqa: E402


def _sparse_hdbscan_dist(adj: sparse.csr_matrix, min_samples: int = 5) -> sparse.csr_matrix:
    """Build valid precomputed CSR distance matrix for HDBSCAN, guaranteeing >= min_samples edges per row."""

    d = adj.copy().astype(np.float64)
    d.data = np.clip(1.0 - d.data, 1e-4, 1.0)
    return d


def sparse_hdbscan_with_agglom(
    store: CandidateStore,
    run_idx: int,
    *,
    k: int = 25,
    lexical_weight: float = 0.35,
    min_cluster_size: int = 20,
    min_samples: int = 5,
    selection_method: str = "eom",
    merge_emb_cos: float | None = None,
    merge_lex_cos: float = 0.30,
    min_small_cohesion: float = 0.68,
) -> np.ndarray:
    """Run HDBSCAN directly on sparse hybrid kNN distance graph (sim_min=-1 so every point has >= k edges)."""

    feats = store.features(run_idx)
    # Keep all available candidates (sim_min=-1.0) so HDBSCAN sparse distance matrix has >= min_samples neighbors.
    adj = store.graph(run_idx, k=k, lexical_weight=lexical_weight, sim_min=-1.0, graph_mode="symmetric")
    dist = _sparse_hdbscan_dist(adj, min_samples=min_samples)
    # Filter isolated nodes (< min_samples) if any exist in candidate cache.
    deg = np.diff(dist.indptr)
    valid = np.flatnonzero(deg >= min_samples)
    n = adj.shape[0]
    raw = np.full(n, -1, dtype=int)
    if len(valid) >= min_cluster_size * 2:
        sub_dist = dist[valid][:, valid].tocsr()
        sub_deg = np.diff(sub_dist.indptr)
        if int(sub_deg.min()) < min_samples:
            # Drop iteratively once if removing isolated nodes lowered someone's degree.
            valid2 = valid[sub_deg >= min_samples]
            sub_dist = dist[valid2][:, valid2].tocsr()
            valid = valid2
        if len(valid) >= min_cluster_size * 2 and int(np.diff(sub_dist.indptr).min()) >= min_samples:
            model = HDBSCAN(
                min_cluster_size=min_cluster_size,
                min_samples=min_samples,
                metric="precomputed",
                cluster_selection_method=selection_method,
            )
            raw[valid] = model.fit_predict(sub_dist)

    if merge_emb_cos is None:
        return filter_and_merge_communities(
            raw, feats, min_size_small=min_cluster_size, min_size_large=80, min_small_cohesion=min_small_cohesion
        )

    by_c: dict[int, list[int]] = {}
    for idx, lbl in enumerate(raw):
        if lbl >= 0:
            by_c.setdefault(int(lbl), []).append(idx)
    groups = [np.asarray(idxs, dtype=np.int32) for idxs in by_c.values()]
    merged = agglomerative_merge(groups, feats, merge_emb_cos=merge_emb_cos, merge_lex_cos=merge_lex_cos)
    labels = np.full(n, -1, dtype=int)
    nid = 0
    for grp in merged:
        if len(grp) < min_cluster_size:
            continue
        coh, _ = community_cohesion(feats.emb_centered, grp)
        if len(grp) < 80 and coh < min_small_cohesion:
            continue
        labels[grp] = nid
        nid += 1
    return labels


def main() -> int:
    """Run Wave 2 screening on seed 42."""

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

    base_mcs100_s42 = [
        HDBSCAN(min_cluster_size=100, min_samples=5, metric="euclidean", cluster_selection_method="eom").fit(
            corpus.umap_by_seed[42][r.index]
        ).labels_
        for r in corpus.runs
    ]
    print(f"Loaded store + baseline mcs100 in {time.perf_counter() - t0:.1f}s", flush=True)

    configs = [
        # Family 1C: Resolution-Free CPM + Exact Agglomerative Merge (NO UMAP!)
        ("1C-cpm0.02-snn-mrg", lambda c, r, s: cpm_agglom_cluster(
            store.graph(r.index, k=20, lexical_weight=0.35, sim_min=0.35, graph_mode="snn"),
            store.features(r.index), gamma_cpm=0.02, seed=s,
            min_micro_size=10, merge_emb_cos=0.68, merge_lex_cos=0.28,
            min_size_small=15, min_size_large=80, min_small_cohesion=0.68,
            reassign_small_micros=False,
        )),
        ("1C-cpm0.04-snn-mrg", lambda c, r, s: cpm_agglom_cluster(
            store.graph(r.index, k=20, lexical_weight=0.35, sim_min=0.35, graph_mode="snn"),
            store.features(r.index), gamma_cpm=0.04, seed=s,
            min_micro_size=10, merge_emb_cos=0.68, merge_lex_cos=0.28,
            min_size_small=15, min_size_large=80, min_small_cohesion=0.68,
            reassign_small_micros=False,
        )),
        ("1C-cpm0.06-snn-mrg", lambda c, r, s: cpm_agglom_cluster(
            store.graph(r.index, k=20, lexical_weight=0.35, sim_min=0.35, graph_mode="snn"),
            store.features(r.index), gamma_cpm=0.06, seed=s,
            min_micro_size=10, merge_emb_cos=0.65, merge_lex_cos=0.28,
            min_size_small=15, min_size_large=80, min_small_cohesion=0.68,
            reassign_small_micros=True, reassign_min_cos=0.68,
        )),
        ("1C-cpm0.04-msnn-mrg", lambda c, r, s: cpm_agglom_cluster(
            store.graph(r.index, k=20, lexical_weight=0.35, sim_min=0.35, graph_mode="mutual_snn"),
            store.features(r.index), gamma_cpm=0.04, seed=s,
            min_micro_size=10, merge_emb_cos=0.65, merge_lex_cos=0.25,
            min_size_small=15, min_size_large=80, min_small_cohesion=0.68,
            reassign_small_micros=True, reassign_min_cos=0.68,
        )),
        # Family 2/3 Hybrid: Top-Down Divisive Hybrid (Coarse g=0.5 -> Local CPM + Agglom -> Carve Tight Sub-Events)
        ("2D-div-cpm0.04-c70", lambda c, r, s: divisive_hybrid_cluster(
            store.graph(r.index, k=20, lexical_weight=0.35, sim_min=0.35, graph_mode="snn"),
            store.features(r.index), seed=s, coarse_gamma=0.5, sub_gamma_cpm=0.04,
            merge_emb_cos=0.65, merge_lex_cos=0.25, min_sub_size=15, min_sub_cohesion=0.70,
        )),
        ("2D-div-cpm0.06-c68", lambda c, r, s: divisive_hybrid_cluster(
            store.graph(r.index, k=20, lexical_weight=0.35, sim_min=0.35, graph_mode="snn"),
            store.features(r.index), seed=s, coarse_gamma=0.5, sub_gamma_cpm=0.06,
            merge_emb_cos=0.65, merge_lex_cos=0.25, min_sub_size=15, min_sub_cohesion=0.68,
        )),
        ("2D-div-msnn-c68", lambda c, r, s: divisive_hybrid_cluster(
            store.graph(r.index, k=20, lexical_weight=0.35, sim_min=0.35, graph_mode="mutual_snn"),
            store.features(r.index), seed=s, coarse_gamma=0.5, sub_gamma_cpm=0.04,
            merge_emb_cos=0.65, merge_lex_cos=0.25, min_sub_size=15, min_sub_cohesion=0.68,
        )),
        # Family 1B: Sparse Precomputed HDBSCAN (NO UMAP!)
        ("1B-shdb-eom-m25", lambda c, r, s: sparse_hdbscan_with_agglom(
            store, r.index, k=25, lexical_weight=0.35, min_cluster_size=25, selection_method="eom",
        )),
        ("1B-shdb-leaf-m20-mrg", lambda c, r, s: sparse_hdbscan_with_agglom(
            store, r.index, k=25, lexical_weight=0.35, min_cluster_size=20, selection_method="leaf",
            merge_emb_cos=0.65, merge_lex_cos=0.25,
        )),
        # Family 3: Two-Tier Option A on baseline mcs=100 UMAP+HDBSCAN parents
        ("3-twotier-c72", lambda c, r, s: two_tier_fast(
            store, base_mcs100_s42[r.index], r.index, s, min_sub_size=15, min_sub_cohesion=0.72, max_parent_cos=0.60,
        )),
        ("3-twotier-c68", lambda c, r, s: two_tier_fast(
            store, base_mcs100_s42[r.index], r.index, s, min_sub_size=15, min_sub_cohesion=0.68, max_parent_cos=0.65,
        )),
    ]

    all_results = []
    for name, fn in configs:
        out = run_standard_series(
            corpus,
            seed=42,
            cluster_fn=fn,
            match_cfg=MatchConfig(),
            namespace=f"w2-{name}",
            ecco_items=ecco_items,
        )
        sc = score_goal(out, corpus, labels, expectations)
        agg = summarize_three_seeds(name, [sc])
        print(format_summary_line(agg), flush=True)
        sm = " ".join(f"{k[:4]}:{v['cov']:.2f}/{v['pur']:.2f}" for k, v in sc["small_labels"].items())
        lg_miss = [f"{k}:{v['missed']}" for k, v in sc["large_labels"].items() if v["missed"]]
        print(f"    SMALL: {sm}", flush=True)
        print(f"    LARGE_MISS: {lg_miss} | ECCO_CLUST: {sc['ecco_cluster_trace']} | ECCO_TOPIC: {sc['ecco_topic_trace']}", flush=True)
        all_results.append(agg)

    Path("/work/.cache/wave2_results.json").write_text(json.dumps(all_results, indent=2), encoding="utf-8")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
