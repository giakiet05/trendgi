"""Wave 1 fast multi-family screening on the 59-run flat-volume corpus (seed 42).

Compares three distinct unsupervised architectural families on identical 55-criteria scoring:
    - Family 1A: Direct Hybrid (Centered-1024D + TF-IDF) SNN/Mutual-kNN Graph + Numba Louvain (NO UMAP)
    - Family 1B: Direct Sparse Precomputed HDBSCAN on Hybrid kNN Graph (NO UMAP)
    - Family 3:  Two-Tier Option A (mcs=100 parents + carved tight hybrid sub-events)
"""

from __future__ import annotations

import json
import sys
import time
from pathlib import Path

import numba
import numpy as np
from hdbscan import HDBSCAN
from scipy import sparse

sys.path.insert(0, "/work/scripts")
sys.path.insert(0, "/gt")

from graph_clustering import (  # noqa: E402
    RunFeatures,
    community_cohesion,
    filter_and_merge_communities,
    graph_from_directed,
    louvain_communities,
)
from harness import (  # noqa: E402
    MatchConfig,
    format_summary_line,
    load_corpus,
    run_standard_series,
    score_goal,
    summarize_three_seeds,
)
from trend_scoring import load_expectations, parse_labels  # noqa: E402


@numba.njit(cache=False)
def _top_k_from_candidates(
    indptr: np.ndarray,
    cols: np.ndarray,
    emb_sim: np.ndarray,
    lex_sim: np.ndarray,
    k: int,
    lexical_weight: float,
    sim_min: float,
) -> tuple[np.ndarray, np.ndarray, np.ndarray]:
    """Select exact top-k edges per row from precomputed candidate pairs under a given lexical weight."""

    n = len(indptr) - 1
    ew = 1.0 - lexical_weight
    lw = lexical_weight
    out_rows = np.empty(n * k, dtype=np.int32)
    out_cols = np.empty(n * k, dtype=np.int32)
    out_vals = np.empty(n * k, dtype=np.float32)
    cnt = 0

    for u in range(n):
        s, e = indptr[u], indptr[u + 1]
        m = e - s
        if m == 0:
            continue
        scores = np.empty(m, dtype=np.float32)
        for j in range(m):
            scores[j] = ew * emb_sim[s + j] + lw * lex_sim[s + j]
        # Partial selection sort for top-k (m <= 115 so simple argsort is tiny & fast).
        order = np.argsort(-scores)
        take = k if m > k else m
        for j in range(take):
            idx = order[j]
            val = scores[idx]
            if val < sim_min:
                break
            out_rows[cnt] = u
            out_cols[cnt] = cols[s + idx]
            out_vals[cnt] = val
            cnt += 1

    return out_rows[:cnt], out_cols[:cnt], out_vals[:cnt]


class CandidateStore:
    """Fast access to precomputed candidate pairs, centered embeddings, and TF-IDF per run."""

    def __init__(self, corpus, cand_dir: Path) -> None:
        """Load lightweight candidate `.npz` arrays for all 59 runs."""

        self.corpus = corpus
        self.runs_data = []
        for idx in range(len(corpus.runs)):
            z = np.load(cand_dir / f"run_{idx:02d}.npz")
            tfidf = sparse.csr_matrix(
                (z["tfidf_data"], z["tfidf_indices"], z["tfidf_indptr"]),
                shape=tuple(int(x) for x in z["tfidf_shape"]),
            )
            self.runs_data.append({
                "n": int(z["n"]),
                "indptr": z["indptr"],
                "cols": z["cols"],
                "emb_sim": z["emb_sim"].astype(np.float32),
                "lex_sim": z["lex_sim"].astype(np.float32),
                "tfidf": tfidf,
            })

    def features(self, run_idx: int) -> RunFeatures:
        """Compute window-centered unit embeddings on the fly and pair with stored TF-IDF."""

        kept = list(self.corpus.runs[run_idx].kept_indices)
        emb = self.corpus.embeddings[kept]
        norms = np.linalg.norm(emb, axis=1, keepdims=True)
        raw = np.divide(emb, norms, out=np.zeros_like(emb), where=norms > 0)
        c = raw - raw.mean(axis=0, keepdims=True)
        cn = np.linalg.norm(c, axis=1, keepdims=True)
        emb_c = np.divide(c, cn, out=np.zeros_like(c), where=cn > 0).astype(np.float32)
        return RunFeatures(emb_centered=emb_c, tfidf=self.runs_data[run_idx]["tfidf"])

    def graph(
        self,
        run_idx: int,
        *,
        k: int = 20,
        lexical_weight: float = 0.35,
        sim_min: float = 0.35,
        graph_mode: str = "snn",
        snn_power: float = 1.0,
    ) -> sparse.csr_matrix:
        """Build weighted symmetric sparse graph for one run in ~15ms."""

        d = self.runs_data[run_idx]
        n = d["n"]
        rows, cols, vals = _top_k_from_candidates(
            d["indptr"], d["cols"], d["emb_sim"], d["lex_sim"], k, float(lexical_weight), float(sim_min)
        )
        directed = sparse.csr_matrix((vals, (rows, cols)), shape=(n, n), dtype=np.float32)
        return graph_from_directed(directed, k=k, graph_mode=graph_mode, snn_power=snn_power)


def two_tier_fast(
    store: CandidateStore,
    base_labels: np.ndarray,
    run_idx: int,
    seed: int,
    *,
    lexical_weight: float = 0.35,
    sim_min: float = 0.38,
    resolution: float = 1.5,
    min_sub_size: int = 15,
    max_sub_share: float = 0.60,
    min_sub_cohesion: float = 0.72,
    max_parent_cos: float = 0.60,
    include_outliers: bool = True,
) -> np.ndarray:
    """Fast two-tier parent + carved sub-event extraction using induced subgraphs from `CandidateStore`."""

    feats = store.features(run_idx)
    full_adj = store.graph(run_idx, k=20, lexical_weight=lexical_weight, sim_min=sim_min, graph_mode="snn")
    labels = np.asarray(base_labels, dtype=int).copy()
    next_label = int(labels.max(initial=-1)) + 1

    unique_parents = sorted({int(x) for x in labels if x >= 0})
    pools = [(pid, np.flatnonzero(labels == pid)) for pid in unique_parents]
    if include_outliers:
        pools.append((-1, np.flatnonzero(labels < 0)))

    for parent_id, pool_idx in pools:
        if len(pool_idx) < min_sub_size * 2:
            continue
        sub_adj = full_adj[pool_idx][:, pool_idx].tocsr()
        sub_comms = louvain_communities(sub_adj, resolution=resolution, seed=seed)
        by_sub: dict[int, list[int]] = {}
        for pos, sc in enumerate(sub_comms):
            by_sub.setdefault(int(sc), []).append(pos)
        pool_set = set(range(len(pool_idx)))
        for _sc, local_members in sorted(by_sub.items(), key=lambda kv: -len(kv[1])):
            sz = len(local_members)
            if sz < min_sub_size:
                continue
            if parent_id >= 0 and sz / len(pool_idx) > max_sub_share:
                continue
            global_arr = pool_idx[np.asarray(local_members, dtype=np.int32)]
            coh, sub_cent = community_cohesion(feats.emb_centered, global_arr)
            if coh < min_sub_cohesion:
                continue
            if parent_id >= 0:
                rem_local = np.asarray(sorted(pool_set - set(local_members)), dtype=np.int32)
                if len(rem_local) < min_sub_size:
                    continue
                _, rem_cent = community_cohesion(feats.emb_centered, pool_idx[rem_local])
                if float(np.dot(sub_cent, rem_cent)) > max_parent_cos:
                    continue
            labels[global_arr] = next_label
            next_label += 1
    return labels


def _to_dist(adj: sparse.csr_matrix) -> sparse.csr_matrix:
    """Convert affinity matrix in (0, 1] to distance CSR matrix."""

    d = adj.copy().astype(np.float64)
    d.data = np.clip(1.0 - d.data, 1e-4, 1.0)
    return d


def main() -> int:
    """Run Wave 1 multi-family screening on seed 42."""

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
        # Family 1A: Hybrid SNN + Louvain (NO UMAP)
        ("1A-cen-g0.5", lambda c, r, s: filter_and_merge_communities(
            louvain_communities(store.graph(r.index, k=20, lexical_weight=0.0, sim_min=0.40, graph_mode="snn"), resolution=0.5, seed=s),
            store.features(r.index), min_size_small=15, min_size_large=80, min_small_cohesion=0.68,
        )),
        ("1A-cen-g1.0", lambda c, r, s: filter_and_merge_communities(
            louvain_communities(store.graph(r.index, k=20, lexical_weight=0.0, sim_min=0.40, graph_mode="snn"), resolution=1.0, seed=s),
            store.features(r.index), min_size_small=15, min_size_large=80, min_small_cohesion=0.68,
        )),
        ("1A-hyb35-snn-g0.5", lambda c, r, s: filter_and_merge_communities(
            louvain_communities(store.graph(r.index, k=20, lexical_weight=0.35, sim_min=0.35, graph_mode="snn"), resolution=0.5, seed=s),
            store.features(r.index), min_size_small=15, min_size_large=80, min_small_cohesion=0.68,
        )),
        ("1A-hyb35-snn-g1.0", lambda c, r, s: filter_and_merge_communities(
            louvain_communities(store.graph(r.index, k=20, lexical_weight=0.35, sim_min=0.35, graph_mode="snn"), resolution=1.0, seed=s),
            store.features(r.index), min_size_small=15, min_size_large=80, min_small_cohesion=0.68,
        )),
        ("1A-hyb35-snn-g1.5", lambda c, r, s: filter_and_merge_communities(
            louvain_communities(store.graph(r.index, k=20, lexical_weight=0.35, sim_min=0.35, graph_mode="snn"), resolution=1.5, seed=s),
            store.features(r.index), min_size_small=15, min_size_large=80, min_small_cohesion=0.68,
        )),
        ("1A-hyb35-snn-g1.5-mrg", lambda c, r, s: filter_and_merge_communities(
            louvain_communities(store.graph(r.index, k=20, lexical_weight=0.35, sim_min=0.35, graph_mode="snn"), resolution=1.5, seed=s),
            store.features(r.index), min_size_small=15, min_size_large=80, min_small_cohesion=0.68,
            merge_emb_cos=0.72, merge_lex_cos=0.20,
        )),
        ("1A-hyb35-snn-g2.5-mrg", lambda c, r, s: filter_and_merge_communities(
            louvain_communities(store.graph(r.index, k=20, lexical_weight=0.35, sim_min=0.35, graph_mode="snn"), resolution=2.5, seed=s),
            store.features(r.index), min_size_small=15, min_size_large=80, min_small_cohesion=0.68,
            merge_emb_cos=0.72, merge_lex_cos=0.20,
        )),
        ("1A-hyb35-msnn-g1.0", lambda c, r, s: filter_and_merge_communities(
            louvain_communities(store.graph(r.index, k=20, lexical_weight=0.35, sim_min=0.35, graph_mode="mutual_snn"), resolution=1.0, seed=s),
            store.features(r.index), min_size_small=15, min_size_large=80, min_small_cohesion=0.68,
        )),
        ("1A-hyb45-snn-g1.0", lambda c, r, s: filter_and_merge_communities(
            louvain_communities(store.graph(r.index, k=20, lexical_weight=0.45, sim_min=0.30, graph_mode="snn"), resolution=1.0, seed=s),
            store.features(r.index), min_size_small=15, min_size_large=80, min_small_cohesion=0.68,
        )),
        # Family 1B: Direct Sparse Precomputed HDBSCAN (NO UMAP)
        ("1B-shdb-eom-m25", lambda c, r, s: filter_and_merge_communities(
            HDBSCAN(min_cluster_size=25, min_samples=5, metric="precomputed", cluster_selection_method="eom").fit_predict(
                _to_dist(store.graph(r.index, k=30, lexical_weight=0.35, sim_min=0.25, graph_mode="symmetric"))
            ),
            store.features(r.index), min_size_small=20, min_size_large=80, min_small_cohesion=0.68,
        )),
        ("1B-shdb-leaf-m20-mrg", lambda c, r, s: filter_and_merge_communities(
            HDBSCAN(min_cluster_size=20, min_samples=5, metric="precomputed", cluster_selection_method="leaf").fit_predict(
                _to_dist(store.graph(r.index, k=30, lexical_weight=0.35, sim_min=0.25, graph_mode="symmetric"))
            ),
            store.features(r.index), min_size_small=20, min_size_large=80, min_small_cohesion=0.68,
            merge_emb_cos=0.72, merge_lex_cos=0.20,
        )),
        # Family 3: Two-Tier Option A (mcs=100 parents + carved tight hybrid sub-events)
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
            namespace=f"w1-{name}",
            ecco_items=ecco_items,
        )
        sc = score_goal(out, corpus, labels, expectations)
        agg = summarize_three_seeds(name, [sc])
        print(format_summary_line(agg), flush=True)
        sm = " ".join(f"{k[:4]}:{v['cov']:.2f}/{v['pur']:.2f}" for k, v in sc["small_labels"].items())
        lg_miss = [f"{k}:{v['missed']}" for k, v in sc["large_labels"].items() if v["missed"]]
        print(f"    SMALL: {sm}", flush=True)
        print(f"    LARGE_MISS: {lg_miss} | ECCO_TOPIC: {sc['ecco_topic_trace']}", flush=True)
        all_results.append(agg)

    Path("/work/.cache/wave1_results.json").write_text(json.dumps(all_results, indent=2), encoding="utf-8")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
