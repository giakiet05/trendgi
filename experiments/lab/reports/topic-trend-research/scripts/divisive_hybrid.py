"""Resolution-free CPM Louvain, iterative agglomerative cohesion merging, and divisive hybrid clustering.

Eliminates two structural bottlenecks observed in Wave 1:
    1. Global modularity resolution limit (standard Louvain at gamma=1.0..1.5 still merges 35-post
       events into 150-post containers in a 10,000-node graph). Solved via both:
       (a) Constant Potts Model (CPM) Louvain (zero global resolution limit), and
       (b) Top-down divisive local sub-clustering inside coarse communities.
    2. Single-linkage chaining during sibling merging. Solved via exact iterative centroid-recomputing
       agglomerative merging requiring BOTH centered-embedding AND TF-IDF lexical agreement.
"""

from __future__ import annotations

import numba
import numpy as np
from scipy import sparse

from graph_clustering import RunFeatures, community_cohesion, louvain_communities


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

    Objective: sum_c (e_c - gamma_cpm * C(n_c, 2)). Moving node u (size s_u) into community c
    (size N_c) changes objective by: k_{u -> c} - gamma_cpm * s_u * N_c.

    Args:
        indptr: CSR row pointers.
        indices: CSR column indices.
        data: CSR edge weights.
        node_sizes: Number of original documents represented by each (super-)node.
        gamma_cpm: Density threshold parameter (resolution-limit free).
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
    gamma_cpm: float = 0.05,
    seed: int = 42,
    max_levels: int = 10,
) -> np.ndarray:
    """Run multi-level Constant Potts Model (CPM) community detection on a symmetric weighted CSR graph.

    Args:
        adj: Symmetric non-negative CSR affinity matrix `(n, n)`.
        gamma_cpm: Edge density threshold (higher yields finer, denser micro-communities).
        seed: Random seed for node order.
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


def agglomerative_merge(
    groups: list[np.ndarray],
    features: RunFeatures,
    *,
    merge_emb_cos: float = 0.65,
    merge_lex_cos: float = 0.25,
    hybrid_merge_threshold: float | None = None,
    hybrid_lex_weight: float = 0.45,
) -> list[np.ndarray]:
    """Iteratively merge the most similar cluster pair with exact centroid recomputation (no chaining).

    Args:
        groups: Initial disjoint index arrays for candidate micro-clusters.
        features: Centered embeddings and sparse TF-IDF matrix.
        merge_emb_cos: Minimum centered-embedding centroid cosine required to merge (ignored if `hybrid_merge_threshold` set).
        merge_lex_cos: Minimum TF-IDF centroid cosine required to merge (ignored if `hybrid_merge_threshold` set).
        hybrid_merge_threshold: Optional combined threshold `(1-w)*emb_cos + w*lex_cos >= threshold`
            (still requires `emb_cos >= merge_emb_cos` and `lex_cos >= merge_lex_cos` as floors).
        hybrid_lex_weight: Lexical weight in the combined score.

    Returns:
        List of merged member index arrays.
    """

    if len(groups) <= 1:
        return groups

    emb = features.emb_centered
    tfidf = features.tfidf
    m = len(groups)

    members: list[list[int] | None] = [list(g) for g in groups]
    sum_e = np.stack([emb[g].sum(axis=0).astype(np.float64) for g in groups])  # (m, d)
    enorms = np.linalg.norm(sum_e, axis=1, keepdims=True)
    ce = np.divide(sum_e, enorms, out=np.zeros_like(sum_e), where=enorms > 0)

    # Sparse TF-IDF sums per group stored as a list of CSR 1-row vectors, plus initial full Gram matrix.
    sum_t: list[sparse.csr_matrix | None] = [sparse.csr_matrix(tfidf[g].sum(axis=0)) for g in groups]

    def norm_t_row(v: sparse.csr_matrix) -> sparse.csr_matrix:
        nrm = float(np.sqrt(v.multiply(v).sum()))
        return (v * (1.0 / nrm)).tocsr() if nrm > 0 else v

    ct_list: list[sparse.csr_matrix | None] = [norm_t_row(v) for v in sum_t]
    t_mat_init = sparse.vstack(ct_list, format="csr")
    t_sim = (t_mat_init @ t_mat_init.T).toarray().astype(np.float64)
    e_sim = (ce @ ce.T).astype(np.float64)
    np.fill_diagonal(e_sim, -1.0)
    np.fill_diagonal(t_sim, -1.0)

    def pair_scores(es: np.ndarray, ts: np.ndarray) -> np.ndarray:
        eligible = (es >= merge_emb_cos) & (ts >= merge_lex_cos)
        if hybrid_merge_threshold is not None:
            sc = (1.0 - hybrid_lex_weight) * es + hybrid_lex_weight * ts
            return np.where(eligible & (sc >= hybrid_merge_threshold), sc, -1.0)
        return np.where(eligible, 0.5 * es + 0.5 * ts, -1.0)

    scores = pair_scores(e_sim, t_sim)
    alive = np.ones(m, dtype=bool)

    while True:
        best_flat = int(np.argmax(scores))
        best_val = float(scores.ravel()[best_flat])
        if best_val < 0.0:
            break
        a, b = divmod(best_flat, m)
        if a > b:
            a, b = b, a

        # Merge b into a, deactivate b.
        members[a].extend(members[b])  # type: ignore[union-attr]
        members[b] = None
        alive[b] = False
        scores[b, :] = -1.0
        scores[:, b] = -1.0

        sum_e[a] = sum_e[a] + sum_e[b]
        en = float(np.linalg.norm(sum_e[a]))
        ce[a] = sum_e[a] / en if en > 0 else sum_e[a]

        sum_t[a] = (sum_t[a] + sum_t[b]).tocsr()  # type: ignore[operator]
        sum_t[b] = None
        ct_list[a] = norm_t_row(sum_t[a])  # type: ignore[arg-type]
        ct_list[b] = None

        # Incremental O(m) update of ONLY row/column a against surviving clusters!
        alive_idx = np.flatnonzero(alive)
        if len(alive_idx) < 2:
            break
        new_e = ce[alive_idx] @ ce[a]
        t_alive = sparse.vstack([ct_list[idx] for idx in alive_idx], format="csr")
        new_t = (t_alive @ ct_list[a].T).toarray().ravel()  # type: ignore[union-attr]
        new_sc = pair_scores(new_e, new_t)
        scores[a, :] = -1.0
        scores[:, a] = -1.0
        scores[a, alive_idx] = new_sc
        scores[alive_idx, a] = new_sc
        scores[a, a] = -1.0

    return [np.asarray(mem, dtype=np.int32) for mem in members if mem is not None]


def cpm_agglom_cluster(
    adj: sparse.csr_matrix,
    features: RunFeatures,
    *,
    gamma_cpm: float = 0.04,
    seed: int = 42,
    min_micro_size: int = 10,
    merge_emb_cos: float = 0.65,
    merge_lex_cos: float = 0.28,
    min_size_small: int = 15,
    min_size_large: int = 80,
    min_small_cohesion: float = 0.68,
    reassign_small_micros: bool = True,
    reassign_min_cos: float = 0.65,
) -> np.ndarray:
    """Cluster one window via resolution-free CPM Louvain + exact agglomerative centroid merge + cohesion gate.

    Args:
        adj: Weighted symmetric hybrid SNN/kNN CSR graph `(n, n)`.
        features: Centered embeddings and sparse TF-IDF.
        gamma_cpm: CPM density parameter.
        seed: Random seed.
        min_micro_size: Minimum size of a micro-community before agglomerative merging.
        merge_emb_cos: Minimum centered-embedding centroid cosine to merge two micro-communities.
        merge_lex_cos: Minimum TF-IDF centroid cosine to merge two micro-communities.
        min_size_small: Minimum cluster size for tight small events.
        min_size_large: Minimum cluster size for general/large topics.
        min_small_cohesion: Internal centered-cosine cohesion required for clusters smaller than `min_size_large`.
        reassign_small_micros: If True, attach unclustered docs whose centered cosine to a kept cluster centroid
            exceeds `reassign_min_cos` (recovers fringe posts of large topics without diluting tight small clusters).
        reassign_min_cos: Centered cosine threshold for fringe doc reassignment.

    Returns:
        Integer cluster label per document (`-1` for outlier).
    """

    n = adj.shape[0]
    raw = cpm_communities(adj, gamma_cpm=gamma_cpm, seed=seed)
    by_comm: dict[int, list[int]] = {}
    for idx, cid in enumerate(raw):
        by_comm.setdefault(int(cid), []).append(idx)

    micros = [np.asarray(idxs, dtype=np.int32) for idxs in by_comm.values() if len(idxs) >= min_micro_size]
    merged = agglomerative_merge(micros, features, merge_emb_cos=merge_emb_cos, merge_lex_cos=merge_lex_cos)

    labels = np.full(n, -1, dtype=int)
    kept_cents: list[np.ndarray] = []
    next_id = 0
    for grp in merged:
        sz = len(grp)
        if sz < min_size_small:
            continue
        coh, cent = community_cohesion(features.emb_centered, grp)
        if sz < min_size_large and coh < min_small_cohesion:
            continue
        labels[grp] = next_id
        kept_cents.append(cent)
        next_id += 1

    if reassign_small_micros and kept_cents:
        unassigned = np.flatnonzero(labels < 0)
        if len(unassigned) > 0:
            cmat = np.stack(kept_cents)
            sims = features.emb_centered[unassigned] @ cmat.T
            best_c = np.argmax(sims, axis=1)
            best_s = sims[np.arange(len(unassigned)), best_c]
            take = best_s >= reassign_min_cos
            labels[unassigned[take]] = best_c[take]

    return labels


def divisive_hybrid_cluster(
    adj: sparse.csr_matrix,
    features: RunFeatures,
    *,
    seed: int = 42,
    coarse_gamma: float = 0.5,
    sub_gamma_cpm: float = 0.04,
    sub_min_micro: int = 8,
    merge_emb_cos: float = 0.65,
    merge_lex_cos: float = 0.25,
    min_sub_size: int = 15,
    min_sub_cohesion: float = 0.70,
    keep_remainder_min_size: int = 60,
    min_size_large: int = 80,
) -> np.ndarray:
    """Top-down divisive clustering: coarse Louvain -> local CPM + agglomerative merge -> carve tight sub-events.

    Coarse Louvain (`coarse_gamma=0.5`) keeps all giant topics intact (ARI ~0.88). Inside each coarse
    community, local CPM + lexical-verified agglomerative merging separates distinct sub-events from
    broad containers while automatically re-unifying split pockets of pure large topics.

    Args:
        adj: Weighted symmetric hybrid SNN/kNN graph `(n, n)`.
        features: Centered embeddings and sparse TF-IDF.
        seed: Random seed.
        coarse_gamma: Coarse Louvain resolution.
        sub_gamma_cpm: Local CPM density threshold inside each coarse community.
        sub_min_micro: Minimum local micro-community size before sibling merge.
        merge_emb_cos: Centered embedding centroid cosine floor to re-merge siblings inside a coarse cluster.
        merge_lex_cos: TF-IDF centroid cosine floor to re-merge siblings inside a coarse cluster.
        min_sub_size: Minimum size for a carved sub-event.
        min_sub_cohesion: Minimum internal centered-cosine cohesion for a carved small sub-event.
        keep_remainder_min_size: Minimum size to keep the uncarved loose remainder of a coarse container.
        min_size_large: Size above which a cluster needs no small-cohesion gate.

    Returns:
        Integer cluster labels (`-1` for outlier).
    """

    n = adj.shape[0]
    coarse = louvain_communities(adj, resolution=coarse_gamma, seed=seed)
    by_coarse: dict[int, list[int]] = {}
    for idx, cid in enumerate(coarse):
        by_coarse.setdefault(int(cid), []).append(idx)

    labels = np.full(n, -1, dtype=int)
    next_id = 0

    for _cid, idxs in sorted(by_coarse.items(), key=lambda kv: -len(kv[1])):
        sz = len(idxs)
        if sz < min_sub_size:
            continue
        arr = np.asarray(idxs, dtype=np.int32)
        if sz < min_sub_size * 2:
            coh, _ = community_cohesion(features.emb_centered, arr)
            if coh >= min_sub_cohesion:
                labels[arr] = next_id
                next_id += 1
            continue

        # Run local CPM inside this coarse community.
        sub_adj = adj[arr][:, arr].tocsr()
        sub_raw = cpm_communities(sub_adj, gamma_cpm=sub_gamma_cpm, seed=seed)
        by_sub: dict[int, list[int]] = {}
        for pos, sc in enumerate(sub_raw):
            by_sub.setdefault(int(sc), []).append(pos)

        micros = [arr[np.asarray(p, dtype=np.int32)] for p in by_sub.values() if len(p) >= sub_min_micro]
        if not micros:
            if sz >= min_size_large:
                labels[arr] = next_id
                next_id += 1
            continue

        merged = agglomerative_merge(micros, features, merge_emb_cos=merge_emb_cos, merge_lex_cos=merge_lex_cos)
        if len(merged) == 1:
            # Pure unified topic (e.g. BIGBANG, Organ Donation, Olympia): keep the whole coarse cluster!
            coh, _ = community_cohesion(features.emb_centered, arr)
            if sz >= min_size_large or coh >= min_sub_cohesion:
                labels[arr] = next_id
                next_id += 1
            continue

        # Multiple distinct sub-stories survived lexical+embedding merge: carve tight sub-events, pool loose remainder.
        assigned_mask = np.zeros(sz, dtype=bool)
        pos_of = {int(g): p for p, g in enumerate(arr)}
        carved_any = False
        for grp in sorted(merged, key=lambda g: -len(g)):
            gsz = len(grp)
            if gsz < min_sub_size:
                continue
            coh, _ = community_cohesion(features.emb_centered, grp)
            if gsz >= min_size_large or coh >= min_sub_cohesion:
                labels[grp] = next_id
                next_id += 1
                carved_any = True
                for g in grp:
                    assigned_mask[pos_of[int(g)]] = True

        remainder = arr[~assigned_mask]
        if not carved_any:
            if sz >= min_size_large:
                labels[arr] = next_id
                next_id += 1
        elif len(remainder) >= keep_remainder_min_size:
            labels[remainder] = next_id
            next_id += 1

    return labels


def conductance_agglomerative_merge(
    groups: list[np.ndarray],
    adj: sparse.csr_matrix,
    features: RunFeatures,
    *,
    merge_min_cond: float = 0.11,
    merge_emb_cos: float = 0.58,
    merge_lex_cos: float = 0.18,
    strong_emb_cos: float | None = None,
    strong_lex_cos: float | None = None,
    strong_min_cond: float = 0.05,
) -> list[np.ndarray]:
    """Iteratively merge micro-clusters using dynamic SNN boundary conductance + semantic/lexical verification.

    Two clusters `(a, b)` are merged only when BOTH:
        1. Topological manifold bridge exists: `W(a, b) / min(vol(a), vol(b)) >= merge_min_cond`, AND
        2. Exact recomputed centroids agree semantically (`emb_cos >= merge_emb_cos`) and lexically
           (`lex_cos >= merge_lex_cos`).
    Optional secondary condition allows merging when `(emb_cos >= strong_emb_cos AND lex_cos >= strong_lex_cos
    AND cond >= strong_min_cond)`.

    Super-graph edge weights `W` and cluster volumes `vol` are updated incrementally upon each merge, so
    multi-part large topics naturally accumulate boundary conductance as their core merges while distinct
    small events separated by a density valley stay isolated.

    Args:
        groups: Initial disjoint document index arrays for atomic micro-clusters.
        adj: Symmetric non-negative CSR affinity graph `(n, n)` (e.g. hybrid SNN graph).
        features: Window-centered embeddings and sparse TF-IDF matrix.
        merge_min_cond: Minimum boundary conductance `W(a,b) / min(vol(a), vol(b))` required to merge.
        merge_emb_cos: Minimum centered-embedding centroid cosine required to merge.
        merge_lex_cos: Minimum sparse TF-IDF centroid cosine required to merge.
        strong_emb_cos: Optional higher embedding cosine for secondary relaxed-conductance merge.
        strong_lex_cos: Optional higher lexical cosine for secondary relaxed-conductance merge.
        strong_min_cond: Conductance floor for the optional secondary merge rule.

    Returns:
        List of merged member index arrays.
    """

    m = len(groups)
    if m <= 1:
        return groups

    n = adj.shape[0]
    emb = features.emb_centered
    tfidf = features.tfidf

    # Build m x m super-graph cut matrix W and full-graph cluster volumes.
    node_deg = np.asarray(adj.sum(axis=1)).ravel().astype(np.float64)
    rows_p = np.concatenate(groups).astype(np.int32)
    cols_p = np.concatenate([np.full(len(g), idx, dtype=np.int32) for idx, g in enumerate(groups)])
    proj = sparse.csr_matrix((np.ones(len(rows_p), dtype=np.float32), (rows_p, cols_p)), shape=(n, m))
    W = (proj.T @ adj @ proj).toarray().astype(np.float64)
    np.fill_diagonal(W, 0.0)
    vol = np.array([float(node_deg[g].sum()) for g in groups], dtype=np.float64)

    members: list[list[int] | None] = [list(g) for g in groups]
    sum_e = np.stack([emb[g].sum(axis=0).astype(np.float64) for g in groups])
    enorms = np.linalg.norm(sum_e, axis=1, keepdims=True)
    ce = np.divide(sum_e, enorms, out=np.zeros_like(sum_e), where=enorms > 0)

    # Compute all m TF-IDF group sums in a single sparse matrix multiply (zero dense vocab allocations).
    t_sums_mat = (proj.T @ tfidf).tocsr()
    sum_t: list[sparse.csr_matrix | None] = [t_sums_mat.getrow(i) for i in range(m)]

    def norm_t_row(v: sparse.csr_matrix) -> sparse.csr_matrix:
        nrm = float(np.sqrt(v.multiply(v).sum()))
        return (v * (1.0 / nrm)).tocsr() if nrm > 0 else v

    ct_list: list[sparse.csr_matrix | None] = [norm_t_row(v) for v in sum_t]
    t_mat_init = sparse.vstack(ct_list, format="csr")
    t_sim = (t_mat_init @ t_mat_init.T).toarray().astype(np.float64)
    e_sim = (ce @ ce.T).astype(np.float64)
    np.fill_diagonal(e_sim, -1.0)
    np.fill_diagonal(t_sim, -1.0)

    def calc_cond_matrix(w_mat: np.ndarray, v_vec: np.ndarray) -> np.ndarray:
        denom = np.minimum(v_vec[:, None], v_vec[None, :])
        return np.divide(w_mat, denom, out=np.zeros_like(w_mat), where=denom > 0)

    def pair_scores(cond: np.ndarray, es: np.ndarray, ts: np.ndarray) -> np.ndarray:
        elig = (cond >= merge_min_cond) & (es >= merge_emb_cos) & (ts >= merge_lex_cos)
        if strong_emb_cos is not None and strong_lex_cos is not None:
            elig = elig | ((cond >= strong_min_cond) & (es >= strong_emb_cos) & (ts >= strong_lex_cos))
        return np.where(elig, cond * (0.5 * np.clip(es, 0.0, 1.0) + 0.5 * np.clip(ts, 0.0, 1.0)), -1.0)

    cond_init = calc_cond_matrix(W, vol)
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

        # Merge b into a, deactivate b.
        members[a].extend(members[b])  # type: ignore[union-attr]
        members[b] = None
        alive[b] = False
        scores[b, :] = -1.0
        scores[:, b] = -1.0

        # Exact super-graph cut and volume updates.
        W[a, :] += W[b, :]
        W[:, a] += W[:, b]
        W[a, a] = 0.0
        W[b, :] = 0.0
        W[:, b] = 0.0
        vol[a] += vol[b]
        vol[b] = 0.0

        # Exact centroid updates.
        sum_e[a] = sum_e[a] + sum_e[b]
        en = float(np.linalg.norm(sum_e[a]))
        ce[a] = sum_e[a] / en if en > 0 else sum_e[a]

        sum_t[a] = (sum_t[a] + sum_t[b]).tocsr()  # type: ignore[operator]
        sum_t[b] = None
        ct_list[a] = norm_t_row(sum_t[a])  # type: ignore[arg-type]
        ct_list[b] = None

        alive_idx = np.flatnonzero(alive)
        if len(alive_idx) < 2:
            break

        # Incremental O(m) recomputation of row/col a only.
        denom_a = np.minimum(vol[a], vol[alive_idx])
        w_a = W[a, alive_idx]
        new_cond = np.divide(w_a, denom_a, out=np.zeros_like(w_a), where=denom_a > 0)
        new_e = ce[alive_idx] @ ce[a]
        t_alive = sparse.vstack([ct_list[idx] for idx in alive_idx], format="csr")
        new_t = (t_alive @ ct_list[a].T).toarray().ravel()  # type: ignore[union-attr]
        new_sc = pair_scores(new_cond, new_e, new_t)

        scores[a, :] = -1.0
        scores[:, a] = -1.0
        scores[a, alive_idx] = new_sc
        scores[alive_idx, a] = new_sc
        scores[a, a] = -1.0

    return [np.asarray(mem, dtype=np.int32) for mem in members if mem is not None]


def _cluster_internal_share(adj: sparse.csr_matrix, node_deg: np.ndarray, grp: np.ndarray) -> float:
    """Compute fraction of a cluster's total graph volume that lies strictly inside the cluster."""

    vol = float(node_deg[grp].sum())
    if vol <= 0.0:
        return 0.0
    sub = adj[grp][:, grp]
    return float(sub.sum()) / vol


def cpm_conductance_cluster(
    adj: sparse.csr_matrix,
    features: RunFeatures,
    *,
    gamma_cpm: float = 0.012,
    seed: int = 42,
    min_micro_size: int = 8,
    merge_min_cond: float = 0.11,
    merge_emb_cos: float = 0.58,
    merge_lex_cos: float = 0.18,
    strong_emb_cos: float | None = None,
    strong_lex_cos: float | None = None,
    strong_min_cond: float = 0.05,
    min_size_small: int = 18,
    min_size_large: int = 85,
    min_small_cohesion: float = 0.74,
    min_large_cohesion: float = 0.40,
    adaptive_cohesion: bool = True,
    min_small_internal_share: float = 0.0,
    graph_reassign_min_share: float = 0.0,
    graph_reassign_min_cos: float = 0.65,
) -> np.ndarray:
    """Two-scale clustering: resolution-free CPM -> conductance-guided agglomerative merge -> cohesion gate.

    Args:
        adj: Symmetric non-negative hybrid SNN graph `(n, n)`.
        features: Window-centered embeddings and sparse TF-IDF.
        gamma_cpm: Resolution-free CPM density threshold for atomic micro-clusters.
        seed: Random seed for CPM visitation order.
        min_micro_size: Minimum micro-community size entering conductance merging.
        merge_min_cond: Boundary conductance threshold `W(A,B)/min(vol(A),vol(B))` to merge micro-clusters.
        merge_emb_cos: Centered-embedding centroid cosine floor for merging.
        merge_lex_cos: Sparse TF-IDF centroid cosine floor for merging.
        strong_emb_cos: Optional secondary high-embedding threshold.
        strong_lex_cos: Optional secondary high-lexical threshold.
        strong_min_cond: Conductance floor for secondary merge rule.
        min_size_small: Absolute minimum cluster size for tight small events.
        min_size_large: Size above which a cluster uses `min_large_cohesion`.
        min_small_cohesion: Minimum centered-cosine cohesion at `min_size_small`.
        min_large_cohesion: Minimum centered-cosine cohesion at `>= min_size_large`.
        adaptive_cohesion: If True, linearly interpolates cohesion threshold from `min_small_cohesion`
            at `min_size_small` down to `min_large_cohesion` at `min_size_large`.
        min_small_internal_share: Optional minimum internal SNN volume share for clusters smaller than `min_size_large`.
        graph_reassign_min_share: If > 0, reassign unassigned docs whose graph weight into a kept cluster
            is at least this fraction of their total graph degree (and centered cosine >= `graph_reassign_min_cos`).
        graph_reassign_min_cos: Centered cosine floor for graph-guided fringe reassignment.

    Returns:
        Integer cluster label per document (`-1` for outlier).
    """

    n = adj.shape[0]
    raw = cpm_communities(adj, gamma_cpm=gamma_cpm, seed=seed)
    by_comm: dict[int, list[int]] = {}
    for idx, cid in enumerate(raw):
        by_comm.setdefault(int(cid), []).append(idx)

    micros = [np.asarray(idxs, dtype=np.int32) for idxs in by_comm.values() if len(idxs) >= min_micro_size]
    merged = conductance_agglomerative_merge(
        micros,
        adj,
        features,
        merge_min_cond=merge_min_cond,
        merge_emb_cos=merge_emb_cos,
        merge_lex_cos=merge_lex_cos,
        strong_emb_cos=strong_emb_cos,
        strong_lex_cos=strong_lex_cos,
        strong_min_cond=strong_min_cond,
    )

    node_deg = np.asarray(adj.sum(axis=1)).ravel().astype(np.float64)
    labels = np.full(n, -1, dtype=int)
    kept_cents: list[np.ndarray] = []
    next_id = 0

    for grp in sorted(merged, key=lambda g: -len(g)):
        sz = len(grp)
        if sz < min_size_small:
            continue
        coh, cent = community_cohesion(features.emb_centered, grp)
        if sz < min_size_large:
            if adaptive_cohesion and min_size_large > min_size_small:
                frac = (sz - min_size_small) / float(min_size_large - min_size_small)
                req_coh = min_small_cohesion - frac * (min_small_cohesion - min_large_cohesion)
            else:
                req_coh = min_small_cohesion
            if coh < req_coh:
                continue
            if min_small_internal_share > 0.0:
                ishare = _cluster_internal_share(adj, node_deg, grp)
                if ishare < min_small_internal_share:
                    continue
        elif coh < min_large_cohesion:
            continue
        labels[grp] = next_id
        kept_cents.append(cent)
        next_id += 1

    # Optional graph-guided fringe reassignment: only attaches unassigned nodes that have strong SNN
    # connectivity into a single kept cluster (never pulls disconnected background into tight small events).
    if graph_reassign_min_share > 0.0 and kept_cents:
        unassigned = np.flatnonzero(labels < 0)
        if len(unassigned) > 0:
            k_kept = len(kept_cents)
            assigned_mask = labels >= 0
            assigned_idx = np.flatnonzero(assigned_mask)
            if len(assigned_idx) > 0:
                proj = sparse.csr_matrix(
                    (np.ones(len(assigned_idx), dtype=np.float32), (assigned_idx, labels[assigned_idx])),
                    shape=(n, k_kept),
                )
                w_to_clust = (adj[unassigned] @ proj).toarray()
                u_deg = node_deg[unassigned]
                best_c = np.argmax(w_to_clust, axis=1)
                best_w = w_to_clust[np.arange(len(unassigned)), best_c]
                share = np.divide(best_w, u_deg, out=np.zeros_like(best_w), where=u_deg > 0)
                cmat = np.stack(kept_cents)
                cos_vals = np.einsum("ij,ij->i", features.emb_centered[unassigned], cmat[best_c])
                take = (share >= graph_reassign_min_share) & (cos_vals >= graph_reassign_min_cos)
                labels[unassigned[take]] = best_c[take]

    return labels


def valley_carve_cluster(
    adj: sparse.csr_matrix,
    features: RunFeatures,
    *,
    seed: int = 42,
    coarse_res: float = 0.8,
    coarse_merge_emb: float = 0.82,
    coarse_merge_lex: float = 0.48,
    coarse_merge_cond: float = 0.01,
    sub_gamma_cpm: float = 0.01,
    sub_min_micro: int = 8,
    sub_merge_cond: float = 0.10,
    sub_merge_emb: float = 0.60,
    sub_merge_lex: float = 0.20,
    min_sub_size: int = 16,
    max_carve_share: float = 0.80,
    min_sub_cohesion: float = 0.78,
    max_cond_r: float = 0.070,
    max_emb_r: float = 0.88,
    max_lex_r: float = 0.48,
    min_coarse_keep: int = 50,
    min_coarse_cohesion: float = 0.0,
    keep_remainder_min_size: int = 45,
    min_remainder_cohesion: float = 0.45,
) -> np.ndarray:
    """Two-scale density-valley clustering: Coarse Louvain + Macro Consolidation + Density-Valley Sub-Event Carving.

    Preserves large multi-faceted topics intact at the coarse Louvain scale while isolating small, tight,
    valley-separated events using local resolution-free CPM and one-vs-rest boundary conductance.

    Inside each coarse community `C`, a candidate sub-cluster `S` (from local CPM + light internal conductance
    merging) is carved out as an independent event iff:
        1. Size bounds: `min_sub_size <= |S| <= max_carve_share * |C|` and `|C \\ S| >= min_sub_size`,
        2. Tightness: internal centered-cosine cohesion `coh(S) >= min_sub_cohesion`,
        3. Density valley: one-vs-rest conductance `W_C(S, C\\S) / vol_C(S) <= max_cond_r`, AND
        4. Distinctness from parent: `emb_cos(S, C\\S) <= max_emb_r` and `lex_cos(S, C\\S) <= max_lex_r`.

    Sub-pockets of homogeneous large topics (e.g. BIGBANG, Organ Donation, Olympia) have high one-vs-rest
    conductance AND high semantic/lexical overlap with the rest of their parent, so they remain unified.
    Background containers retain their uncarved remainder, preventing cross-run ID hijacking.

    Args:
        adj: Symmetric non-negative hybrid SNN graph `(n, n)`.
        features: Window-centered embeddings and sparse TF-IDF features.
        seed: Random seed for Louvain and local CPM.
        coarse_res: Resolution gamma for global Coarse Louvain.
        coarse_merge_emb: Centered-embedding cosine floor to re-unify split coarse halves of huge topics.
        coarse_merge_lex: TF-IDF cosine floor to re-unify split coarse halves of huge topics.
        coarse_merge_cond: Minimum boundary conductance between coarse halves to re-unify.
        sub_gamma_cpm: Local resolution-free CPM density threshold inside each coarse community.
        sub_min_micro: Minimum local CPM micro-cluster size.
        sub_merge_cond: Local conductance threshold to unify sibling micro-pieces inside a coarse community.
        sub_merge_emb: Local embedding cosine floor for internal micro-merge.
        sub_merge_lex: Local lexical cosine floor for internal micro-merge.
        min_sub_size: Minimum documents for a carved sub-event or small standalone cluster.
        max_carve_share: Maximum fraction of a coarse cluster a single carved sub-event may take.
        min_sub_cohesion: Minimum internal centered-cosine cohesion for a carved sub-event or small standalone cluster.
        max_cond_r: Maximum one-vs-rest conductance `W_C(S, R) / vol_C(S)` for a valley-separated sub-event.
        max_emb_r: Maximum centered-embedding cosine between `S` and `R = C \\ S` to carve.
        max_lex_r: Maximum sparse TF-IDF cosine between `S` and `R = C \\ S` to carve.
        min_coarse_keep: Size threshold above which an uncarved coarse cluster is kept using `min_coarse_cohesion`.
        min_coarse_cohesion: Minimum internal centered-cosine cohesion for keeping a large coarse cluster
            (drops diffuse multi-topic garbage soup while still allowing tight sub-events inside to be carved).
        keep_remainder_min_size: Minimum size for keeping a coarse container's uncarved remainder.
        min_remainder_cohesion: Minimum cohesion for keeping a coarse container's remainder.

    Returns:
        Integer cluster labels (`-1` for outlier).
    """

    n = adj.shape[0]
    if n == 0:
        return np.zeros(0, dtype=int)

    # Stage 1: Coarse Louvain + optional macro consolidation of split giant topics.
    coarse_raw = louvain_communities(adj, resolution=coarse_res, seed=seed)
    by_coarse: dict[int, list[int]] = {}
    for idx, cid in enumerate(coarse_raw):
        by_coarse.setdefault(int(cid), []).append(idx)

    coarse_groups = [np.asarray(idxs, dtype=np.int32) for idxs in by_coarse.values() if len(idxs) >= min_sub_size]
    if coarse_merge_emb < 1.0 and len(coarse_groups) >= 2:
        coarse_groups = conductance_agglomerative_merge(
            coarse_groups,
            adj,
            features,
            merge_min_cond=coarse_merge_cond,
            merge_emb_cos=coarse_merge_emb,
            merge_lex_cos=coarse_merge_lex,
        )

    labels = np.full(n, -1, dtype=int)
    next_id = 0

    def _keep_whole(arr_sub: np.ndarray) -> bool:
        coh_w, _ = community_cohesion(features.emb_centered, arr_sub)
        if len(arr_sub) >= min_coarse_keep:
            return coh_w >= min_coarse_cohesion
        return coh_w >= min_sub_cohesion

    # Stage 2: Inspect each coarse community and carve ONLY tight, density-valley-separated sub-events.
    for arr in sorted(coarse_groups, key=lambda g: -len(g)):
        sz = len(arr)
        if sz < min_sub_size * 2:
            if _keep_whole(arr):
                labels[arr] = next_id
                next_id += 1
            continue

        sub_adj = adj[arr][:, arr].tocsr()
        sub_deg = np.asarray(sub_adj.sum(axis=1)).ravel().astype(np.float64)
        sub_raw = cpm_communities(sub_adj, gamma_cpm=sub_gamma_cpm, seed=seed)
        by_sub: dict[int, list[int]] = {}
        for pos, sc in enumerate(sub_raw):
            by_sub.setdefault(int(sc), []).append(pos)

        loc_micros = [np.asarray(p, dtype=np.int32) for p in by_sub.values() if len(p) >= sub_min_micro]
        if len(loc_micros) <= 1:
            if _keep_whole(arr):
                labels[arr] = next_id
                next_id += 1
            continue

        sub_feats = RunFeatures(emb_centered=features.emb_centered[arr], tfidf=features.tfidf[arr])
        loc_merged = conductance_agglomerative_merge(
            loc_micros,
            sub_adj,
            sub_feats,
            merge_min_cond=sub_merge_cond,
            merge_emb_cos=sub_merge_emb,
            merge_lex_cos=sub_merge_lex,
        )
        if len(loc_merged) <= 1:
            if _keep_whole(arr):
                labels[arr] = next_id
                next_id += 1
            continue

        all_pos = set(range(sz))
        total_tfidf = sparse.csr_matrix(sub_feats.tfidf.sum(axis=0))

        carved_groups: list[np.ndarray] = []
        carved_mask = np.zeros(sz, dtype=bool)
        for loc_s in sorted(loc_merged, key=lambda g: -len(g)):
            gsz = len(loc_s)
            if gsz < min_sub_size or gsz > int(max_carve_share * sz) or (sz - gsz) < min_sub_size:
                continue
            coh_s, cent_s = community_cohesion(sub_feats.emb_centered, loc_s)
            if coh_s < min_sub_cohesion:
                continue

            loc_r = np.asarray(sorted(all_pos - set(loc_s.tolist())), dtype=np.int32)
            vol_s = float(sub_deg[loc_s].sum())
            if vol_s <= 0.0:
                cond_sr = 0.0
            else:
                cut_sr = float(sub_adj[loc_s][:, loc_r].sum())
                cond_sr = cut_sr / vol_s
            if cond_sr > max_cond_r:
                continue

            _, cent_r = community_cohesion(sub_feats.emb_centered, loc_r)
            emb_sr = float(cent_s @ cent_r)
            if emb_sr > max_emb_r:
                continue

            ts = sparse.csr_matrix(sub_feats.tfidf[loc_s].sum(axis=0))
            tr = (total_tfidf - ts).tocsr()
            nts = float(np.sqrt(ts.multiply(ts).sum()))
            ntr = float(np.sqrt(tr.multiply(tr).sum()))
            lex_sr = float((ts @ tr.T)[0, 0] / (nts * ntr)) if (nts > 0.0 and ntr > 0.0) else 0.0
            if lex_sr > max_lex_r:
                continue

            carved_groups.append(arr[loc_s])
            carved_mask[loc_s] = True

        if not carved_groups:
            if _keep_whole(arr):
                labels[arr] = next_id
                next_id += 1
            continue

        for grp in carved_groups:
            labels[grp] = next_id
            next_id += 1

        remainder = arr[~carved_mask]
        if len(remainder) >= keep_remainder_min_size:
            coh_r, _ = community_cohesion(features.emb_centered, remainder)
            if coh_r >= min_remainder_cohesion:
                labels[remainder] = next_id
                next_id += 1
        elif len(remainder) >= min_sub_size:
            coh_r, _ = community_cohesion(features.emb_centered, remainder)
            if coh_r >= min_sub_cohesion:
                labels[remainder] = next_id
                next_id += 1

    return labels
