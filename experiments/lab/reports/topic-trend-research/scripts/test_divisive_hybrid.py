"""Unit tests for `divisive_hybrid.py`: CPM Louvain, iterative centroid-recomputing merge, divisive split."""

from __future__ import annotations

import sys

import numpy as np
from scipy import sparse

sys.path.insert(0, "/work/scripts")
from divisive_hybrid import (  # noqa: E402
    agglomerative_merge,
    conductance_agglomerative_merge,
    cpm_communities,
    cpm_conductance_cluster,
    divisive_hybrid_cluster,
    valley_carve_cluster,
)
from graph_clustering import build_hybrid_knn_graph, build_run_features  # noqa: E402


def test_cpm_resolves_small_clique_inside_huge_graph() -> None:
    """CPM resolves a 20-node tight clique even inside a 1000-node graph (zero resolution limit)."""

    n = 1000
    rows, cols, vals = [], [], []
    # Small 20-node clique (nodes 0..19)
    for i in range(20):
        for j in range(i + 1, 20):
            rows.extend([i, j])
            cols.extend([j, i])
            vals.extend([0.8, 0.8])
    # Diffuse 100-node neighbor container (nodes 20..119) with 2 weak bridge edges to small clique
    rng = np.random.default_rng(1)
    for i in range(20, 120):
        nbrs = rng.choice(range(20, 120), size=10, replace=False)
        for j in nbrs:
            if i != j:
                rows.extend([i, j])
                cols.extend([j, i])
                vals.extend([0.5, 0.5])
    for u, v in [(0, 20), (1, 21)]:
        rows.extend([u, v])
        cols.extend([v, u])
        vals.extend([0.2, 0.2])
    # 880 other background nodes
    for i in range(120, n):
        j = 120 + (i - 120 + 1) % (n - 120)
        rows.extend([i, j])
        cols.extend([j, i])
        vals.extend([0.5, 0.5])

    adj = sparse.csr_matrix((vals, (rows, cols)), shape=(n, n), dtype=np.float32)
    adj = (adj + adj.T) * 0.5
    comm = cpm_communities(adj, gamma_cpm=0.05, seed=42)
    assert len(set(comm[:20])) == 1
    assert comm[0] not in set(comm[20:120])


def test_agglomerative_merge_unifies_same_story_without_chaining() -> None:
    """Iterative centroid-recomputing merge joins two halves of a story while keeping a lexically distinct event apart."""

    rng = np.random.default_rng(3)
    d = 32
    c_a = np.zeros(d, dtype=np.float32)
    c_a[0] = 1.0
    c_b = np.zeros(d, dtype=np.float32)
    c_b[0] = 0.75
    c_b[1] = 0.66
    c_other = np.zeros(d, dtype=np.float32)
    c_other[2] = 1.0

    emb = np.vstack([
        c_a + 0.05 * rng.normal(size=(25, d)),
        c_a + 0.05 * rng.normal(size=(25, d)),
        c_b + 0.05 * rng.normal(size=(25, d)),
        c_other + 0.05 * rng.normal(size=(40, d)),
    ]).astype(np.float32)
    texts = (
        ["bigbang gdragon concert show"] * 25
        + ["bigbang gdragon ticket stage"] * 25
        + ["ecco factory closure worker"] * 25
        + ["weather forecast rain storm"] * 40
    )
    feats = build_run_features(emb, texts, [None] * len(texts), max_df=0.7)
    groups = [
        np.arange(0, 25, dtype=np.int32),
        np.arange(25, 50, dtype=np.int32),
        np.arange(50, 75, dtype=np.int32),
        np.arange(75, 115, dtype=np.int32),
    ]
    merged = agglomerative_merge(groups, feats, merge_emb_cos=0.60, merge_lex_cos=0.25)
    sizes = sorted(len(g) for g in merged)
    assert sizes == [25, 40, 50]


def test_conductance_merge_joins_dense_bridge_but_blocks_density_valley() -> None:
    """Conductance merge joins two halves bridged by dense SNN edges, but refuses a valley-separated cluster."""

    rng = np.random.default_rng(7)
    d = 32
    c_main = np.zeros(d, dtype=np.float32)
    c_main[0] = 1.0
    # Event C has HIGH embedding similarity (~0.85) with main (simulating Binance vs general crypto),
    # yet sits across a density valley in the graph!
    c_valley = np.zeros(d, dtype=np.float32)
    c_valley[0] = 0.85
    c_valley[1] = 0.52

    emb = np.vstack([
        c_main + 0.05 * rng.normal(size=(25, d)),
        c_main + 0.05 * rng.normal(size=(25, d)),
        c_valley + 0.05 * rng.normal(size=(25, d)),
        -c_main + 0.05 * rng.normal(size=(25, d)),
    ]).astype(np.float32)
    texts = (
        ["crypto exchange market btc"] * 25
        + ["crypto exchange trading btc"] * 25
        + ["crypto exchange binance hack"] * 25
        + ["weather storm typhoon rain"] * 25
    )
    feats = build_run_features(emb, texts, [None] * len(texts), max_df=0.8)

    # Construct explicit weighted graph:
    # - dense internal cliques for A (0..24), B (25..49), C (50..74), D (75..99)
    # - strong bridge between A and B (cond ~0.25)
    # - weak valley between A/B and C (cond ~0.04) despite high embedding & lexical similarity!
    rows, cols, vals = [], [], []
    def add_undirected(u: int, v: int, w: float) -> None:
        rows.extend([u, v])
        cols.extend([v, u])
        vals.extend([w, w])

    for base in (0, 25, 50, 75):
        for i in range(base, base + 25):
            for j in range(i + 1, base + 25):
                add_undirected(i, j, 0.5)
    # Strong bridge A <-> B: 80 edges of weight 0.5 -> W(A,B)=40 vs internal~150 -> cond ~ 0.21
    for i in range(20):
        for off in range(4):
            add_undirected(i, 25 + ((i + off) % 25), 0.5)
    # Weak bridge A <-> C: only 4 edges of weight 0.5 -> W(A,C)=2 -> cond ~ 0.013
    for i in range(4):
        add_undirected(i, 50 + i, 0.5)

    adj = sparse.csr_matrix((vals, (rows, cols)), shape=(100, 100), dtype=np.float32)
    groups = [
        np.arange(0, 25, dtype=np.int32),
        np.arange(25, 50, dtype=np.int32),
        np.arange(50, 75, dtype=np.int32),
        np.arange(75, 100, dtype=np.int32),
    ]
    merged = conductance_agglomerative_merge(
        groups, adj, feats, merge_min_cond=0.10, merge_emb_cos=0.55, merge_lex_cos=0.15
    )
    sizes = sorted(len(g) for g in merged)
    # A and B merge to 50; C stays isolated at 25; D stays isolated at 25!
    assert sizes == [25, 25, 50], f"Unexpected sizes: {sizes}"

    # Verify full `cpm_conductance_cluster` wrapper returns clean labels without crashing.
    lbls = cpm_conductance_cluster(
        adj, feats, gamma_cpm=0.05, seed=42, min_micro_size=10,
        merge_min_cond=0.10, merge_emb_cos=0.55, merge_lex_cos=0.15,
        min_size_small=15, min_size_large=40, min_small_cohesion=0.60,
        graph_reassign_min_share=0.5,
    )
    assert len(set(lbls[lbls >= 0])) == 3


def test_valley_carve_keeps_large_topic_intact_and_carves_small_valley_event() -> None:
    """`valley_carve_cluster` keeps a two-facet large topic intact while carving a valley-separated small event."""

    rng = np.random.default_rng(11)
    d = 32
    c_big = np.zeros(d, dtype=np.float32)
    c_big[0] = 1.0
    c_container = np.zeros(d, dtype=np.float32)
    c_container[1] = 1.0
    c_small = np.zeros(d, dtype=np.float32)
    c_small[1] = 0.55
    c_small[2] = 0.83

    # 120-doc large topic (two sub-facets with shared keywords), 80-doc container, 25-doc tight small event
    emb = np.vstack([
        c_big + 0.08 * rng.normal(size=(60, d)),
        c_big + 0.08 * rng.normal(size=(60, d)),
        c_container + 0.12 * rng.normal(size=(80, d)),
        c_small + 0.04 * rng.normal(size=(25, d)),
    ]).astype(np.float32)
    texts = (
        ["bigbang concert stage ticket fan"] * 60
        + ["bigbang concert album music fan"] * 60
        + ["labour salary bonus company policy"] * 80
        + ["ecco factory closure layoff worker"] * 25
    )
    feats = build_run_features(emb, texts, [None] * len(texts), max_df=0.8)

    rows, cols, vals = [], [], []
    def add_e(u: int, v: int, w: float) -> None:
        rows.extend([u, v])
        cols.extend([v, u])
        vals.extend([w, w])

    # Dense intra-cluster graphs
    for a, b, w in [(0, 60, 0.6), (60, 120, 0.6), (120, 200, 0.5), (200, 225, 0.8)]:
        for i in range(a, b):
            for j in range(i + 1, min(b, i + 12)):
                add_e(i, j, w)
    # Strong bridge between the two BIGBANG halves (0..59 <-> 60..119)
    for i in range(60):
        for off in range(3):
            add_e(i, 60 + ((i + off) % 60), 0.5)
    # Weak bridge between container (120..199) and small event (200..224): just 2 edges (low conductance!)
    add_e(120, 200, 0.25)
    add_e(121, 201, 0.25)

    adj = sparse.csr_matrix((vals, (rows, cols)), shape=(225, 225), dtype=np.float32)
    lbls = valley_carve_cluster(
        adj, feats, seed=42, coarse_res=0.8, sub_gamma_cpm=0.05, min_sub_size=15,
        min_sub_cohesion=0.75, max_cond_r=0.07, max_emb_r=0.88, max_lex_r=0.45,
        min_coarse_keep=50, keep_remainder_min_size=40,
    )
    # Large topic 0..119 stays unified in ONE cluster
    assert len(set(lbls[:120])) == 1 and lbls[0] >= 0
    # Small event 200..224 is carved into its OWN dedicated cluster distinct from container 120..199
    assert len(set(lbls[200:225])) == 1 and lbls[200] >= 0
    assert lbls[200] != lbls[120] and lbls[120] >= 0


if __name__ == "__main__":
    test_cpm_resolves_small_clique_inside_huge_graph()
    test_agglomerative_merge_unifies_same_story_without_chaining()
    test_conductance_merge_joins_dense_bridge_but_blocks_density_valley()
    test_valley_carve_keeps_large_topic_intact_and_carves_small_valley_event()
    print("ALL DIVISIVE HYBRID UNIT TESTS PASSED")
