# ADR-0050: Spark-Distributed Two-Scale Density-Valley Graph Clustering (Milestone 3A)

- **Status:** Superseded by [ADR-0056](0056-topic-centred-pipeline.md) (2026-12-24)
- **Date:** 2026-12-07
- **Deciders:** Gia Kiet
- **Related:** ADR-0042 (Two-Scale Density-Valley Graph Clustering), `docs/v0.9.1-plan.md`

## Context

Prior to v0.9.1, Apache Spark in `trend-processor` only executed preprocessing steps (`STORE_OBSERVATIONS` and `BUILD_DOCUMENTS`). The heaviest computational and memory stage — `CLUSTER_DOCUMENTS` (`valley_carve`) — ran on a single node using NumPy/SciPy/Numba, requiring full `(n, d)` embeddings, sparse TF-IDF matrices, and block-vs-all $O(n^2)$ hybrid similarity computation inside one process.

Replacing UMAP + HDBSCAN with graph-based `valley_carve` (ADR-0042) opened a clean path to distribute feature preparation, hybrid top-k/SNN graph construction, and independent per-macro CPM carving across a multi-host Spark Standalone cluster.

## Decision

1. **Preserve the single-node baseline and introduce a modular Spark path** under `apps/processor/src/trend_processor/processing/spark_clustering/`:
   - **Phase 1 (`features.py`):** Distributed L2-normalized embedding centering via global mean broadcast and exact scikit-learn-compatible global TF-IDF (`min_df`, `max_df`, `max_features`, `sublinear_tf=True`, L2 norm) stored as `MEMORY_AND_DISK`-persisted `FeatureBlock` partitions.
   - **Phase 2 (`graph.py`):** Symmetric upper-triangular block-pair (`i <= j`) hybrid similarity scoring (halving pair compute), deterministic global top-k reduction (`(-score, doc_id)` tie-break), and distributed SNN overlap weighting via neighbor-list joins.
   - **Phase 3 (`macro.py` — Milestone 3A):** Collect only the sparse symmetric SNN graph to the driver for `louvain_communities` and `conductance_agglomerative_merge`, while aggregating per-coarse-group embedding and TF-IDF sums on Spark executors (`precomputed_sums`) so the driver never materializes full document feature matrices.
   - **Phase 4 (`carving.py`):** Repartition intra-macro edges and feature slices by `macro_id` via `cogroup`, running the shared `carve_macro_group` helper in parallel across executors, followed by distributed per-cluster sum aggregation for `merge_repeated_story_fragments`.
2. **Automatic engine selection with explicit overrides (`PROCESSOR_CLUSTERING_ENGINE`):**
   - `auto` (default): Uses Spark when `clustering_method == "valley_carve"`, `SPARK_MASTER` is non-local, and `n_docs >= PROCESSOR_SPARK_CLUSTERING_MIN_DOCS` (default `5000`); otherwise falls back to the single-node baseline.
   - `spark` / `local`: Force either engine for controlled benchmarks, correctness parity checks, and thesis demonstrations.

## Consequences

### Positive
- Eliminates full `(n, d)` feature matrix and $O(n^2)$ all-pairs hybrid top-k computation from the driver.
- Preserves exact sequential semantics of `louvain_communities` and `conductance_agglomerative_merge` with zero quality regression (ARI = 1.0 against single-node baseline).
- Reuses `carve_macro_group` directly between single-node and Spark paths (DRY, zero algorithm drift).

### Limitations & Trade-offs
- **Milestone 3A driver bound:** Collecting the sparse SNN graph (`~20 * n` undirected edges) to the driver is viable up to several hundred thousand documents (~60–100 MB at 200k docs), but does not eliminate driver memory bounds if a future window produces a graph exceeding driver RAM.
- **Macro skew:** Each macro community is carved inside a single Spark task; an unusually large macro is logged with a warning (`max_macro_warn_docs`) and would require Milestone 3B (distributed Louvain/CPM) if it exceeds worker RAM.
- **Small-window overhead:** On small windows or WAN-relayed workers, Spark scheduling and network transfer can outweigh local NumPy speed; `auto` mode avoids this penalty in production.
