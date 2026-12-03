"""Hybrid semantic+lexical sparse graph clustering and two-tier sub-event extraction.

Implements four unsupervised clustering primitives using only existing packages in the processor image
(NumPy, SciPy, scikit-learn, Numba, HDBSCAN):
    1. Window-centered 1024-D embeddings + sparse TF-IDF from stored `keyword_tokens`.
    2. Memory-bounded chunked exact top-k hybrid kNN / Mutual-kNN / SNN graph construction.
    3. Numba-compiled multi-level Louvain community detection with resolution parameter gamma.
    4. Size-adaptive cohesion filtering, optional sibling cohesion merging, sparse precomputed HDBSCAN,
       and two-tier parent-plus-sub-event extraction.
"""

from __future__ import annotations

from collections import Counter
from dataclasses import dataclass

import numba
import numpy as np
from hdbscan import HDBSCAN
from scipy import sparse
from sklearn.feature_extraction.text import TfidfVectorizer

from trend_processor.processing.keywords import analyze_tokens, keyword_documents


@dataclass(frozen=True)
class RunFeatures:
    """Centered embeddings and sparse TF-IDF matrix for one run's kept documents."""

    emb_centered: np.ndarray  # (n, d) float32, L2-normalized after subtracting window mean
    tfidf: sparse.csr_matrix  # (n, v) float32, L2-normalized rows


def build_run_features(
    embeddings: np.ndarray,
    texts: list[str],
    keyword_tokens: list[str | None],
    *,
    min_df: int = 3,
    max_df: float = 0.35,
    max_features: int = 30000,
) -> RunFeatures:
    """Build window-centered unit embeddings and L2-normalized sparse TF-IDF features.

    Args:
        embeddings: Raw float32 document embeddings `(n, d)`.
        texts: Document analysis texts.
        keyword_tokens: Stored keyword tokens per document (or None).
        min_df: Minimum document frequency for TF-IDF terms.
        max_df: Maximum document frequency share for TF-IDF terms.
        max_features: Vocabulary cap.

    Returns:
        `RunFeatures` for the run.
    """

    norms = np.linalg.norm(embeddings, axis=1, keepdims=True)
    raw = np.divide(embeddings, norms, out=np.zeros_like(embeddings), where=norms > 0)
    centered = raw - raw.mean(axis=0, keepdims=True)
    cnorms = np.linalg.norm(centered, axis=1, keepdims=True)
    emb_c = np.divide(centered, cnorms, out=np.zeros_like(centered), where=cnorms > 0).astype(np.float32)

    kw_docs = keyword_documents(texts, keyword_tokens)
    # Build unigrams from `analyze_tokens` directly (no sklearn warning about ngram_range).
    vectorizer = TfidfVectorizer(
        analyzer=analyze_tokens,
        min_df=min_df,
        max_df=max_df,
        sublinear_tf=True,
        max_features=max_features,
        dtype=np.float32,
    )
    try:
        tfidf = vectorizer.fit_transform(kw_docs).tocsr().astype(np.float32)
    except ValueError:
        tfidf = sparse.csr_matrix((len(texts), 1), dtype=np.float32)
    return RunFeatures(emb_centered=emb_c, tfidf=tfidf)


@numba.njit(cache=False)
def _snn_overlap_counts(
    dir_indptr: np.ndarray,
    dir_indices: np.ndarray,
    edge_rows: np.ndarray,
    edge_cols: np.ndarray,
) -> np.ndarray:
    """Count shared directed kNN neighbors for each edge `(u, v)` using sorted CSR row intersection.

    Args:
        dir_indptr: CSR row pointers of the sorted directed kNN matrix.
        dir_indices: Sorted CSR column indices of the directed kNN matrix.
        edge_rows: Edge source indices.
        edge_cols: Edge target indices.

    Returns:
        Integer array of shared neighbor counts aligned with `(edge_rows, edge_cols)`.
    """

    m = len(edge_rows)
    out = np.empty(m, dtype=np.int32)
    for e in range(m):
        u = edge_rows[e]
        v = edge_cols[e]
        p1, e1 = dir_indptr[u], dir_indptr[u + 1]
        p2, e2 = dir_indptr[v], dir_indptr[v + 1]
        cnt = 0
        while p1 < e1 and p2 < e2:
            c1 = dir_indices[p1]
            c2 = dir_indices[p2]
            if c1 == c2:
                cnt += 1
                p1 += 1
                p2 += 1
            elif c1 < c2:
                p1 += 1
            else:
                p2 += 1
        out[e] = cnt
    return out


def graph_from_directed(
    directed: sparse.csr_matrix,
    *,
    k: int,
    graph_mode: str = "snn",
    snn_power: float = 1.0,
) -> sparse.csr_matrix:
    """Symmetrize and optionally SNN-weight a directed top-k affinity CSR matrix.

    Args:
        directed: Directed top-k affinity CSR matrix `(n, n)`.
        k: Neighborhood size `k` used for SNN normalization.
        graph_mode: `"symmetric"`, `"mutual"`, `"snn"`, or `"mutual_snn"`.
        snn_power: Exponent on `shared_neighbors / k`.

    Returns:
        Symmetric zero-diagonal CSR affinity matrix `(n, n)` with float32 weights.
    """

    n = directed.shape[0]
    if directed.nnz == 0:
        return sparse.csr_matrix((n, n), dtype=np.float32)

    if graph_mode == "symmetric":
        sym = (directed + directed.T) * np.float32(0.5)
        sym.setdiag(0.0)
        sym.eliminate_zeros()
        return sym.tocsr()

    if graph_mode == "mutual":
        mutual = directed.minimum(directed.T)
        avg = (directed + directed.T) * np.float32(0.5)
        sym = avg.multiply((mutual > 0).astype(np.float32))
        sym.setdiag(0.0)
        sym.eliminate_zeros()
        return sym.tocsr()

    if graph_mode == "mutual_snn":
        base = directed.minimum(directed.T)
        avg = ((directed + directed.T) * np.float32(0.5)).multiply((base > 0).astype(np.float32))
    else:
        avg = (directed + directed.T) * np.float32(0.5)

    avg = avg.tocsr()
    avg.setdiag(0.0)
    avg.eliminate_zeros()
    coo = avg.tocoo()
    directed_sorted = directed.tocsr()
    directed_sorted.sort_indices()
    shared_vals = _snn_overlap_counts(
        directed_sorted.indptr.astype(np.int32),
        directed_sorted.indices.astype(np.int32),
        coo.row.astype(np.int32),
        coo.col.astype(np.int32),
    ).astype(np.float32)
    snn_factor = np.power(np.clip(shared_vals / float(max(k, 1)), 0.0, 1.0), np.float32(snn_power))
    weights = coo.data * snn_factor
    keep = weights > 1e-6
    sym = sparse.csr_matrix((weights[keep], (coo.row[keep], coo.col[keep])), shape=(n, n), dtype=np.float32)
    sym.eliminate_zeros()
    return sym


def build_hybrid_knn_graph(
    features: RunFeatures,
    *,
    k: int = 20,
    lexical_weight: float = 0.35,
    sim_min: float = 0.35,
    graph_mode: str = "snn",
    snn_power: float = 1.0,
    block_size: int = 1024,
) -> sparse.csr_matrix:
    """Build a symmetric sparse weighted hybrid kNN graph without materializing an N x N dense matrix.

    Hybrid pairwise similarity is:
        s(i, j) = (1 - lexical_weight) * cos(emb_c[i], emb_c[j]) + lexical_weight * cos(tfidf[i], tfidf[j])

    Args:
        features: Centered embeddings and sparse TF-IDF features.
        k: Number of nearest neighbors per document.
        lexical_weight: Weight in [0, 1] placed on sparse TF-IDF cosine.
        sim_min: Minimum hybrid similarity required to keep a directed neighbor edge.
        graph_mode: Edge weighting scheme (`"symmetric"`, `"mutual"`, `"snn"`, `"mutual_snn"`).
        snn_power: Exponent on the shared-nearest-neighbor overlap ratio.
        block_size: Rows processed per BLAS chunk (bounds peak transient RAM).

    Returns:
        Symmetric zero-diagonal CSR affinity matrix `(n, n)` with non-negative float32 weights.
    """

    emb = features.emb_centered
    tfidf = features.tfidf
    n = emb.shape[0]
    if n < 2:
        return sparse.csr_matrix((n, n), dtype=np.float32)
    kk = min(k, n - 1)
    emb_w = np.float32(1.0 - lexical_weight)
    lex_w = np.float32(lexical_weight)

    rows_list: list[np.ndarray] = []
    cols_list: list[np.ndarray] = []
    vals_list: list[np.ndarray] = []

    for start in range(0, n, block_size):
        end = min(start + block_size, n)
        bsz = end - start
        sim = emb[start:end] @ emb.T
        if lexical_weight > 0.0:
            sim *= emb_w
            lex_block = (tfidf[start:end] @ tfidf.T).toarray()
            sim += lex_w * lex_block
            del lex_block
        sim[np.arange(bsz), np.arange(start, end)] = -np.inf
        top_idx = np.argpartition(-sim, kk, axis=1)[:, :kk]
        top_vals = np.take_along_axis(sim, top_idx, axis=1)
        mask = top_vals >= sim_min
        row_ids = np.repeat(np.arange(start, end, dtype=np.int32), kk)[mask.ravel()]
        col_ids = top_idx.ravel()[mask.ravel()].astype(np.int32)
        val_ids = top_vals.ravel()[mask.ravel()].astype(np.float32)
        rows_list.append(row_ids)
        cols_list.append(col_ids)
        vals_list.append(val_ids)

    if not rows_list:
        return sparse.csr_matrix((n, n), dtype=np.float32)
    directed = sparse.csr_matrix(
        (np.concatenate(vals_list), (np.concatenate(rows_list), np.concatenate(cols_list))),
        shape=(n, n),
        dtype=np.float32,
    )
    return graph_from_directed(directed, k=kk, graph_mode=graph_mode, snn_power=snn_power)


@numba.njit(cache=False)
def _louvain_one_level(
    indptr: np.ndarray,
    indices: np.ndarray,
    data: np.ndarray,
    node_weights: np.ndarray,
    total_weight: float,
    resolution: float,
    order: np.ndarray,
    max_passes: int = 30,
) -> tuple[np.ndarray, bool]:
    """Perform Phase 1 local greedy modularity optimization in Numba.

    Args:
        indptr: CSR row pointer array.
        indices: CSR column index array.
        data: CSR edge weights (symmetric, zero diagonal).
        node_weights: Total degree (including self-loops from coarsening) per node.
        total_weight: Sum of all node weights (`2m`).
        resolution: Modularity resolution parameter gamma.
        order: Permutation of node indices for sweep order.
        max_passes: Maximum local optimization sweeps.

    Returns:
        `(community_of_node, any_move_made)`.
    """

    n = len(node_weights)
    comm = np.arange(n, dtype=np.int32)
    comm_tot = node_weights.copy()
    moved_any = False

    # Scratch arrays for neighbor community weights per node.
    neigh_comms = np.empty(n, dtype=np.int32)
    neigh_weights = np.zeros(n, dtype=np.float64)
    seen_stamp = np.zeros(n, dtype=np.int32)
    stamp = 0

    inv_m2 = 1.0 / total_weight if total_weight > 0.0 else 0.0

    for _ in range(max_passes):
        moved_pass = False
        for idx in range(n):
            u = order[idx]
            cu = comm[u]
            ku = node_weights[u]
            start, end = indptr[u], indptr[u + 1]
            if start == end:
                continue

            stamp += 1
            num_nc = 0
            k_u_in_cu = 0.0
            for e in range(start, end):
                v = indices[e]
                if v == u:
                    continue
                cv = comm[v]
                w = data[e]
                if cv == cu:
                    k_u_in_cu += w
                if seen_stamp[cv] != stamp:
                    seen_stamp[cv] = stamp
                    neigh_comms[num_nc] = cv
                    neigh_weights[cv] = w
                    num_nc += 1
                else:
                    neigh_weights[cv] += w

            # Temporarily remove u from its current community.
            comm_tot[cu] -= ku
            best_c = cu
            best_gain = k_u_in_cu - resolution * ku * comm_tot[cu] * inv_m2

            for j in range(num_nc):
                c = neigh_comms[j]
                gain = neigh_weights[c] - resolution * ku * comm_tot[c] * inv_m2
                if gain > best_gain + 1e-12 or (abs(gain - best_gain) <= 1e-12 and c < best_c):
                    best_gain = gain
                    best_c = c

            comm_tot[best_c] += ku
            if best_c != cu:
                comm[u] = best_c
                moved_pass = True
                moved_any = True

        if not moved_pass:
            break

    return comm, moved_any


def louvain_communities(
    adj: sparse.csr_matrix,
    *,
    resolution: float = 1.0,
    seed: int = 42,
    max_levels: int = 10,
) -> np.ndarray:
    """Run multi-level Louvain modularity maximization on a symmetric weighted CSR graph.

    Args:
        adj: Symmetric non-negative CSR adjacency matrix `(n, n)`.
        resolution: Resolution parameter gamma (higher yields smaller, tighter communities).
        seed: Random seed controlling node visitation order.
        max_levels: Maximum hierarchy coarsening levels.

    Returns:
        Integer community label per node (`0..K-1`).
    """

    n = adj.shape[0]
    if n == 0:
        return np.zeros(0, dtype=np.int32)
    cur_adj = adj.tocsr().astype(np.float64)
    node_weights = np.asarray(cur_adj.sum(axis=1)).ravel().astype(np.float64)
    total_weight = float(node_weights.sum())
    if total_weight <= 0.0:
        return np.arange(n, dtype=np.int32)

    rng = np.random.default_rng(seed)
    mapping = np.arange(n, dtype=np.int32)

    for _level in range(max_levels):
        m = cur_adj.shape[0]
        order = rng.permutation(m).astype(np.int32)
        comm, moved = _louvain_one_level(
            cur_adj.indptr.astype(np.int32),
            cur_adj.indices.astype(np.int32),
            cur_adj.data.astype(np.float64),
            node_weights,
            total_weight,
            float(resolution),
            order,
        )
        if not moved:
            break

        # Renumber active communities compactly 0..k-1.
        uniq, inv = np.unique(comm, return_inverse=True)
        k = len(uniq)
        mapping = inv[mapping].astype(np.int32)
        if k == m:
            break

        # Coarsen graph: P^T A P preserves self-loops so node_weights.sum() stays invariant at 2m.
        proj = sparse.csr_matrix(
            (np.ones(m, dtype=np.float64), (np.arange(m, dtype=np.int32), inv.astype(np.int32))),
            shape=(m, k),
        )
        cur_adj = (proj.T @ cur_adj @ proj).tocsr()
        cur_adj.eliminate_zeros()
        node_weights = np.asarray(cur_adj.sum(axis=1)).ravel().astype(np.float64)

    return mapping


def community_cohesion(emb_centered: np.ndarray, indices: np.ndarray) -> tuple[float, np.ndarray]:
    """Compute mean centered cosine similarity of members to their cluster centroid.

    Args:
        emb_centered: Window-centered unit embeddings `(n, d)`.
        indices: Member indices in this cluster.

    Returns:
        `(mean_cosine_to_centroid, normalized_centered_centroid)`.
    """

    sub = emb_centered[indices]
    cent = sub.mean(axis=0)
    norm = float(np.linalg.norm(cent))
    if norm > 0.0:
        cent = cent / norm
    sims = sub @ cent
    return float(sims.mean()), cent.astype(np.float32)


def filter_and_merge_communities(
    raw_labels: np.ndarray,
    features: RunFeatures,
    *,
    min_size_small: int = 15,
    min_size_large: int = 80,
    min_small_cohesion: float = 0.65,
    min_large_cohesion: float = 0.0,
    merge_emb_cos: float | None = None,
    merge_lex_cos: float | None = None,
) -> np.ndarray:
    """Filter diffuse noise fragments with a size-adaptive cohesion gate and optionally merge close siblings.

    Small communities (`min_size_small <= size < min_size_large`) are retained only when their internal
    centered-cosine cohesion reaches `min_small_cohesion` (tight specific events). Larger communities
    require `min_large_cohesion`. Optionally, kept communities whose centered embedding centroid cosine
    exceeds `merge_emb_cos` AND whose mean TF-IDF cosine exceeds `merge_lex_cos` are merged via union-find.

    Args:
        raw_labels: Raw community labels (`-1` for outlier).
        features: Centered embeddings and sparse TF-IDF matrix.
        min_size_small: Absolute minimum members for a tight small event.
        min_size_large: Size above which `min_large_cohesion` applies instead of `min_small_cohesion`.
        min_small_cohesion: Minimum mean member-to-centroid centered cosine for small clusters.
        min_large_cohesion: Minimum cohesion for large clusters (0.0 disables).
        merge_emb_cos: Optional centered-centroid cosine threshold to merge sibling clusters.
        merge_lex_cos: Optional mean TF-IDF cosine threshold required alongside `merge_emb_cos`.

    Returns:
        Filtered and merged integer labels (`-1` for outliers).
    """

    labels = np.full(len(raw_labels), -1, dtype=int)
    by_comm: dict[int, list[int]] = {}
    for idx, lbl in enumerate(raw_labels):
        if lbl >= 0:
            by_comm.setdefault(int(lbl), []).append(idx)

    kept_ids: list[int] = []
    kept_members: dict[int, np.ndarray] = {}
    kept_cents: dict[int, np.ndarray] = {}
    for cid, idxs in by_comm.items():
        sz = len(idxs)
        if sz < min_size_small:
            continue
        arr = np.asarray(idxs, dtype=np.int32)
        coh, cent = community_cohesion(features.emb_centered, arr)
        if sz < min_size_large:
            if coh < min_small_cohesion:
                continue
        elif coh < min_large_cohesion:
            continue
        kept_ids.append(cid)
        kept_members[cid] = arr
        kept_cents[cid] = cent

    if not kept_ids:
        return labels

    # Optional cohesion-guided merging of sibling communities (e.g. sub-parts of a huge topic).
    parent = {cid: cid for cid in kept_ids}

    def find(x: int) -> int:
        while parent[x] != x:
            parent[x] = parent[parent[x]]
            x = parent[x]
        return x

    if merge_emb_cos is not None and len(kept_ids) >= 2:
        k = len(kept_ids)
        cmat = np.stack([kept_cents[cid] for cid in kept_ids])
        emb_sim = cmat @ cmat.T

        lex_sim = None
        if merge_lex_cos is not None and merge_lex_cos > 0.0:
            # Compute L2-normalized mean TF-IDF centroid per cluster.
            lrows = []
            for cid in kept_ids:
                vec = np.asarray(features.tfidf[kept_members[cid]].mean(axis=0)).ravel()
                ln = float(np.linalg.norm(vec))
                lrows.append(vec / ln if ln > 0.0 else vec)
            lmat = np.stack(lrows).astype(np.float32)
            lex_sim = lmat @ lmat.T

        for i in range(k):
            for j in range(i + 1, k):
                if emb_sim[i, j] >= merge_emb_cos:
                    if lex_sim is None or lex_sim[i, j] >= merge_lex_cos:
                        ri, rj = find(kept_ids[i]), find(kept_ids[j])
                        if ri != rj:
                            parent[rj] = ri

    root_remap: dict[int, int] = {}
    next_id = 0
    for cid in kept_ids:
        r = find(cid)
        if r not in root_remap:
            root_remap[r] = next_id
            next_id += 1
        labels[kept_members[cid]] = root_remap[r]

    return labels


def hybrid_louvain_cluster(
    embeddings: np.ndarray,
    texts: list[str],
    keyword_tokens: list[str | None],
    *,
    seed: int = 42,
    k: int = 20,
    lexical_weight: float = 0.35,
    sim_min: float = 0.35,
    graph_mode: str = "snn",
    snn_power: float = 1.0,
    resolution: float = 1.5,
    min_size_small: int = 15,
    min_size_large: int = 80,
    min_small_cohesion: float = 0.65,
    min_large_cohesion: float = 0.0,
    merge_emb_cos: float | None = None,
    merge_lex_cos: float | None = None,
) -> np.ndarray:
    """Cluster one window directly via Hybrid kNN/SNN graph + Numba Louvain + cohesion filter."""

    feats = build_run_features(embeddings, texts, keyword_tokens)
    adj = build_hybrid_knn_graph(
        feats,
        k=k,
        lexical_weight=lexical_weight,
        sim_min=sim_min,
        graph_mode=graph_mode,
        snn_power=snn_power,
    )
    raw = louvain_communities(adj, resolution=resolution, seed=seed)
    return filter_and_merge_communities(
        raw,
        feats,
        min_size_small=min_size_small,
        min_size_large=min_size_large,
        min_small_cohesion=min_small_cohesion,
        min_large_cohesion=min_large_cohesion,
        merge_emb_cos=merge_emb_cos,
        merge_lex_cos=merge_lex_cos,
    )


def hybrid_sparse_hdbscan_cluster(
    embeddings: np.ndarray,
    texts: list[str],
    keyword_tokens: list[str | None],
    *,
    k: int = 30,
    lexical_weight: float = 0.35,
    sim_min: float = 0.20,
    graph_mode: str = "symmetric",
    min_cluster_size: int = 25,
    min_samples: int = 5,
    selection_method: str = "eom",
    min_size_large: int = 80,
    min_small_cohesion: float = 0.65,
    merge_emb_cos: float | None = None,
    merge_lex_cos: float | None = None,
) -> np.ndarray:
    """Cluster one window via HDBSCAN directly on the sparse precomputed hybrid kNN distance graph."""

    feats = build_run_features(embeddings, texts, keyword_tokens)
    adj = build_hybrid_knn_graph(
        feats,
        k=k,
        lexical_weight=lexical_weight,
        sim_min=sim_min,
        graph_mode=graph_mode,
    )
    # Convert affinities in (0, 1] to positive distances in (0, 1].
    dist = adj.copy().astype(np.float64)
    dist.data = np.clip(1.0 - dist.data, 1e-4, 1.0)
    model = HDBSCAN(
        min_cluster_size=min_cluster_size,
        min_samples=min_samples,
        metric="precomputed",
        cluster_selection_method=selection_method,
    )
    raw = model.fit_predict(dist)
    return filter_and_merge_communities(
        raw,
        feats,
        min_size_small=min_cluster_size,
        min_size_large=min_size_large,
        min_small_cohesion=min_small_cohesion,
        merge_emb_cos=merge_emb_cos,
        merge_lex_cos=merge_lex_cos,
    )


def two_tier_split_cluster(
    base_labels: np.ndarray,
    embeddings: np.ndarray,
    texts: list[str],
    keyword_tokens: list[str | None],
    *,
    seed: int = 42,
    sub_k: int = 15,
    lexical_weight: float = 0.35,
    sim_min: float = 0.40,
    resolution: float = 1.5,
    min_sub_size: int = 15,
    max_sub_share: float = 0.60,
    min_sub_cohesion: float = 0.72,
    max_parent_cos: float = 0.60,
    include_outliers: bool = True,
) -> np.ndarray:
    """Two-tier Option A: keep coarse parent clusters and carve out tight, distinct hybrid sub-events.

    Inside each coarse cluster (and optionally inside the outlier pool), runs hybrid SNN + Louvain.
    A sub-community is carved out as an independent sub-event cluster iff:
        1. It has at least `min_sub_size` documents,
        2. Inside a parent cluster, it accounts for <= `max_sub_share` of the parent (so a pure
           single-story topic like BIGBANG or Organ Donation is NOT split into pieces!),
        3. Its internal centered-cosine cohesion >= `min_sub_cohesion` (tight specific event), and
        4. Its centered centroid cosine with the rest of the parent cluster <= `max_parent_cos`
           (genuinely distinct sub-story, not just a dense core of the same story!).

    Args:
        base_labels: Coarse parent cluster labels (e.g. HDBSCAN mcs=100).
        embeddings: Raw document embeddings `(n, d)`.
        texts: Document texts.
        keyword_tokens: Stored keyword tokens.
        seed: Random seed.
        sub_k: Neighbors for local sub-clustering.
        lexical_weight: Weight on TF-IDF cosine.
        sim_min: Minimum hybrid similarity for edges.
        resolution: Louvain resolution inside parent/outliers.
        min_sub_size: Minimum documents for an extracted sub-event.
        max_sub_share: Maximum fraction of parent cluster a carved sub-event may take.
        min_sub_cohesion: Minimum internal centered cosine for a carved sub-event.
        max_parent_cos: Maximum centered cosine between sub-event and remaining parent posts.
        include_outliers: Whether to also mine tight sub-events from the `-1` outlier pool.

    Returns:
        Refined integer labels with carved sub-events assigned fresh cluster IDs.
    """

    feats = build_run_features(embeddings, texts, keyword_tokens)
    labels = np.asarray(base_labels, dtype=int).copy()
    next_label = int(labels.max(initial=-1)) + 1

    counts = Counter(int(x) for x in labels if x >= 0)
    pools: list[tuple[int, np.ndarray]] = []
    for cid, sz in sorted(counts.items()):
        if sz >= min_sub_size * 2:
            pools.append((cid, np.flatnonzero(labels == cid)))
    if include_outliers:
        out_idx = np.flatnonzero(labels < 0)
        if len(out_idx) >= min_sub_size * 2:
            pools.append((-1, out_idx))

    for parent_id, pool_idx in pools:
        sub_feats = RunFeatures(
            emb_centered=feats.emb_centered[pool_idx],
            tfidf=feats.tfidf[pool_idx],
        )
        # Re-normalize local TF-IDF submatrix? Keep global IDF weights (they reflect rarity across window!).
        adj = build_hybrid_knn_graph(
            sub_feats,
            k=min(sub_k, len(pool_idx) - 1),
            lexical_weight=lexical_weight,
            sim_min=sim_min,
            graph_mode="snn",
            snn_power=1.0,
        )
        sub_comms = louvain_communities(adj, resolution=resolution, seed=seed)
        by_sub: dict[int, list[int]] = {}
        for local_pos, sc in enumerate(sub_comms):
            by_sub.setdefault(int(sc), []).append(local_pos)

        pool_set = set(range(len(pool_idx)))
        for sc, local_members in sorted(by_sub.items(), key=lambda kv: -len(kv[1])):
            sz = len(local_members)
            if sz < min_sub_size:
                continue
            if parent_id >= 0 and sz / len(pool_idx) > max_sub_share:
                continue
            local_arr = np.asarray(local_members, dtype=np.int32)
            global_arr = pool_idx[local_arr]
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
