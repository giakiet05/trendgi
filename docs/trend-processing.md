# Data processing and retention rules

Reviewed against the v0.9.13 implementation on 2026-12-08. These rules describe current data boundaries. They replace provisional streaming and retention proposals in the earlier notes.

## 1. Raw storage and analytical eligibility

A contract-valid event is stored even when its post is old, short, low-engagement or unsuitable for clustering. Invalid JSON/contracts are rejected with reason counters and Kafka coordinates for diagnosis. Accepted raw observations remain separate from derived documents and analytical selection.

- [Raw contract](trend-data.md): source event representation.
- [Pipeline guide](pipeline-walkthrough.md): execution order and step outputs.
- [Trend model](trend.md): detection, lifecycle and identity.

## 2. Kafka retention and offsets

Reading an event does not delete it. Raw topics use time-based deletion rather than item-key compaction because repeated observations of one item are meaningful.

The local Kafka initializer reads `KAFKA_RAW_RETENTION_MS`; its checked-in default is 14 days (`1209600000` ms), and `-1` disables time-based expiry. This is a local Compose default, not proof of the current broker configuration on a remote deployment. The five raw topics are `raw-threads`, `raw-tiktok`, `raw-youtube`, `raw-news` and `raw-facebook`; `source-health` is operational output.

The Backend seals half-open ranges `[start_offset, end_offset)` into `pipeline_runs`. Successful INGEST ranges determine the next start; a failed run does not advance that durable barrier. The Processor uses bounded batch reads, not consumer-group offsets or a streaming watermark. Expired unread data cannot be recovered from Kafka after retention removes it. Backlog reporting distinguishes retained pending data and expired gaps.

MongoDB retention and backups are independent. Every accepted event is persisted in `item_observations`; rejected events are not automatically copied there. See [backup and restore](backup-runbook.md).

## 3. Identity and repeated observations

| Object | Stable identity / purpose |
| --- | --- |
| Content item | `(source, external_id)`; summary ID is deterministic |
| Observation | A collected event with its Kafka coordinates and source event identity |
| Document | `(content_item_id, preprocessing_version)` |
| Embedding | Document/text identity plus selected encoder profile |
| Run document / cluster / assignment | Frozen analytical input and results belonging to a run |
| Topic | Identity continued across runs by the configured matcher |
| Trend | Event episode followed separately from its topic container |

Ingestion enforces unique Kafka coordinates and item identity. Retrying sealed input reuses deterministic identities instead of inventing a new item for each replay. This is application idempotency, not an atomic transaction spanning Kafka, every MongoDB write and the whole pipeline.

Metrics remain observations. Missing metrics are unavailable, not zero; repeated crawls do not create new posts. Cross-source copies are not automatically independent evidence.

## 4. Three timestamps

| Timestamp | Meaning |
| --- | --- |
| `published_at` | Original publication time; places content in analytical windows |
| `collected_at` | Time this observation was collected; audits freshness and selects observation history |
| `metrics.observed_at` | Time the source metrics were observed |

An old article collected today does not become a new article. The summary takes the first non-null publication timestamp in deterministic observation order; conflicting later values remain in raw history and are reported. Document construction selects the latest observation by collection time with deterministic Kafka-coordinate tie-breaking.

## 5. Versioned documents and enrichment

The current code's preprocessing version is `v3`, declared in [compose.py](../apps/processor/src/trend_processor/preprocessing/compose.py). Changing text-generation rules requires a version bump. Raw observations are preserved; HTML/entity/whitespace cleanup, hashtag handling and junk flags affect the derived analysis text.

A latest observation's empty title/text is a real observation, not an invitation to borrow old content. A successful transcript may be borrowed from older observations when the latest transcript is unavailable; the document records its provenance. OCR is keyed by media/engine identity and can contribute its own text part. Comment enrichment is stored separately and remains source/configuration dependent.

The default and alternative composition recipes are versioned in [the recipe catalog](../apps/server/internal/pipeline/model/compose_recipes.json). A run may recompose stored parts without changing the raw event. Missing required parts are counted, not silently fabricated. See [selection rules](../apps/processor/src/trend_processor/preprocessing/selection.py).

## 6. Selection at evaluation time

`SELECT_DOCUMENTS` freezes `run_documents` for the current preprocessing version and publication window ending at T. Configured source filters, seed-only discovery, junk exclusions and composition recipes affect this population. Keyword-query relevance is evaluated separately after embedding.

The checked-in Compose starting values are a 30-day `max_item_age`, a 7-day cluster window and a 6-hour trend window. The actual authority is the run's parameter snapshot, which may come from persisted configuration and overrides. Do not apply those values as raw-event admission rules or database deletion rules.

`source_max_share` can cap a dominant platform during selection. The implementation uses deterministic item hashing so repeated windows do not randomly replace their sample. It preserves raw records and records per-source excluded counts. With too few sources, an infeasible cap is relaxed by the implementation rather than emptying the corpus. The checked-in Compose value is `0.5`; a run can explicitly disable it.

## 7. Baseline observability and backtests

A topic being large is not enough to call it a trend. Detection compares activity with the same daily slots in prior days and checks publication-volume coverage of those slots. Thin or missing baseline history is unavailable evidence; other definitively failed gates can still reject a candidate. The result and gate reasons must be inspected together.

A backtest freezes its Processing parameters and uses its namespace, but does not clone the corpus or the worker's software environment. Existing retrospective evaluation uses stored `published_at` content, including posts collected after T. It is not a causal simulation of what the system knew at T. Compare algorithms against the same corpus and code revision, and identify provider/cache effects separately.

## 8. Reprocess, retry and cleanup

REPROCESS rebuilds derived documents from accepted observations for a selected last-seen window. EVALUATE runs Processing at a selected T. Neither implies a fresh source crawl.

An identical resend retains the same attempt/job identity. An explicit retry creates a new attempt over sealed input. Idempotent output writes and existing snapshot guards protect replay; do not infer successful completion from a timeout or launch a replacement execution blindly.

MongoDB/media deletion is an explicit operational decision. Age limits used by analytics do not authorize deleting evidence. Backup cleanup applies separate remote-copy and open-trend protection rules; restore requires explicit confirmation.

## Implementation references

- [Index and collection definitions](../apps/processor/src/trend_processor/storage/mongo.py).
- [Document selection](../apps/processor/src/trend_processor/steps/select_documents.py), [source-share cap](../apps/processor/src/trend_processor/processing/source_balance.py).
- [Detection](../apps/processor/src/trend_processor/processing/detection.py), [parameter schemas](../apps/processor/src/trend_processor/worker/schemas.py).
- [Backend pipeline model](../apps/server/internal/pipeline/model/run.go), [local Kafka initialization](../deploy/compose.dev.yaml).
