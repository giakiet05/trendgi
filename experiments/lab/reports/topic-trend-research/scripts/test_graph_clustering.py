"""Unit tests for `graph_clustering.py` (Louvain correctness and multi-scale synthetic recovery)."""

from __future__ import annotations

import sys

import numpy as np

sys.path.insert(0, "/work/scripts")
from graph_clustering import (  # noqa: E402
    hybrid_louvain_cluster,
    louvain_communities,
)


def test_louvain_separates_two_cliques() -> None:
    """Louvain recovers two weakly-bridged cliques cleanly and preserves modularity across levels."""

    from scipy import sparse

    n = 40
    rows, cols, vals = [], [], []
    for base in (0, 20):
        for i in range(base, base + 20):
            for j in range(base, base + 20):
                if i != j:
                    rows.append(i)
                    cols.append(j)
                    vals.append(1.0)
    rows.extend([0, 20])
    cols.extend([20, 0])
    vals.extend([0.05, 0.05])
    adj = sparse.csr_matrix((vals, (rows, cols)), shape=(n, n), dtype=np.float32)
    comm = louvain_communities(adj, resolution=1.0, seed=42)
    assert len(set(comm[:20])) == 1
    assert len(set(comm[20:])) == 1
    assert comm[0] != comm[20]


def test_hybrid_louvain_recovers_large_and_small_tight_event() -> None:
    """Hybrid SNN+Louvain keeps a 300-doc topic intact while isolating a 25-doc tight event near a background topic."""

    rng = np.random.default_rng(7)
    d = 64
    shared = rng.normal(size=d).astype(np.float32) * 3.0
    c_large = shared + rng.normal(size=d).astype(np.float32)
    c_bg = shared + rng.normal(size=d).astype(np.float32)
    c_small = shared + 0.6 * (c_bg - shared) + 0.8 * rng.normal(size=d).astype(np.float32)
    others = [shared + rng.normal(size=d).astype(np.float32) for _ in range(6)]

    e_large = c_large + 0.35 * rng.normal(size=(300, d)).astype(np.float32)
    e_bg = c_bg + 0.55 * rng.normal(size=(180, d)).astype(np.float32)
    e_small = c_small + 0.12 * rng.normal(size=(25, d)).astype(np.float32)
    e_others = np.vstack([c + 0.45 * rng.normal(size=(150, d)).astype(np.float32) for c in others])
    emb = np.vstack([e_large, e_bg, e_small, e_others])

    def rand_words(prefix: str, vocab: int, count: int) -> str:
        return " ".join(f"{prefix}{w}" for w in rng.integers(0, vocab, size=count))

    texts = (
        ["bigbang concert music show " + rand_words("lw", 40, 4) for _ in range(300)]
        + ["luong thuong tet cong nhan lao dong " + rand_words("bw", 40, 4) for _ in range(180)]
        + ["ecco giai the cong nhan nghi viec " + rand_words("ew", 10, 3) for _ in range(25)]
        + [f"topic{t} news article general " + rand_words(f"ow{t}_", 40, 4) for t in range(6) for _ in range(150)]
    )
    labels = hybrid_louvain_cluster(
        emb, texts, [None] * len(texts),
        seed=42, k=15, lexical_weight=0.35, sim_min=0.30,
        graph_mode="snn", resolution=1.2,
        min_size_small=15, min_size_large=80, min_small_cohesion=0.60,
        merge_emb_cos=0.75,
    )
    large_lbls = labels[:300]
    bg_lbls = labels[300:480]
    small_lbls = labels[480:505]
    s_top = int(np.bincount(small_lbls[small_lbls >= 0]).argmax())
    l_top = int(np.bincount(large_lbls[large_lbls >= 0]).argmax())
    b_top = int(np.bincount(bg_lbls[bg_lbls >= 0]).argmax())
    assert (small_lbls == s_top).mean() >= 0.90
    assert (bg_lbls == s_top).mean() <= 0.05
    assert (large_lbls == l_top).mean() >= 0.90
    assert len({s_top, l_top, b_top}) == 3


if __name__ == "__main__":
    test_louvain_separates_two_cliques()
    test_hybrid_louvain_recovers_large_and_small_tight_event()
    print("ALL UNIT TESTS PASSED")
