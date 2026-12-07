"""Two-scale density-valley graph clustering on hybrid semantic and lexical features (ADR-0042).

Replaces UMAP + HDBSCAN with an exact memory-bounded Shared Nearest Neighbor (SNN) graph over
window-centered 1024-D embeddings plus sparse TF-IDF from stored `keyword_tokens`:
    1. Coarse Louvain + conductance-guided macro consolidation keeps large multi-faceted topics unified.
    2. Local resolution-free Constant Potts Model (CPM) inside each coarse community carves out small,
       high-cohesion events only when separated from their parent by a genuine density valley
       (low one-vs-rest conductance and low semantic/lexical overlap with the remainder).
"""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass

import numba
import numpy as np
from scipy import sparse
from sklearn.feature_extraction.text import TfidfVectorizer

from trend_processor.processing.keywords import analyze_tokens, keyword_documents


@dataclass(frozen=True)
class ValleyCarveConfig:
    """Hyperparameters of Two-Scale Density-Valley Graph Clustering (VC-coh58-hardT25, ADR-0042)."""

    # Hybrid kNN + SNN graph construction.
    k: int = 20
    lexical_weight: float = 0.35
    sim_min: float = 0.35
    graph_mode: str = "snn"
    snn_power: float = 1.0
    block_size: int = 512
    min_df: int = 3
    max_df: float = 0.35
    max_features: int = 30000
    # Stage 1: Coarse Louvain + macro consolidation.
    coarse_res: float = 0.8
    coarse_merge_emb: float = 0.82
    coarse_merge_lex: float = 0.48
    coarse_merge_cond: float = 0.01
    # Stage 2: Local CPM + density-valley sub-event carving.
    sub_gamma_cpm: float = 0.02
    sub_min_micro: int = 8
    sub_merge_cond: float = 0.10
    sub_merge_emb: float = 0.62
    sub_merge_lex: float = 0.22
    min_sub_size: int = 18
    max_carve_share: float = 0.80
    min_sub_cohesion: float = 0.81
    max_cond_r: float = 0.070
    max_emb_r: float = 0.88
    max_lex_r: float = 0.48
    # Noise-soup cohesion gates for uncarved coarse clusters and carved remainders.
    min_coarse_keep: int = 75
    min_coarse_cohesion: float = 0.58
    keep_remainder_min_size: int = 60
    min_remainder_cohesion: float = 0.45


@dataclass(frozen=True)
class RunFeatures:
    """Window-centered unit embeddings and L2-normalized sparse TF-IDF features for one run."""

    emb_centered: np.ndarray
    tfidf: sparse.csr_matrix


def build_run_features(
    embeddings: np.ndarray,
    texts: Sequence[str],
    keyword_tokens: Sequence[str | None] | None = None,
    *,
    min_df: int = 3,
    max_df: float = 0.35,
    max_features: int = 30000,
) -> RunFeatures:
    """Build window-centered unit embeddings and L2-normalized sparse TF-IDF features.

    Args:
        embeddings: Raw float32 document embeddings `(n, d)`.
        texts: Document analysis texts in the same order.
        keyword_tokens: Optional stored keyword tokens per document (None where missing).
        min_df: Minimum document frequency for TF-IDF terms.
        max_df: Maximum document frequency share for TF-IDF terms.
        max_features: Vocabulary cap.

    Returns:
        `RunFeatures` holding window-centered float32 unit embeddings and sparse CSR TF-IDF matrix.
    """

    emb = np.asarray(embeddings, dtype=np.float32)
    if emb.shape[0] == 0:
        return RunFeatures(emb_centered=emb.copy(), tfidf=sparse.csr_matrix((0, 1), dtype=np.float32))
    norms = np.linalg.norm(emb, axis=1, keepdims=True)
    raw = np.divide(emb, norms, out=np.zeros_like(emb), where=norms > 0)
    centered = raw - raw.mean(axis=0, keepdims=True)
    cnorms = np.linalg.norm(centered, axis=1, keepdims=True)
    emb_c = np.divide(centered, cnorms, out=np.zeros_like(centered), where=cnorms > 0).astype(np.float32)

    kw_docs = keyword_documents(list(texts), None if keyword_tokens is None else list(keyword_tokens))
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
    block_size: int = 512,
) -> sparse.csr_matrix:
    """Build a symmetric sparse weighted hybrid kNN graph without materializing an N x N dense matrix.

    Args:
        features: Centered embeddings and sparse TF-IDF features.
        k: Number of nearest neighbors per document.
        lexical_weight: Weight in [0, 1] placed on sparse TF-IDF cosine.
        sim_min: Minimum hybrid similarity required to keep a directed neighbor edge.
        graph_mode: Edge weighting scheme (`"symmetric"`, `"mutual"`, `"snn"`, `"mutual_snn"`).
        snn_power: Exponent on the shared-nearest-neighbor overlap ratio.
        block_size: Rows processed per BLAS chunk to bound peak transient RAM.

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
        resolution: Resolution parameter gamma (higher yields smaller communities).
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

        uniq, inv = np.unique(comm, return_inverse=True)
        k = len(uniq)
        mapping = inv[mapping].astype(np.int32)
        if k == m:
            break

        proj = sparse.csr_matrix(
            (np.ones(m, dtype=np.float64), (np.arange(m, dtype=np.int32), inv.astype(np.int32))),
            shape=(m, k),
        )
        cur_adj = (proj.T @ cur_adj @ proj).tocsr()
        cur_adj.eliminate_zeros()
        node_weights = np.asarray(cur_adj.sum(axis=1)).ravel().astype(np.float64)

    return mapping


@numba.njit(cache=False)
def _cpm_one_level(
    indptr: np.ndarray,
    indices: np.ndarray,
    data: np.ndarray,
    node_sizes: np.ndarray,
    gamma_cpm: float,
    order: np.ndarray,
    max_passes: int = 30,
) -> tuple[np.ndarray, bool]:
    """Perform Phase 1 Constant Potts Model (CPM) local greedy moves in Numba.

    Args:
        indptr: CSR row pointers.
        indices: CSR column indices.
        data: CSR edge weights.
        node_sizes: Number of original documents represented by each (super-)node.
        gamma_cpm: Resolution-free density threshold parameter.
        order: Node visitation permutation.
        max_passes: Maximum local optimization sweeps.

    Returns:
        `(community_of_node, moved_any)`.
    """

    n = len(node_sizes)
    comm = np.arange(n, dtype=np.int32)
    comm_size = node_sizes.copy()
    moved_any = False

    neigh_comms = np.empty(n, dtype=np.int32)
    neigh_weights = np.zeros(n, dtype=np.float64)
    seen_stamp = np.zeros(n, dtype=np.int32)
    stamp = 0

    for _ in range(max_passes):
        moved_pass = False
        for idx in range(n):
            u = order[idx]
            cu = comm[u]
            su = node_sizes[u]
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

            comm_size[cu] -= su
            best_c = cu
            best_gain = k_u_in_cu - gamma_cpm * su * comm_size[cu]

            for j in range(num_nc):
                c = neigh_comms[j]
                gain = neigh_weights[c] - gamma_cpm * su * comm_size[c]
                if gain > best_gain + 1e-12 or (abs(gain - best_gain) <= 1e-12 and c < best_c):
                    best_gain = gain
                    best_c = c

            comm_size[best_c] += su
            if best_c != cu:
                comm[u] = best_c
                moved_pass = True
                moved_any = True

        if not moved_pass:
            break

    return comm, moved_any


def cpm_communities(
    adj: sparse.csr_matrix,
    *,
    gamma_cpm: float = 0.02,
    seed: int = 42,
    max_levels: int = 10,
) -> np.ndarray:
    """Run multi-level Constant Potts Model (CPM) community detection on a symmetric weighted CSR graph.

    Args:
        adj: Symmetric non-negative CSR affinity matrix `(n, n)`.
        gamma_cpm: Edge density threshold (higher yields finer, denser micro-communities).
        seed: Random seed for node visitation order.
        max_levels: Maximum hierarchy levels.

    Returns:
        Integer community label per node.
    """

    n = adj.shape[0]
    if n == 0:
        return np.zeros(0, dtype=np.int32)
    cur_adj = adj.tocsr().astype(np.float64)
    node_sizes = np.ones(n, dtype=np.float64)
    rng = np.random.default_rng(seed)
    mapping = np.arange(n, dtype=np.int32)

    for _level in range(max_levels):
        m = cur_adj.shape[0]
        order = rng.permutation(m).astype(np.int32)
        comm, moved = _cpm_one_level(
            cur_adj.indptr.astype(np.int32),
            cur_adj.indices.astype(np.int32),
            cur_adj.data.astype(np.float64),
            node_sizes,
            float(gamma_cpm),
            order,
        )
        if not moved:
            break
        uniq, inv = np.unique(comm, return_inverse=True)
        k = len(uniq)
        mapping = inv[mapping].astype(np.int32)
        if k == m:
            break
        proj = sparse.csr_matrix(
            (np.ones(m, dtype=np.float64), (np.arange(m, dtype=np.int32), inv.astype(np.int32))),
            shape=(m, k),
        )
        cur_adj = (proj.T @ cur_adj @ proj).tocsr()
        cur_adj.eliminate_zeros()
        node_sizes = np.asarray(proj.T @ node_sizes).ravel().astype(np.float64)

    return mapping


def community_cohesion(emb_centered: np.ndarray, indices: np.ndarray) -> tuple[float, np.ndarray]:
    """Compute mean centered cosine similarity of members to their normalized cluster centroid.

    Args:
        emb_centered: Window-centered unit embeddings `(n, d)`.
        indices: Member indices in this cluster.

    Returns:
        `(mean_cosine, unit_centroid)`.
    """

    sub = emb_centered[indices]
    mean = sub.mean(axis=0)
    norm = float(np.linalg.norm(mean))
    if norm <= 0.0:
        return 0.0, np.zeros(emb_centered.shape[1], dtype=np.float32)
    centroid = (mean / norm).astype(np.float32)
    return float((sub @ centroid).mean()), centroid


def conductance_agglomerative_merge(
    groups: list[np.ndarray],
    adj: sparse.csr_matrix,
    features: RunFeatures | None,
    *,
    merge_min_cond: float = 0.10,
    merge_emb_cos: float = 0.62,
    merge_lex_cos: float = 0.22,
    precomputed_sums: tuple[np.ndarray, sparse.csr_matrix] | None = None,
) -> list[np.ndarray]:
    """Iteratively merge sibling clusters using dynamic SNN boundary conductance and semantic/lexical agreement.

    Args:
        groups: Initial disjoint document index arrays.
        adj: Symmetric non-negative CSR affinity graph `(n, n)`.
        features: Window-centered embeddings and sparse TF-IDF matrix; may be None when `precomputed_sums` is provided.
        merge_min_cond: Minimum boundary conductance `W(a,b) / min(vol(a), vol(b))` required to merge.
        merge_emb_cos: Minimum centered-embedding centroid cosine required to merge.
        merge_lex_cos: Minimum sparse TF-IDF centroid cosine required to merge.
        precomputed_sums: Optional `(sum_e, t_sums_mat)` pre-aggregated per initial group (used by Spark path
            to avoid collecting full document feature matrices to the driver).

    Returns:
        List of merged member index arrays.

    Raises:
        ValueError: Both `features` and `precomputed_sums` are None.
    """

    m = len(groups)
    if m <= 1:
        return groups
    if precomputed_sums is None and features is None:
        raise ValueError("either features or precomputed_sums must be provided")

    n = adj.shape[0]

    node_deg = np.asarray(adj.sum(axis=1)).ravel().astype(np.float64)
    rows_p = np.concatenate(groups).astype(np.int32)
    cols_p = np.concatenate([np.full(len(g), idx, dtype=np.int32) for idx, g in enumerate(groups)])
    proj = sparse.csr_matrix((np.ones(len(rows_p), dtype=np.float32), (rows_p, cols_p)), shape=(n, m))
    weight_mat = (proj.T @ adj @ proj).toarray().astype(np.float64)
    np.fill_diagonal(weight_mat, 0.0)
    vol = np.array([float(node_deg[g].sum()) for g in groups], dtype=np.float64)

    members: list[list[int] | None] = [list(g) for g in groups]
    if precomputed_sums is not None:
        sum_e = np.asarray(precomputed_sums[0], dtype=np.float64).copy()
        t_sums_mat = precomputed_sums[1].tocsr()
    elif features is not None:
        emb = features.emb_centered
        tfidf = features.tfidf
        sum_e = np.stack([emb[g].sum(axis=0).astype(np.float64) for g in groups])
        t_sums_mat = (proj.T @ tfidf).tocsr()
    else:
        raise ValueError("either features or precomputed_sums must be provided")
    enorms = np.linalg.norm(sum_e, axis=1, keepdims=True)
    ce = np.divide(sum_e, enorms, out=np.zeros_like(sum_e), where=enorms > 0)

    sum_t: list[sparse.csr_matrix | None] = [t_sums_mat.getrow(i) for i in range(m)]

    def norm_t_row(vec: sparse.csr_matrix) -> sparse.csr_matrix:
        nrm = float(np.sqrt(vec.multiply(vec).sum()))
        return (vec * (1.0 / nrm)).tocsr() if nrm > 0 else vec

    ct_list: list[sparse.csr_matrix | None] = [norm_t_row(v) for v in sum_t if v is not None]
    t_mat_init = sparse.vstack(ct_list, format="csr")
    t_sim = (t_mat_init @ t_mat_init.T).toarray().astype(np.float64)
    e_sim = (ce @ ce.T).astype(np.float64)
    np.fill_diagonal(e_sim, -1.0)
    np.fill_diagonal(t_sim, -1.0)

    def pair_scores(cond: np.ndarray, es: np.ndarray, ts: np.ndarray) -> np.ndarray:
        elig = (cond >= merge_min_cond) & (es >= merge_emb_cos) & (ts >= merge_lex_cos)
        return np.where(elig, cond * (0.5 * np.clip(es, 0.0, 1.0) + 0.5 * np.clip(ts, 0.0, 1.0)), -1.0)

    denom = np.minimum(vol[:, None], vol[None, :])
    cond_init = np.divide(weight_mat, denom, out=np.zeros_like(weight_mat), where=denom > 0)
    scores = pair_scores(cond_init, e_sim, t_sim)
    np.fill_diagonal(scores, -1.0)
    alive = np.ones(m, dtype=bool)

    while True:
        best_flat = int(np.argmax(scores))
        best_val = float(scores.ravel()[best_flat])
        if best_val < 0.0:
            break
        a, b = divmod(best_flat, m)
        if a > b:
            a, b = b, a

        members_a = members[a]
        members_b = members[b]
        if members_a is None or members_b is None:
            break
        members_a.extend(members_b)
        members[b] = None
        alive[b] = False
        scores[b, :] = -1.0
        scores[:, b] = -1.0

        weight_mat[a, :] += weight_mat[b, :]
        weight_mat[:, a] += weight_mat[:, b]
        weight_mat[a, a] = 0.0
        weight_mat[b, :] = 0.0
        weight_mat[:, b] = 0.0
        vol[a] += vol[b]
        vol[b] = 0.0

        sum_e[a] = sum_e[a] + sum_e[b]
        en = float(np.linalg.norm(sum_e[a]))
        ce[a] = sum_e[a] / en if en > 0 else sum_e[a]

        sum_ta, sum_tb = sum_t[a], sum_t[b]
        if sum_ta is not None and sum_tb is not None:
            sum_t[a] = (sum_ta + sum_tb).tocsr()
            ct_list[a] = norm_t_row(sum_t[a])
        sum_t[b] = None
        ct_list[b] = None

        alive_idx = np.flatnonzero(alive)
        if len(alive_idx) < 2:
            break

        denom_a = np.minimum(vol[a], vol[alive_idx])
        w_a = weight_mat[a, alive_idx]
        new_cond = np.divide(w_a, denom_a, out=np.zeros_like(w_a), where=denom_a > 0)
        new_e = ce[alive_idx] @ ce[a]
        t_alive = sparse.vstack([ct_list[idx] for idx in alive_idx], format="csr")
        new_t = (t_alive @ ct_list[a].T).toarray().ravel()
        new_sc = pair_scores(new_cond, new_e, new_t)

        scores[a, :] = -1.0
        scores[:, a] = -1.0
        scores[a, alive_idx] = new_sc
        scores[alive_idx, a] = new_sc
        scores[a, a] = -1.0

    return [np.asarray(mem, dtype=np.int32) for mem in members if mem is not None]


def carve_macro_group(
    sub_adj: sparse.csr_matrix,
    sub_feats: RunFeatures,
    *,
    seed: int = 42,
    config: ValleyCarveConfig = ValleyCarveConfig(),
) -> list[tuple[np.ndarray, bool]]:
    """Run local CPM + density-valley carving and noise-soup cohesion gates on one macro community.

    Args:
        sub_adj: Symmetric CSR subgraph `(sz, sz)` restricted to members of this macro.
        sub_feats: Centered embeddings and sparse TF-IDF rows aligned with `sub_adj`.
        seed: Random seed for local CPM sweeps.
        config: `ValleyCarveConfig` thresholds.

    Returns:
        List of `(local_indices, is_carved)` pairs in macro-local index coordinates (`0..sz-1`).
        Empty list when the macro fails cohesion gates and becomes outliers.
    """

    sz = sub_adj.shape[0]
    if sz == 0:
        return []

    def _keep_whole() -> bool:
        all_idx = np.arange(sz, dtype=np.int32)
        coh_w, _ = community_cohesion(sub_feats.emb_centered, all_idx)
        if sz >= config.min_coarse_keep:
            return coh_w >= config.min_coarse_cohesion
        return coh_w >= config.min_sub_cohesion

    if sz < config.min_sub_size * 2:
        return [(np.arange(sz, dtype=np.int32), False)] if _keep_whole() else []

    sub_deg = np.asarray(sub_adj.sum(axis=1)).ravel().astype(np.float64)
    sub_raw = cpm_communities(sub_adj, gamma_cpm=config.sub_gamma_cpm, seed=seed)
    by_sub: dict[int, list[int]] = {}
    for pos, sc in enumerate(sub_raw):
        by_sub.setdefault(int(sc), []).append(pos)

    loc_micros = [np.asarray(p, dtype=np.int32) for p in by_sub.values() if len(p) >= config.sub_min_micro]
    if len(loc_micros) <= 1:
        return [(np.arange(sz, dtype=np.int32), False)] if _keep_whole() else []

    loc_merged = conductance_agglomerative_merge(
        loc_micros,
        sub_adj,
        sub_feats,
        merge_min_cond=config.sub_merge_cond,
        merge_emb_cos=config.sub_merge_emb,
        merge_lex_cos=config.sub_merge_lex,
    )
    if len(loc_merged) <= 1:
        return [(np.arange(sz, dtype=np.int32), False)] if _keep_whole() else []

    all_pos = set(range(sz))
    total_tfidf = sparse.csr_matrix(sub_feats.tfidf.sum(axis=0))

    carved_groups: list[np.ndarray] = []
    carved_mask = np.zeros(sz, dtype=bool)
    for loc_s in sorted(loc_merged, key=lambda g: -len(g)):
        gsz = len(loc_s)
        if gsz < config.min_sub_size or gsz > int(config.max_carve_share * sz) or (sz - gsz) < config.min_sub_size:
            continue
        coh_s, cent_s = community_cohesion(sub_feats.emb_centered, loc_s)
        if coh_s < config.min_sub_cohesion:
            continue

        loc_r = np.asarray(sorted(all_pos - set(loc_s.tolist())), dtype=np.int32)
        vol_s = float(sub_deg[loc_s].sum())
        if vol_s <= 0.0:
            cond_sr = 0.0
        else:
            cut_sr = float(sub_adj[loc_s][:, loc_r].sum())
            cond_sr = cut_sr / vol_s
        if cond_sr > config.max_cond_r:
            continue

        _, cent_r = community_cohesion(sub_feats.emb_centered, loc_r)
        if float(cent_s @ cent_r) > config.max_emb_r:
            continue

        ts = sparse.csr_matrix(sub_feats.tfidf[loc_s].sum(axis=0))
        tr = (total_tfidf - ts).tocsr()
        nts = float(np.sqrt(ts.multiply(ts).sum()))
        ntr = float(np.sqrt(tr.multiply(tr).sum()))
        lex_sr = float((ts @ tr.T)[0, 0] / (nts * ntr)) if (nts > 0.0 and ntr > 0.0) else 0.0
        if lex_sr > config.max_lex_r:
            continue

        carved_groups.append(loc_s)
        carved_mask[loc_s] = True

    if not carved_groups:
        return [(np.arange(sz, dtype=np.int32), False)] if _keep_whole() else []

    results: list[tuple[np.ndarray, bool]] = [(grp, True) for grp in carved_groups]
    remainder_loc = np.flatnonzero(~carved_mask).astype(np.int32)
    if len(remainder_loc) >= config.keep_remainder_min_size:
        coh_r, _ = community_cohesion(sub_feats.emb_centered, remainder_loc)
        if coh_r >= config.min_remainder_cohesion:
            results.append((remainder_loc, False))
    elif len(remainder_loc) >= config.min_sub_size:
        coh_r, _ = community_cohesion(sub_feats.emb_centered, remainder_loc)
        if coh_r >= config.min_sub_cohesion:
            results.append((remainder_loc, False))
    return results


def valley_carve_cluster(
    adj: sparse.csr_matrix,
    features: RunFeatures,
    *,
    seed: int = 42,
    config: ValleyCarveConfig = ValleyCarveConfig(),
    stages: dict | None = None,
) -> np.ndarray:
    """Partition a hybrid SNN graph via Coarse Louvain plus density-valley sub-event carving.

    Args:
        adj: Symmetric non-negative hybrid SNN graph `(n, n)`.
        features: Window-centered embeddings and sparse TF-IDF features.
        seed: Random seed for Louvain and local CPM sweeps.
        config: `ValleyCarveConfig` thresholds.
        stages: Optional output dictionary populated with per-document coarse labels and carved flags.

    Returns:
        Integer cluster label per document (`-1` marks an outlier).
    """

    n = adj.shape[0]
    if n == 0:
        return np.zeros(0, dtype=int)

    coarse_raw = louvain_communities(adj, resolution=config.coarse_res, seed=seed)
    by_coarse: dict[int, list[int]] = {}
    for idx, cid in enumerate(coarse_raw):
        by_coarse.setdefault(int(cid), []).append(idx)

    coarse_groups = [np.asarray(idxs, dtype=np.int32) for idxs in by_coarse.values() if len(idxs) >= config.min_sub_size]
    if config.coarse_merge_emb < 1.0 and len(coarse_groups) >= 2:
        coarse_groups = conductance_agglomerative_merge(
            coarse_groups,
            adj,
            features,
            merge_min_cond=config.coarse_merge_cond,
            merge_emb_cos=config.coarse_merge_emb,
            merge_lex_cos=config.coarse_merge_lex,
        )

    coarse_labels = np.full(n, -1, dtype=int)
    carved = np.zeros(n, dtype=bool)
    ordered_groups = sorted(coarse_groups, key=lambda g: -len(g))
    for coarse_id, group in enumerate(ordered_groups):
        coarse_labels[group] = coarse_id
    if stages is not None:
        stages.update(coarse_labels=coarse_labels, carved=carved)
    labels = np.full(n, -1, dtype=int)
    next_id = 0

    for arr in ordered_groups:
        sub_adj = adj[arr][:, arr].tocsr()
        sub_feats = RunFeatures(emb_centered=features.emb_centered[arr], tfidf=features.tfidf[arr])
        for loc_indices, is_carved in carve_macro_group(sub_adj, sub_feats, seed=seed, config=config):
            global_grp = arr[loc_indices]
            if is_carved:
                carved[global_grp] = True
            labels[global_grp] = next_id
            next_id += 1

    return labels
