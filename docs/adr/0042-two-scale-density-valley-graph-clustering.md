# ADR-0042: Two-Scale Density-Valley Graph Clustering and SmartMatch Guards

- **Status:** Superseded by [ADR-0056](0056-topic-centred-pipeline.md) (2026-12-24)
- **Date:** 2026-12-03
- **Related:** ADR-0026 (merge guard), ADR-0036 (burst pass & dimension reduction), [topic-trend-research/REPORT.md](../../experiments/lab/reports/topic-trend-research/REPORT.md)

## Context

In the production UMAP 5D + HDBSCAN (`min_cluster_size=100`) pipeline, small short-lived events (40–399 posts, e.g. `ecco`, `laos_na_visit`, `a2_prison_escape`, `binance_hack`, `learjet`) are systematically swallowed into broad container clusters (0/7 small/medium labels pass purity on the 59-run benchmark). Lowering `min_cluster_size` to 50 or enabling the burst pass (ADR-0036) raises false positives, fragments large topics (`ARI 0.706 -> 0.672`), and still fails cross-run identity preservation because `MATCH_TOPICS` either re-joins split events into containers or lets a newly emerged small event hijack the container's topic ID.

Diagnostic neighborhood measurements (`diagnose_data.py`) showed that the 1024-D embeddings themselves are not the bottleneck: UMAP 5D collapses small-event $k$-NN purity by 10–27 percentage points (`ecco 0.645 -> 0.915`, `laos_na_visit 0.730 -> 0.962`, `binance_hack 0.682 -> 0.833`), whereas window-centered 1024-D cosine combined with sparse TF-IDF from stored `keyword_tokens` cleanly separates all 14 benchmark labels (`0.833–0.984` $k$-NN purity).

## Decision

Add an opt-in clustering and matching mode (`clustering_method="valley_carve"`) alongside `"hdbscan"` (kept as the backward-compatible default until confirmed by a full LLM backtest) with zero database schema, dashboard UI, or Python dependency changes:

1. **Two-Scale Density-Valley Graph Clustering (`processing/graph_clustering.py`):**
   - Build a memory-bounded (`block_size=512`) exact top-$k$ (`k=20`, `sim_min=0.35`) hybrid similarity graph combining window-centered 1024-D cosine (`0.65`) and sparse sublinear TF-IDF cosine (`0.35`) from `keyword_tokens`, weighted by Shared Nearest Neighbors (SNN).
   - **Stage 1 (Macro):** Run multi-level Louvain (`resolution=0.8`) and exact centroid-recomputing conductance agglomerative consolidation (`emb>=0.82`, `lex>=0.48`) to keep large topics unified (`fragments=1` across all 7 large benchmark labels).
   - **Stage 2 (Carving):** Inside each coarse community, run resolution-free Constant Potts Model (CPM, `gamma_cpm=0.02`) plus internal conductance merging and carve out a sub-cluster only when it passes size (`>=18`), cohesion (`>=0.81`), and one-vs-rest density-valley gates (`conductance<=0.070`, `emb_cos<=0.88`, `lex_cos<=0.48`). Uncarved coarse clusters and remainders pass cohesion gates (`0.58` / `0.45`) to drop diffuse noise soup.
2. **SmartMatch Guards (`processing/matching.py`, `steps/match_topics.py`):**
   - `topic_match_min_topic_share` (`0.25` for `valley_carve`): hard two-sided continuation floor preventing a small carved cluster from hijacking a broad container topic's ID.
   - `topic_join_min_lex_cos` (`0.30` for `valley_carve`): lexical top-term cosine gate on `join_split_clusters` preventing distinct carved events from being re-joined into containers while allowing genuine large-topic splits to re-unify.
   - `topic_guard_drop_remnant_below` (`15` for `valley_carve`): drops tiny residual remnants left behind by `guard_merged_clusters` to outliers.
   - Fix latent bug in `guard_merged_clusters` (`matching.py:377`) so `trend_min_items=0` strictly disables the single-topic trending override.

## Consequences

- **Benchmark impact (59 runs, 3 seeds, exact full-matrix, flat-volume corpus):** Expectations met jumps from `70.91%` to **`84.24%`** (`+13.33` pts), `all_met` from `3.67` to **`7.33/14`**, ARI from `0.706` to **`0.867`**, no-LLM false positives drop from `3.67` to **`2.67`**, small/medium label purity jumps from `0.3/7` to **`6.0/7`**, and `ecco` opens a dedicated 90%-pure trend at `03/11 05:00Z` on 3/3 seeds with 0 regressions across all 7 large labels.
- **Full 34k corpus & Learjet:** `78.18%` expectations met (`+11.52` pts vs `mcs=100`), Learjet opens 1 clean trend on 3/3 seeds (`0.96` coverage, `0` outliers, `0` orphan runs).
- **Full LLM backtest confirmation (`bt-66k-v09-valley-carve`, 59 runs, 39.6 min):** `78.18%` expectations met (`+9.09` pts over `bt-66k-v08-episode`'s `69.09%`), `ARI = 0.8690` (`+0.0031`), `NMI = 0.8474` (`+0.0065`), ECCO opened at `03/11 05:00Z` with title `"ECCO Việt Nam giải thể nhà máy Bàu Bàng"` (`purity = 0.711`, `coverage = 0.861`, `fragments = 1`), Learjet opened cleanly as `"Tai nạn Learjet 60 ở Florida khiến 9 người chết"`, and all 6 non-tracked trends were genuine real-world events (`0/22` container/noise FPs). Promoted to the default deploy configuration in `deploy/compose.yaml` (`clustering_method="valley_carve"`, `topic_match_min_topic_share=0.25`, `topic_join_min_cos=0.55`, `topic_join_min_lex_cos=0.30`, `topic_guard_drop_remnant_below=15`).
- **Resource & LLM cost:** On a `--cpus=4 --memory=3g` container at peak window size (`19,904` docs), cold-start clustering takes **`28.12s`** and **`826 MB` RSS** (`960 MB` cgroup peak); actual LLM usage on 59 runs was `3.01M` input tokens for `ANALYZE_TOPICS` (`1.15x` `bt-66k-v08-episode`) plus `0.28M` for `ANALYZE_TRENDS`.
- **Rollback:** Setting `clustering_method="hdbscan"` (with the three new matching parameters at `0` / unset) immediately restores the previous UMAP + HDBSCAN pipeline with zero migration.

## Duplicate-satellite correction (2026-12-03)

Copied same-story pockets can survive as separate coarse groups or be carved from an unrelated coarse remainder. After valley clustering, the production path now consolidates a satellite only when at least half its original members are excess normalized exact copies and its original centered/lexical centroids meet `.79/.25` against an eligible original anchor. The largest eligible anchor wins; centroids stay frozen to avoid transitive bridging. Graph construction, `.88` carving gate, original document counts, outliers, SmartMatch and lifecycle rules remain intact.

On clean offline replay (59 windows × 3 seeds × full/flat corpora), organ-donation trend openings fall from `3/3/4` and `3/3/3` to `1/1/1` in both corpora. All 13 other labeled events retain exactly their baseline metrics. The correction passes 371 Processor unit tests; a cold 19,904-document window uses 16.60 seconds and 668.57 MiB peak RSS under 4 CPUs / 3 GiB. [The follow-up report](../../experiments/lab/reports/topic-trend-research/SUBTREND-DEDUP.md) records ablations, source hashes, the pre-existing full-corpus ECCO seed-43 floor miss, and the distinction between clean replay and existing live histories. No LLM rerun or live data migration is implied.
