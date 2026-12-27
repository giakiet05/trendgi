# Run Cluster Map: behavior and validation

> Since ADR-0056 (2026-12-24) there is one clustering method. The Macro view, carved flags, lineage and the `backfill-cluster-map` command below were removed with Valley Carve; the map shows final clusters only. A map is deleted with the other run details after 7 days. The rest of this page is the record of the original implementation.

Implementation guide and dated verification records, consolidated on 2026-12-08. The earlier handoff has been folded into this guide. The map is an optional run artifact produced by the Processor, served by the Backend and displayed by the admin web; it does not change clustering or matching decisions. Original implementation baseline: `dev` at `988b2a7`.

## Behavior

- Optional map generation follows `write_run_clusters` in `CLUSTER_DOCUMENTS`. Projection/storage failures log a warning without failing the clustering step.
- Macro labels and carved flags follow document positions through fragment consolidation and BERTopic renumbering. A final cluster can retain several macro origins. Stage capture does not change clustering RNG or traversal.
- Sampling has a hard 2,500-point cap. Clusters of at most 80 members have priority and are retained completely when their combined population fits. Otherwise capacity is allocated proportionally within that tier; remaining capacity is shared proportionally among large clusters and outliers. Full counts remain separate from sampled counts.
- UMAP is the default display projection. Maps save both PCA and UMAP coordinates for the same sampled posts; the Dashboard switches between them locally without another request. UMAP failures fall back to PCA. Neither projection affects processing, matching or trends.
- The API returns actual run-scoped topic assignments, including clusters split among topics. Names/coherence/scope come from `topic_analyses` at or before the run evaluation time and recorded no later than its finish. Reused analyses identify their original run. Current names, manual overrides and analyses do not replace missing historical records; the fallback is this run's cluster keywords. Trend state comes from this exact run's `trend_observations`.
- Matching/analysis/trend metadata becomes available after the corresponding step completes. Active-run maps refresh every five seconds.

## Dashboard

Exactly two outer tabs are present: **Pipeline run** and **Visualization**. The first retains the original sidebar, summary, steps, logs, attempts and controls. The second uses `?view=visualization`; the independent `step` parameter preserves the selected step on return. Legacy `?step=visualization` URLs remain readable.

The map supports Macro/Final views, zoom/pan/reset, hover, selection, carved highlighting, outliers and focusing a selection. Selection preserves final/macro identity across stage changes, including multiple origins. Search matches Topic names, c-TF-IDF keywords, IDs and sampled previews, with accent-insensitive Vietnamese matching.

Counts use explicit `posts`/`post` in EN and `bài` in VI; `#` separates cluster IDs from population sizes. Outliers are named separately and excluded from cluster totals. The Open visualization action sits inside the clustering step header beside the navigation controls. Layout, labels and colors support EN/VI and light/dark themes without added frontend dependencies.

The visualization workspace places the searchable cluster directory on the left, the map in the center and a narrower detail panel on the right. Directory and details scroll independently within the workspace. Container queries move details below the directory/map on narrower panels and stack all three on phones. The canvas observes both dimensions of its container. Shared Dashboard dimensions use rem units with a 90% root font size, reducing typography and spacing across pages while retaining viewport-relative widths and responsive breakpoints.

Compact-layout validation (2026-12-04): Docker typecheck, ESLint, all 269 Dashboard tests across 40 files and the production build passed. Component coverage verifies sidebar search/selection, topic links, retained selection and a single map request. The deployed Dashboard returned HTTP 200 and passed its container health check. Configuration/history hashes stayed identical; only the Dashboard container identity/start time changed, with Server, Processor and scraper containers unchanged. The chat's browser connection was unavailable, so desktop/mobile visual rendering and independent scrolling have not been verified interactively for this layout.

## Backfill

Execute inside the configured Processor container with the updated source:

```sh
python -m trend_processor backfill-cluster-map --run-id <run_id>
python -m trend_processor backfill-cluster-map --run-id <run_id> --replay-stages
python -m trend_processor backfill-cluster-map --run-id <run_id> --projection umap_2d
python -m trend_processor backfill-cluster-map --run-id <run_id> --update-projections
```

Backfill reads stored labels/vectors and writes only `run_cluster_maps`. It prefers the encoder recorded on run centroids over today's worker default. Replay invokes neither the encoder nor LLM: it recomputes clustering and must reproduce the stored partition up to a bijective label renumbering, including identical outliers, before writing lineage.

`--update-projections` upgrades an existing map using only its sampled documents' stored vectors. It preserves the original projection exactly, all previews, labels, macro lineage, population counts and creation time. The write is conditional on the original map remaining unchanged. It never replays clustering or calls an encoder/LLM; it cannot be combined with `--replay-stages`.

Projection selector validation (2026-12-04): Dashboard typecheck, lint, 268 tests and production build passed in Docker. Processor's full 397-test unit suite and the real-Mongo clustering/map integration test passed; Ruff passed for the changed Python files. Server pipeline packages passed against a disposable MongoDB, including dual-layout BSON/JSON serialization; `go vet` and the server build passed. Browser verification confirmed UMAP as the initial selection, local switching to PCA and back, and retention of the selected cluster across both clustering stages.

The local historical upgrade verified all 1,027 maps and 2,305,165 sampled documents: both coordinate layouts are available, UMAP is the default, and semantic BSON fingerprints excluding display coordinates remained identical. Pipeline-run metadata hashes, processing configuration/history, and scraper container identities/start times/statuses remained unchanged. Only Server, Dashboard and Processor were recreated with the new images; all three passed health checks. No clustering replay, encoder call or LLM analysis was performed for this upgrade.

Preserve the historical worker's numeric runtime/thread settings. Forcing BLAS to one thread changed the first verification partition; the worker's unchanged defaults reproduced it exactly. Missing historical text/vector snapshots, overwritten analysis history or code drift can prevent full historical reconstruction. A final-only map remains valid when lineage cannot be verified.

## Real-data evidence

Namespace: `bt-66k-v09-valley-carve-dedup`. Run: `01a23ade-1a6e-7aad-854f-0dff770a80e3`, evaluated `2026-11-03T05:00:00Z`.

- 17,296 documents, 2,500 sampled. Replay matched every stored membership/outlier before saving lineage; saved points were checked against `run_documents`.
- ECCO: final cluster 61, all 26 posts sampled, carved from macro 25 (252 posts). Sibling cluster 22 contains 226 posts.
- Historical metadata: `ECCO Việt Nam giải thể nhà máy Bàu Bàng`, `COHERENT`, `EVENT`, Trend `CANDIDATE`. Today's differently named Topic and `PEAKED` Trend are not substituted. Endpoint response was approximately 0.56 seconds on this run.
- Map builder wall time on the real sample: PCA 2.896 seconds, UMAP 18.996 seconds. These include map construction, not isolated projection CPU time.
- Saved BSON: 801,129 bytes. The handoff's 150–250 KB estimate is not met by the explicit per-point schema with 120-character Vietnamese previews. Storage remains bounded by sampling; no small-cluster points were silently omitted to meet that estimate.

## Validation

All checks ran in Docker with project tooling. No application dependencies were added and no LLM/embedding service was called.

- Processor: all 390 unit tests passed. A real-Mongo map-step integration test passed for map persistence and injected nonfatal projection failure. Suites use the repository's standard-library `unittest` runner rather than adding pytest solely for the handoff example.
- Server: `go test ./...` passed against an isolated MongoDB. Added tests cover the 200/404 API envelopes, historical/reused/future/late analyses, incomplete phases, split topic ownership, exact-run Trend state and scoped cleanup.
- Dashboard: typecheck, ESLint, all 259 tests across 39 files and production build passed. Full-suite execution used `--maxWorkers=2` after an unrestricted run timed out an existing manual-actions test; assertions and timeouts were not relaxed.
- Browser checks used the real run and covered the original pipeline interface, exactly two tabs, preserved step/cluster selections, search, focus, themes/languages, header action placement, and `Macro cluster #12 · 538 posts` / `Cụm Macro #12 · 538 bài`.

Known base-branch failure: `test_trend_processing.ProcessingIntegrationTests.test_processing_over_two_evaluations` fails at line 279 with analyzed/coherent topic counts `(2,2)` instead of `(3,3)`. The same failure was reproduced using a clean `git archive HEAD` of base `988b2a7` in the same Docker runtime, without Cluster Map changes. The dedicated map integration passes independently; the unrelated expectation was not changed.

## Local review runtime

A temporary read-only Go harness inside the existing Processor container serves real run/map/log data at port 8089, without starting workers or schedules. A separate preview Dashboard is exposed at `127.0.0.1:3107`. Its local principal is synthetic; payloads come from the real database. This is review infrastructure, not a production authentication change or deployment. Main application containers were not restarted. The isolated Mongo test container is stopped after checks.

Task-host logs include `/tmp/cluster-map-python-unit.log`, `/tmp/cluster-map-python-integration.log`, `/tmp/cluster-map-upgrade-go-full.log`, `/tmp/cluster-map-counts-header.log` and `/tmp/cluster-map-baseline-head.log`. Browser evidence includes `/tmp/cluster-map-header-action.jpg` and `/tmp/cluster-map-count-units.jpg`. These temporary review artifacts are not repository dependencies.

## Pre-merge lint

Changed Processor files pass Ruff 0.17.5 after import-only cleanup. Whole-project Ruff still reports five findings in unchanged `trend_analysis.py`, backtest config tests, story-fragment tests and topic-analysis tests. `go vet ./...` passes; the pinned golangci-lint reports four existing staticcheck findings in unchanged `internal/notify/sender.go` and `internal/notify/service.go`. These files were compared against `origin/dev` and have no differences in this change. The repository intentionally has no PR/dev CI trigger; its pipeline runs only for main pushes, release tags or manual dispatch.
