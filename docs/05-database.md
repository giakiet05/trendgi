# Database Design: Vietnamese Social Media Trend Analysis

> Status: In review · Updated: 2026-10-13  
> Sources: [SRS](02-srs.md), [SAD](03-architecture.md), [API](04-api.md)  
> Database: MongoDB Community 7.0+, single-node replica set  
> Migration approach: ordered, idempotent deployment migrations

The five collections and their physical fields below are the persistence contract. Embedded objects are part of their parent collection. API response objects are projections, not database documents. The section numbers used by [tasks](06-tasks.md) stay stable.

## 1. Database Overview

### 1.2 Shared decisions

| Concern | Decision | Source |
| :--- | :--- | :--- |
| Engine and topology | MongoDB on the private Docker network; single-node replica set for transactions, without host-level HA. | [ADR-0004](adr/0004-mongodb-persistence-engine.md), [SAD §8](03-architecture.md) |
| Writers | Processor writes `raw_posts`, `trend_clusters`, `pipeline_runs`, `system_metrics`; API writes `system_configs`. | SAD §4.4 |
| Identity | `_id` is canonical lowercase UUIDv7 BSON string, except `_id="global"` for config. Sealed `batch_id` is deterministic UUIDv5. | SRS FR-EVT-007 |
| Fields and time | Plural `snake_case` collections; `snake_case` fields; BSON UTC dates. API serializes timestamps as ISO 8601 UTC. | API §1 |
| Deletion | Independent TTL for posts/metrics; explicit reference-safe sweeps for trends/runs; no generic soft delete. | SRS §7 |
| Deployment secrets | Mongo URI, database name, TLS, and credentials come from deployment configuration, never documents or logs. | Constitution |

MongoDB client rules:

- Reuse one client per long-lived API/Processor process; never create one per request.
- Initial pools are API 5–50 and Processor 2–20 connections. Server selection, pool wait, and bounded operations each have a 1-second budget.
- Measure these starting limits under 100 concurrent reads and 200 RPS; they are not performance evidence.
- On database failure, the API returns `503` with `error.code=DATABASE_UNAVAILABLE`; the Processor leaves batch offsets uncommitted. Never retry past a caller deadline.

## 2. Logical Model

### 2.1 Modeling and migration rule

- MongoDB references are application-managed IDs, not enforced foreign keys. The Processor validates its references and owns their cleanup.
- Embed values read with their parent; keep posts separate for paginated evidence.
- Database changes use the versioned migration runner in §8. Do not add an application collection for migration bookkeeping.

### 2.2 Entity identity and clients

Identity rules:

- `raw_posts`: `(source, external_id)` for idempotent upserts; optional `trend_id` for a stable trend.
- `trend_clusters.history[]`: one `batch_id` per parent.
- `pipeline_runs.input_offsets[]`: sealed Kafka coordinates.
- `system_configs`: one `global` document.
- `system_metrics._id`: source-health event ID for replay-safe observations.

Reuse one client per process with §1.2 pool/timeout limits; close it after in-flight work stops.

### 2.3 Entity relationship diagram

```mermaid
erDiagram
    TREND_CLUSTERS o|--o{ RAW_POSTS : "trend_id optional"
    PIPELINE_RUNS o|--o{ SYSTEM_METRICS : "job_id optional"
    TREND_CLUSTERS {
        string _id PK
        string topic
        string lifecycle_status
        array history
        object intelligence
    }
    RAW_POSTS {
        string _id PK
        string source
        string external_id
        string trend_id FK
    }
    PIPELINE_RUNS {
        string _id PK
        string batch_id UK
        array input_offsets
        string status
    }
    SYSTEM_METRICS {
        string _id PK
        string job_id FK
        string metric_name
    }
    SYSTEM_CONFIGS {
        string _id PK
        long revision
    }
```

- A post may be unassigned or reference one trend; a trend may have zero or many posts.
- A metric may be independent or reference one run. MongoDB enforces neither reference.
- `intelligence`, `history[]`, post `metrics`, run `input_offsets[]`/`stage_logs[]`, and configuration subobjects are embedded, not additional collections.
- The [physical schema](#3-physical-schema) owns exact types and constraints.

### 2.4 Trend projections

- `topic` is the canonical title; `intelligence.summary[]` is the sole description.
- `matching_keywords[]` is for Processor matching; `intelligence.keywords[]` is for display. API root `keywords` projects the latter.
- Store `risk_level`, `sentiment`, and ratios once under `intelligence`; API root `risk_level` is a projection.
- Keep posts separate and `history[]` embedded but bounded to 35,040 snapshots, 365 days, and an 8 MiB trend-document guard. Measure worst-case `TrendDetail` response size.

### 2.5 Cross-contract alignment

| Decision | Governing contract |
| :--- | :--- |
| Posts, trends, batch metrics, and completed run commit together before Kafka offsets advance. | SAD §7.3; §4.1 below |
| A failed sealed batch reopens only through deployment-only audited recovery of the same run/manifest; no public retry or skip. | API §5.8; §4.3 below |
| `raw_posts.trend_id` is optional; `batch_id` is UUIDv5 from the manifest; public entity IDs are UUIDv7. | SRS §3.1; §3 below |
| Source health comes from private `source-health` observations; API uses `UNKNOWN` before observation. | SRS §2.3; API §5.3 |
| Reserve at least 20 GiB provisionally and measure BSON/index sizes. | SAD §6.4; §6.3 below |

The earlier cross-document alignment items are resolved in the written contracts; runtime verification remains in the task checklist.

## 3. Physical Schema

Physical-schema conventions:

- All five collections use closed MongoDB `$jsonSchema` validators at `strict`/`error`. Validators include `_id` and reject unknown fields.
- `No (optional)` and `No (conditional)` mean absent when inapplicable; explicit BSON `null` is forbidden. The owning writer applies defaults.
- Dot paths describe embedded fields; `REF` is an application-managed reference.
- UUIDv7 strings match `^[0-9a-f]{8}-[0-9a-f]{4}-7[0-9a-f]{3}-[89ab][0-9a-f]{3}-[0-9a-f]{12}$`; UUIDv5 batch IDs use the same pattern with `5` in place of `7`.
- Dates are UTC BSON `date`; scores/vectors are finite BSON `double`; counters are nonnegative BSON `long` capped at 9007199254740991 for JSON safety; small settings use BSON `int`.

### 3.1 `trend_clusters`

Processor-owned stable trend. Enforce source/sentiment ratios summing to 1 within 0.000001; history batch IDs are unique within the parent and chronological. Prune before append; reject a document above 8 MiB. No root copy of projected risk or keywords.

| Field | BSON type | Nullable | Default | Key | Constraints | Description |
| :--- | :--- | :--- | :--- | :--- | :--- | :--- |
| `_id` | string | No (required) | Writer UUIDv7 | PK | Stable trend identity; never regenerated on cross-batch matching. | Stable ID for the same trend across processing batches. |
| `topic` | string | No (required) | None | — | 1–200 characters; canonical trend title. | Canonical trend name shown in dashboard lists and details. |
| `lifecycle_status` | string | No (required) | EMERGING | — | EMERGING, SPIKING, PEAKED, DECAYING, ARCHIVED; transitions follow SRS. | Current stage of the trend lifecycle. |
| `trend_score` | double | No (required) | None | — | [0,100]; processor ranking score. | Overall processor-calculated score used to rank the trend. |
| `velocity` | double | No (required) | None | — | [-1,1], per approved API normalization. | Normalized rate at which the trend is gaining or losing activity. |
| `recency` | double | No (required) | None | — | [0,1]; recency component. | Recency component used in trend ranking. |
| `engagement_score` | double | No (required) | None | — | [0,1]; normalized engagement component. | Normalized engagement component used in trend ranking. |
| `diversity_score` | double | No (required) | None | — | [0,1]; source diversity component. | Source-diversity component used in trend ranking. |
| `first_detected_at` | date | No (required) | Detection time | — | Immutable initial detection time. | Time the system first detected this trend. |
| `last_updated_at` | date | No (required) | Detection time | — | Most recent successful aggregate update; >= first_detected_at. | Time the processor last refreshed the trend aggregate. |
| `centroid_vector` | array<double> | No (required) | None | — | Exactly 768 finite values, nonzero norm; original embedding space, not UMAP coordinates. | Semantic center vector used to match clusters between batches. |
| `matching_keywords` | array<string> | No (required) | [] | — | <=50 unique terms, each 1–64 characters; processor matching input. | Processor-extracted terms used for cross-batch trend matching. |
| `source_distribution` | object | No (required) | None | — | Four required source proportions; total 1 within tolerance 0.000001. | Proportion of member posts contributed by each approved source. |
| `source_distribution.threads` | double | No (required) | None | — | [0,1]; Threads member share. | Proportion of trend posts from Threads. |
| `source_distribution.tiktok` | double | No (required) | None | — | [0,1]; TikTok member share. | Proportion of trend posts from TikTok. |
| `source_distribution.youtube` | double | No (required) | None | — | [0,1]; YouTube member share. | Proportion of trend posts from YouTube. |
| `source_distribution.news` | double | No (required) | None | — | [0,1]; News member share. | Proportion of trend posts from news sources. |
| `post_count` | long | No (required) | None | — | >0; distinct normalized posts assigned to the trend. | Number of distinct normalized posts assigned to the trend. |
| `engagement_total` | long | No (required) | None | — | Sum of member likes + comments + shares; views excluded. | Combined likes, comments and shares for posts in this trend. |
| `intelligence` | object | No (required) | None | — | Valid synthesis or SRS-defined validated fallback before publishing the trend. | Generated analytical information associated with the trend. |
| `intelligence.summary` | array<string> | No (required) | None | — | 1–3 factual bullets, each 1–500 characters; sole description. | Short factual explanation of what the trend is about; sole description. |
| `intelligence.keywords` | array<string> | No (required) | [] | — | <=50 unique display terms, each 1–64 characters. | Human-facing keywords generated for display. |
| `intelligence.sentiment` | string | No (required) | None | — | positive, neutral, negative; generated aggregate label. | Overall sentiment label for the trend. |
| `intelligence.sentiment_confidence` | double | No (optional) | Absent | — | [0,1]; omit when unavailable. | Confidence associated with the aggregate sentiment label. |
| `intelligence.sentiment_distribution` | object | No (required) | None | — | Three ratios; total 1 within tolerance 0.000001. | Estimated proportions for each sentiment class. |
| `intelligence.sentiment_distribution.positive_ratio` | double | No (required) | None | — | [0,1]; estimated positive share. | Estimated proportion of posts with positive sentiment. |
| `intelligence.sentiment_distribution.neutral_ratio` | double | No (required) | None | — | [0,1]; estimated neutral share. | Estimated proportion of posts with neutral sentiment. |
| `intelligence.sentiment_distribution.negative_ratio` | double | No (required) | None | — | [0,1]; estimated negative share. | Estimated proportion of posts with negative sentiment. |
| `intelligence.content_type` | string | No (required) | None | — | 1–64 characters; no invented closed enum. | Short category describing the trend's content. |
| `intelligence.risk_level` | string | No (required) | None | — | LOW, MEDIUM, HIGH; canonical uppercase persistence, projected to API root. | Risk tier assessed for the trend. |
| `intelligence.recommendations` | object | No (required) | None | — | Required audience-specific arrays; no duplicate root field. | Suggested actions separated by intended audience. |
| `intelligence.recommendations.marketing` | array<string> | No (required) | [] | — | <=3 unique actions, each 1–1000 characters; empty when unsupported. | Suggested marketing or communications actions. |
| `intelligence.recommendations.social_management` | array<string> | No (required) | [] | — | Same limits; public-interest/social-impact actions. | Suggested actions addressing broader social and public-interest impacts. |
| `history` | array<object> | No (required) | Initial snapshot | — | >=1 snapshot, chronological; maximum 35,040 snapshots and 365 days; oldest entries pruned first; BSON document must remain <=8 MiB. | Time-ordered snapshots showing how the trend changes between batches. |
| `history[].batch_id` | string | No (required) | Current deterministic batch UUIDv5 | UK within parent | UUIDv5 derived from the canonical offset manifest; one snapshot per batch per trend; duplicate replay does not append. | ID of the Kafka batch that produced this snapshot. |
| `history[].batch_timestamp` | date | No (required) | Batch time | — | Stable logical batch time across retries. | Logical processing time represented by the snapshot. |
| `history[].score` | double | No (required) | None | — | [0,100]; aggregate score at successful batch completion. | Trend score calculated for this batch snapshot. |
| `history[].post_count` | long | No (required) | None | — | >0; cumulative distinct member count at snapshot. | Cumulative trend post count at this snapshot. |
| `history[].engagement_total` | long | No (required) | None | — | Nonnegative cumulative engagement at snapshot. | Cumulative engagement at this snapshot. |

### 3.2 `raw_posts`

Processor-owned normalized records include noise/unassigned items. Upsert by `(source, external_id)` without changing `_id` or first `ingested_at`. Replace refreshed counters rather than incrementing on replay; recompute affected trend aggregates.

| Field | BSON type | Nullable | Default | Key | Constraints | Description |
| :--- | :--- | :--- | :--- | :--- | :--- | :--- |
| `_id` | string | No (required) | Writer UUIDv7 | PK | Persistence identity retained on source-item upsert. | Stable database ID for the normalized source item. |
| `source` | string | No (required) | None | Compound UK | threads, tiktok, youtube, news; unique together with external_id. | Platform or publication source for the item. |
| `external_id` | string | No (required) | None | Compound UK | 1–256 characters; stable platform identifier. | Stable item identifier assigned by its source. |
| `url` | string | No (required) | None | — | Absolute HTTP(S) public URL, <=2048 characters. | Public web address of the source item. |
| `author` | string | No (required) | None | — | 1–200 characters; public author/publisher, never a private account ID. | Public author or publisher name associated with the item. |
| `title` | string | No (required) | None | — | 1–500 characters; normalized title or excerpt for untitled posts. | Normalized title or representative headline of the item. |
| `content` | string | No (optional) | Absent | — | <=5000 characters; cleaned text, not original markup. | Cleaned text retained for analysis and evidence display. |
| `tags` | array<string> | No (optional) | Absent | — | <=50 unique strings of 1–64 characters. | Normalized tags associated with the item. |
| `metrics` | object | No (required) | None | — | Four required normalized counters; unavailable source counters map to zero, not a measurement claim. | Engagement counters observed or normalized for the item. |
| `metrics.views` | long | No (required) | 0 | — | Nonnegative view count; not included in engagement_total. | Observed view count for the item. |
| `metrics.likes` | long | No (required) | 0 | — | Nonnegative like count. | Observed like count for the item. |
| `metrics.comments` | long | No (required) | 0 | — | Nonnegative comment count. | Observed comment count for the item. |
| `metrics.shares` | long | No (required) | 0 | — | Nonnegative share count. | Observed share count for the item. |
| `published_at` | date | No (required) | None | — | Source publication instant; missing source time fails normalization rather than fabricating one. | Publication time reported by the source. |
| `ingested_at` | date | No (required) | First ingestion time | — | Stable first successful ingestion time; retries preserve it. | Time the system first stored the normalized item. |
| `trend_id` | string | No (optional) | Absent | REF | Existing trend_clusters._id; absent for noise/unassigned items. | Stable trend ID assigned to the item; absent when it is unassigned. |

### 3.3 `pipeline_runs`

Processor-owned public job state. A sealed manifest and UUIDv5 batch ID are immutable through replay; no-input manual completion omits both. The unique partial indexes in §5 protect batch and trigger identity. Stage names are open strings, not public job states.

| Field | BSON type | Nullable | Default | Key | Constraints | Description |
| :--- | :--- | :--- | :--- | :--- | :--- | :--- |
| `_id` | string | No (required) | Writer UUIDv7 | PK | Public job ID. | Public identifier of this pipeline job. |
| `status` | string | No (required) | QUEUED | — | QUEUED, RUNNING, COMPLETED, FAILED, CANCELLED. | Current lifecycle state of the processing job. |
| `progress_percent` | int | No (required) | 0 | — | [0,100]; COMPLETED requires 100. | Overall job progress as a percentage. |
| `current_stage` | string | No (optional) | Absent | — | 1–100 characters; absent before any stage starts. | Processing stage currently underway. |
| `revision` | long | No (required) | 1 | — | Positive; incremented atomically for each externally visible change; excluded from the API body and used to produce the strong ETag. | Internal version of the API-visible pipeline-job representation. |
| `batch_id` | string | No (conditional) | Assigned when batch is sealed | UK | UUIDv5 from the canonical sorted `input_offsets` manifest; required for a sealed batch, unchanged on retry, absent for a no-input completion. | Stable logical identity of the Kafka input batch handled by this run. |
| `input_offsets` | array<object> | No (conditional) | Absent until batch is sealed | — | Required for a sealed batch; absent for a no-input completion; sorted by topic then partition; at most one entry per topic/partition. | Immutable Kafka partition/offset ranges that define the exact input boundary for replay. |
| `input_offsets[].topic` | string | No (required) | Consumed Kafka topic | — | 1–249 characters; exact Kafka topic name. | Topic containing this partition's batch records. |
| `input_offsets[].partition` | int | No (required) | Consumed partition | — | Nonnegative; unique with topic within this manifest. | Kafka partition number for this offset range. |
| `input_offsets[].start_offset` | long | No (required) | Consumer's committed position when the range is sealed | — | Nonnegative; <= last_offset; may precede the first returned record when Kafka offsets contain gaps. | Starting Kafka position for this partition before consuming the batch. |
| `input_offsets[].last_offset` | long | No (required) | Last consumed record offset | — | >= start_offset; commit position for this partition is last_offset + 1. | Last Kafka record offset included from this partition. |
| `sources` | array<string> | No (required) | Effective request sources | — | 1–4 unique approved source labels. | Sources selected for collection and processing. |
| `created_at` | date | No (required) | Acceptance time | — | Run creation instant. | Time the trigger was accepted and the run record created. |
| `started_at` | date | No (conditional) | Absent | — | Required once execution starts; >= created_at. | Time execution of the run began. |
| `completed_at` | date | No (conditional) | Absent | — | Required for COMPLETED, FAILED, CANCELLED; absent for nonterminal states. | Time the run entered a terminal state. |
| `error_code` | string | No (conditional) | Absent | — | Required on FAILED, 1–64 characters; absent for nonfailed runs. | Machine-readable reason the run failed. |
| `error_detail` | string | No (conditional) | Absent | — | Required on FAILED, 1–500 characters; sanitized, no traceback/secrets. | Sanitized explanation of the run failure for operator review. |
| `stage_logs` | array<object> | No (required) | [] | — | Execution-stage records; <=128 entries per run; stop retries and fail on exhaustion. | Execution outcomes and timing recorded for individual stages. |
| `stage_logs[].stage` | string | No (required) | None | — | 1–100 characters; same stage vocabulary as current_stage. | Name of this stage in the processing pipeline. |
| `stage_logs[].status` | string | No (required) | RUNNING | — | RUNNING, COMPLETED, FAILED, CANCELLED, SKIPPED; distinct from job state. | Current or final outcome of this stage attempt. |
| `stage_logs[].started_at` | date | No (required) | Stage entry time | — | Actual stage/skip evaluation time. | Time the stage attempt began or was evaluated as skipped. |
| `stage_logs[].completed_at` | date | No (conditional) | Absent | — | Required for terminal stage entries; >= started_at. | Time the stage attempt ended. |
| `stage_logs[].error_code` | string | No (conditional) | Absent | — | Required on FAILED stage, 1–64 characters; absent otherwise. | Machine-readable reason this stage failed. |
| `stage_logs[].message` | string | No (optional) | Absent | — | 1–500 characters, sanitized stage explanation. | Sanitized human-readable context about the stage attempt. |
| `trigger_request` | object | No (conditional) | Absent | — | Required for public triggers; absent for scheduled batches. | Metadata that associates a public trigger with its deduplication record. |
| `trigger_request.actor_id` | string | No (required) | Verified actor | Compound UK scope | 1–256 characters; gateway-derived identity, not browser-supplied header. | Verified administrator identity that submitted the trigger. |
| `trigger_request.operation` | string | No (required) | pipeline.trigger | Compound UK scope | Fixed operation name for public batch creation. | Operation name used to scope the idempotency key. |
| `trigger_request.idempotency_key_hash` | string | No (conditional) | None; unset after expiry | Compound UK scope | Required for an unexpired public trigger; 64 lowercase hexadecimal SHA-256; unset atomically at/after expires_at to permit reuse without deleting the run. Never store the raw key. | One-way digest used to reserve a public trigger key during its deduplication window. |
| `trigger_request.request_hash` | string | No (required) | None | — | SHA-256 of canonical effective parameters, including defaults; 64 lowercase hex characters. | Digest of the canonical request including applied defaults. |
| `trigger_request.accepted_at` | date | No (required) | Acceptance time | — | Original acceptance time; retries do not reset it. | Original time the trigger was accepted. |
| `trigger_request.expires_at` | date | No (required) | accepted_at + 24 hours | — | Idempotency lookup expiry, not a TTL permission to delete the run. | End of the idempotency lookup window for this trigger. |
| `trigger_request.parameters` | object | No (required) | Effective request | — | Validated execution parameters; no credentials. | Validated effective parameters used by the processor. |
| `trigger_request.parameters.sources` | array<string> | No (required) | All four sources | — | 1–4 unique source labels; canonical order threads, tiktok, youtube, news for hashing. | Canonical ordered sources included in the trigger. |
| `trigger_request.parameters.batch_window_minutes` | int | No (required) | 30 | — | 15 or 30. | Time window of source items included in the batch. |
| `trigger_request.parameters.max_items` | int | No (required) | 5000 | — | [100,5000]. | Maximum number of items this trigger may process. |
| `trigger_request.parameters.reason` | string | No (optional) | Absent | — | 1–200 characters when supplied; participates in request_hash. | Optional operator explanation for manually starting the run. |

### 3.4 `system_configs`

API-owned `global` singleton. Seed actual source targets before readiness; do not invent example accounts or persist secrets. The API atomically increments internal `revision` for `If-Match`. Fetchers separately reject private/internal destinations and redirect escapes.

| Field | BSON type | Nullable | Default | Key | Constraints | Description |
| :--- | :--- | :--- | :--- | :--- | :--- | :--- |
| `_id` | string | No (required) | global | PK | Only permitted singleton identity. | Fixed identifier for the singleton global configuration. |
| `revision` | long | No (required) | 1 | — | Positive internal revision; increment atomically once per accepted change and use it to derive the strong ETag. | Internal configuration version used for conditional updates. |
| `source_targets` | object | No (required) | None | — | Four required source lists. Real targets supplied at deployment, not template/example accounts. | Collection targets grouped by data source. |
| `source_targets.threads` | array<string> | No (required) | None | — | 1–100 unique absolute HTTP(S) URLs, each <=2048 characters. | Threads accounts, pages or feeds to collect from. |
| `source_targets.tiktok` | array<string> | No (required) | None | — | Same target-list bounds for TikTok. | TikTok accounts, pages or feeds to collect from. |
| `source_targets.youtube` | array<string> | No (required) | None | — | Same target-list bounds for YouTube. | YouTube channels or feeds to collect from. |
| `source_targets.news` | array<string> | No (required) | None | — | Same target-list bounds for news/RSS. | News sites or RSS feeds to collect from. |
| `source_rate_limits` | object | No (required) | None | — | Required per-source request limits, requests/minute. | Configured collection request limit for each source. |
| `source_rate_limits.threads` | int | No (required) | None | — | [1,1000]. | Maximum Threads requests allowed per minute. |
| `source_rate_limits.tiktok` | int | No (required) | None | — | [1,1000]. | Maximum TikTok requests allowed per minute. |
| `source_rate_limits.youtube` | int | No (required) | None | — | [1,1000]. | Maximum YouTube requests allowed per minute. |
| `source_rate_limits.news` | int | No (required) | None | — | [1,1000]. | Maximum news-source requests allowed per minute. |
| `pipeline` | object | No (required) | None | — | Four required runtime settings. | Runtime scheduling, clustering and archival parameters. |
| `pipeline.batch_interval_minutes` | int | No (required) | None | — | 15 or 30. | Interval between scheduled pipeline batches. |
| `pipeline.min_cluster_size` | int | No (required) | None | — | [3,100]. | Minimum item count for a cluster to qualify for retention. |
| `pipeline.min_samples` | int | No (required) | None | — | [1,100]; no extra min_samples/min_cluster_size relation invented. | HDBSCAN density parameter for core-neighborhood membership. |
| `pipeline.archival_after_hours` | int | No (required) | None | — | [72,720]. | Inactive duration before a trend is archived. |

### 3.5 `system_metrics`

Processor-owned append-only observations:

- `pipeline_duration_ms`: unit `ms`, value ≥0.
- `clustering_noise_ratio`: unit `ratio`, value 0–1.
- `scraper_health`: unit `state_code`, value 0/1/2 for DOWN/DEGRADED/HEALTHY.
- Reuse a health event's `_id` on replay and commit its Kafka offset only after persistence. Carry forward `last_success_at` only from a previously confirmed success.
- The API derives daily counts from `raw_posts.ingested_at` and health from the latest confirmed observation.

| Field | BSON type | Nullable | Default | Key | Constraints | Description |
| :--- | :--- | :--- | :--- | :--- | :--- | :--- |
| `_id` | string | No (required) | Writer UUIDv7 | PK | For scraper health, reuse the worker event's UUIDv7 ID so Kafka replay is idempotent. | Identifier of this immutable metric observation. |
| `observed_at` | date | No (required) | Observation time | — | Time represented by the measurement, not necessarily database insertion time. | Time at which the measured condition was observed. |
| `metric_name` | string | No (required) | None | — | pipeline_duration_ms, clustering_noise_ratio, scraper_health. | Name of the operational measurement. |
| `value` | double | No (required) | None | — | Finite numeric measurement; metric-specific constraints below. | Numeric value recorded for the measurement. |
| `unit` | string | No (required) | None | — | ms, ratio, state_code respectively. | Unit or encoding needed to interpret the measurement value. |
| `dimensions` | object | No (optional) | Absent | — | Closed optional context object; no arbitrary high-cardinality tags. | Optional context describing where or how the measurement was made. |
| `dimensions.stage` | string | No (optional) | Absent | — | 1–100 characters; stage-scoped measurement context. | Pipeline stage associated with the measurement. |
| `dimensions.last_success_at` | date | No (conditional) | Absent | — | Last confirmed scraper success; required for scraper_health when known, never fabricated. | Most recent confirmed successful collection time for the source. |
| `source` | string | No (conditional) | Absent | — | Required for scraper_health; approved source label. Optional otherwise. | Source associated with a source-health observation. |
| `job_id` | string | No (optional) | Absent | REF | Existing pipeline_runs._id when associated with a run. | Optional ID of the pipeline run associated with the observation. |

## 4. Transactions, Concurrency & Replay

### 4.1 Sealed batch persistence

1. Before processing, atomically set the run to `RUNNING` with immutable `input_offsets[]` and deterministic `batch_id`. Each range records topic, partition, starting consumer position, and last consumed offset. Sort by topic/partition; allow one range per pair.
2. Derive UUIDv5 using the standard UUID URL namespace and name `urn:thesis:batch:` plus the semicolon-joined, sorted strings `topic/partition/start_offset-last_offset`. Keep topic generations distinct by name while retained runs exist.
3. Run cleaning, embeddings, clustering, and LLM outside the transaction. One MongoDB transaction then:
   - Upserts posts, updates trends/history, records batch metrics, and sets the run to `COMPLETED`.
   - Uses `readConcern: snapshot` and commit `writeConcern: {w:1,j:true}` on the single-node replica set.
   - Stays within bounded duration and batch size (≤5,000 items).
4. Only after confirmed MongoDB commit, commit each Kafka partition at `last_offset + 1`. Kafka and MongoDB do not share a distributed transaction.

Restart and uncertain-commit rules:

- Look up a persisted manifest by uncommitted topic/partition/start offset with `$elemMatch`; compare the **complete** manifest and every committed Kafka position.
- Resume a matching `RUNNING` run. For `COMPLETED`, skip writes and finish pending offset commits. Pause `FAILED` for operator recovery.
- A mismatch stops processing. Do not start a later batch until every partition of the prior manifest is resolved.
- For an unknown MongoDB commit result, retry commit or read the unique `batch_id`; never advance offsets while the outcome is unknown.
- A crash before manifest persistence is safe to re-batch because no batch writes have occurred.

- An accepted manual trigger with no eligible records completes the same `QUEUED` run through one compare-and-set. Set observed `started_at`, `completed_at`, and progress 100; do not invent a manifest or `batch_id`, open a transaction, or advance offsets.
- An empty scheduled tick creates no run.
- A nonempty batch below the cluster threshold still persists posts and completion before advancing offsets.

### 4.2 Compare-and-set

| Resource | Atomic predicate | Result |
| :--- | :--- | :--- |
| `system_configs` | `_id="global"` and expected `revision`; replace validated public fields and increment revision. | Stale ETag → `412`; never accept client revision. |
| Job cancellation | Run `_id`, expected revision, and `QUEUED`/`RUNNING`; set `CANCELLED`/`completed_at` and increment revision. | Stale → `412`; current terminal state → `409`. |
| Job progress/completion | Run `_id`, expected revision, and legal state; increment revision with each public change. | Reload/reconcile write conflicts; never overwrite cancellation. |

- Completion uses the same revision/state predicate inside the batch transaction. If cancellation wins, abort without data or offset commit; if completion wins, cancel reports conflict.
- Strong ETags derive from ID and revision but expose neither raw revision nor write authority.
- Unique indexes protect cross-document identity. Check history batch uniqueness inside the parent update; a unique multikey index cannot enforce it within one array.

### 4.3 Retry and operator recovery

- Transient write conflicts retry the whole transaction with the same run, `batch_id`, and manifest. Duplicate source keys converge on the existing post; replay never increments counters or adds a second history point.
- Permanent validation/persistence failure aborts the transaction, records sanitized `FAILED` state through a separate CAS, pauses consumption, and leaves offsets uncommitted. No dead-letter or skip policy exists.
- The operator verifies backup and Kafka positions, then repairs the cause.
- A deployment-only audited CAS reopens the **same** `FAILED` run as `RUNNING`, clearing terminal errors without changing ID, manifest, `batch_id`, or trigger identity.
- A mismatch stops recovery. There is no public retry endpoint.
- Public trigger idempotency is scoped by verified actor, operation, and SHA-256 key hash for 24 hours. The same effective request hash returns the original run; a different hash returns `409 IDEMPOTENCY_KEY_REUSED`. At expiry, conditionally unset only the key hash, retaining the run.

### 4.4 Cross-system boundary

Kafka offset progress follows confirmed MongoDB persistence. The database transaction does not include model calls or Kafka commits. The replay rules above provide deterministic convergence under at-least-once delivery, not cross-system exactly-once atomicity.

## 5. Indexes

- The built-in `_id_` and secondary indexes below support current API and Processor access patterns; key order is authoritative.
- Leaderboard indexes use descending `last_updated_at` to match API default `sort=-trend_score,-last_updated_at,id`.
- Optional platform OR filters, combined ranges, and text-plus-nontext sorts may need residual work. Add no speculative variants without measured plans.

### 5.1 Index inventory

| Index name | Collection | Keys | Type / options | Unique | Access pattern and ESR rationale |
| :--- | :--- | :--- | :--- | :---: | :--- |
| `_id_` | All five collections | `{_id: 1}` | Built-in ascending | Yes | Primary-key and point lookups. |
| `uniq_raw_posts_source_external_id` | `raw_posts` | `{source: 1, external_id: 1}` | Compound B-tree | Yes | Equality on the stable source identity; enforces idempotent upsert identity. |
| `idx_raw_posts_trend_published` | `raw_posts` | `{trend_id: 1, published_at: -1, _id: 1}` | Compound B-tree | No | Equality on trend, then API evidence sort by publication time and stable ID. |
| `idx_raw_posts_ingested_source` | `raw_posts` | `{ingested_at: 1, source: 1}` | Compound B-tree | No | UTC daily ingestion range followed by per-source aggregation for metrics. |
| `ttl_raw_posts_ingested` | `raw_posts` | `{ingested_at: 1}` | Single-field TTL; `expireAfterSeconds: 31536000` | No | Expires normalized source posts 365 days after first ingestion; asynchronous cleanup is not an exact-time deletion guarantee. |
| `idx_trend_score_updated` | `trend_clusters` | `{trend_score: -1, last_updated_at: -1, _id: 1}` | Compound B-tree | No | Unfiltered dashboard leaderboard using score, descending update-time tie-break, and stable ID. |
| `idx_trend_score` | `trend_clusters` | `{trend_score: -1, _id: 1}` | Compound B-tree | No | Score-only API sort with stable ID tie-break. |
| `idx_trend_status_score_updated` | `trend_clusters` | `{lifecycle_status: 1, trend_score: -1, last_updated_at: -1, _id: 1}` | Compound B-tree | No | Equality lifecycle filter, then the canonical score leaderboard ordering. |
| `idx_trend_velocity` | `trend_clusters` | `{velocity: -1, _id: 1}` | Compound B-tree | No | Alternate API sort by velocity with deterministic tie-break. |
| `idx_trend_first_detected` | `trend_clusters` | `{first_detected_at: -1, _id: 1}` | Compound B-tree | No | First-detected range filter and matching date sort. |
| `idx_trend_last_updated` | `trend_clusters` | `{last_updated_at: -1, _id: 1}` | Compound B-tree | No | Alternate API sort by last update. |
| `idx_trend_risk_score` | `trend_clusters` | `{intelligence.risk_level: 1, trend_score: -1, last_updated_at: -1, _id: 1}` | Compound B-tree | No | Risk-level equality/set filter followed by the common score ordering. |
| `idx_trend_text` | `trend_clusters` | `{topic: "text", intelligence.summary: "text", intelligence.keywords: "text"}` | Text index v3; `default_language: "none"`; weights topic 5, summary 3, keywords 2 | No | Sanitized lexical `filter[q]` over the canonical title, summary, and human-facing keywords. |
| `uniq_pipeline_runs_batch_id` | `pipeline_runs` | `{batch_id: 1}` | Unique B-tree; partial filter `{batch_id: {$type: "string"}}` | Yes | One durable job per sealed logical batch; queued runs without a batch ID are excluded. |
| `uniq_pipeline_runs_idempotency` | `pipeline_runs` | `{trigger_request.actor_id: 1, trigger_request.operation: 1, trigger_request.idempotency_key_hash: 1}` | Unique compound B-tree; partial filter `{trigger_request.idempotency_key_hash: {$type: "string"}}` | Yes | Atomic reservation scoped by trusted actor, operation, and one-way key hash; scheduled runs and expired/unset hashes are excluded. |
| `idx_pipeline_runs_offset_start` | `pipeline_runs` | `{input_offsets.topic: 1, input_offsets.partition: 1, input_offsets.start_offset: 1}` | Compound multikey B-tree; queries use `$elemMatch` on one manifest entry | No | Finds a previously sealed RUNNING/COMPLETED batch from a currently uncommitted Kafka coordinate; verify the full manifest after lookup. |
| `idx_pipeline_runs_created` | `pipeline_runs` | `{created_at: -1, _id: 1}` | Compound B-tree | No | Default recent-job list without a status filter. |
| `idx_pipeline_runs_status_created` | `pipeline_runs` | `{status: 1, created_at: -1, _id: 1}` | Compound B-tree | No | Equality status filter, then recent-job sort. |
| `idx_pipeline_runs_started` | `pipeline_runs` | `{started_at: -1, _id: 1}` | Compound B-tree | No | Whitelisted alternate list sort by start time. |
| `idx_pipeline_runs_completed` | `pipeline_runs` | `{completed_at: -1, _id: 1}` | Compound B-tree | No | Whitelisted alternate list sort by completion time. |
| `idx_pipeline_runs_status` | `pipeline_runs` | `{status: 1, _id: 1}` | Compound B-tree | No | Whitelisted job-list sort by status. |
| `idx_system_metrics_latest` | `system_metrics` | `{metric_name: 1, source: 1, observed_at: -1, _id: 1}` | Compound B-tree | No | Equality metric/source lookup, then newest confirmed source-health observation. |
| `ttl_system_metrics_observed` | `system_metrics` | `{observed_at: 1}` | Single-field TTL; `expireAfterSeconds: 7776000` | No | Expires metric observations after 90 days; TTL cleanup is asynchronous. |

- The `system_configs` singleton needs only `_id_`.
- A unique multikey index on `history[].batch_id` would not prevent duplicates inside one trend.
- `idx_pipeline_runs_offset_start` is non-unique; verify the entire manifest after candidate lookup.
- TTL indexes are single-field and asynchronous. The idempotency index is not TTL because expiry releases only the key hash, not the retained run.

For `filter[q]`, the text index uses `default_language: "none"` with topic/summary/keyword weights 5/3/2. The adapter validates/tokenizes literal lexical terms and blocks raw `$text` operators; this does not provide Vietnamese morphological search. Test accented and unaccented examples.

### 5.2 Query-plan validation

Validate query plans on representative data:

- Use `explain("executionStats")` for leaderboard, evidence page, daily counts, job lists, and latest source health.
- Record returned/key/document counts, winning stage, and blocking sorts. Review collection scans on hot paths.
- Run the SRS 100-concurrent and 200-RPS profiles after loading realistic data; indexes alone do not prove latency.
- Precheck duplicate keys before unique-index creation.

## 6. Retention & Capacity

### 6.1 Partitioning and history

History rules for the single-host baseline:

- No sharding or extra time-series collections. Keep `history[]` embedded because detail reads it with the trend.
- Cap history at 365 days and 35,040 snapshots; prune expired then oldest before append, retaining the newest.
- Enforce a complete trend document ≤8 MiB, below MongoDB's 16 MiB hard limit. The estimated capped history is about 5 MiB before array keys; measure actual BSON and `TrendDetail` latency.
- If the guard fails, abort persistence and revise API/storage design together rather than silently truncating data.

### 6.2 Retention

MongoDB TTL is asynchronous: expiry marks eligibility, not exact deletion time. All cutoffs use UTC.

| Data | Rule | Safe deletion condition |
| :--- | :--- | :--- |
| `raw_posts` | TTL on first `ingested_at`, 365 days (31,536,000 seconds). | Independent documents; do not delete their parent trend. |
| `trend_clusters` | Online ≥365 days from `first_detected_at`; explicit Processor sweep. | `ARCHIVED`, older than cutoff, and no surviving post reference. Never purge active trends. |
| `trend_clusters.history[]` | ≤365 days and ≤35,040 snapshots. | Prune before append; keep newest and 8 MiB guard. |
| `pipeline_runs` | 90 days after terminal completion; explicit sweep. | All manifest offsets confirmed committed and no surviving metric references. Keep active or uncommitted FAILED runs. |
| Trigger key hash | 24 hours after `accepted_at`. | Unset only key hash at/after `expires_at`; retain run and audit fields. |
| `system_metrics` | TTL on `observed_at`, 90 days (7,776,000 seconds). | Independent observation; job sweep waits for references to expire. |
| `system_configs` | Indefinite. | Never deleted during normal operation. |

A trend's `ARCHIVED` state is not deletion. Processor-owned sweeps check state, cutoff, committed offsets, and references again at deletion so reruns converge. Kafka's seven-day log is a replay buffer, not a database backup.

### 6.3 Capacity and triggers

Capacity assumptions and triggers:

- At 5,000 posts/day for 365 days, retain up to 1.825 million posts before deduplication.
- The 2–5 KiB normalized-post estimate plus structured trend growth reaches about 10.5 GiB logical data at the high end, before indexes, journal, and free space.
- Reserve at least 20 GiB provisionally; replace estimates with measured BSON/index sizes.
- Monitor `dbStats`, TTL lag, and trend document size. Act by 85% disk use; 95% is an emergency threshold.
- If one member cannot meet query targets, revise the measured workload or architecture before weakening retention or discarding uncommitted Kafka input.

## 7. Integrity & Deletion

### 7.1 References

| Reference | Writer check | Parent deletion |
| :--- | :--- | :--- |
| `raw_posts.trend_id → trend_clusters._id` | Verify trend before assigning; absent means unassigned. | Defer while any post references the trend; never cascade-delete evidence. |
| `system_metrics.job_id → pipeline_runs._id` | Verify run when writing an associated metric. | Defer while observations reference the run. |
| `trend_clusters.history[].batch_id` | Historical identity, not an existence-enforced run reference. | History may outlive operational runs. |

Embedded values are deleted with an authorized parent deletion. MongoDB validators check reference **shape**, not cross-collection existence. No API path directly deletes these collections.

### 7.2 Database and writer constraints

For all five collections, create closed `$jsonSchema` validators with `validationLevel: strict` and `validationAction: error`:

- Check BSON types, required versus absent fields, enums, scalar/array bounds, and unknown fields.
- Validators cannot enforce cross-document references or unique keys; §5 indexes and the sole writer enforce them.

Additional writer invariants:

- Canonical UUID versions; finite doubles and nonnegative JSON-safe long counters; no explicit null, NaN, or Infinity.
- Source and sentiment ratios total 1 within 0.000001; date order (`last_updated_at ≥ first_detected_at`, run times chronological).
- Trend counts/engagement reflect distinct associated posts and do not increment on replay. `history[].batch_id` is unique within its parent and timestamps are ordered.
- `batch_id` matches UUIDv5 of sealed offsets; `COMPLETED` has progress 100; terminal runs have `completed_at`; `FAILED` has sanitized error fields.
- Config `_id` is `global` and revision positive; metric names/units/value ranges follow §3.5. Unknown fields and secrets are rejected.

Test validators and writer rules against missing/null/unknown/wrong-BSON values, bad UUIDs, out-of-range settings, invalid ratios, duplicate source/history identities, terminal-time errors, dangling references, and replay. These are acceptance cases, not completed runtime tests.

### 7.3 Deletion

There is no generic `deleted_at` or public delete operation. Hard deletion is limited to authorized repair and §6 retention. Preserve post/history identities on retries and runs until all manifest offsets commit. Never delete the `global` config during normal operation.

## 8. Migration & Seed

### 8.1 Versioned rollout

Migration order:

1. Apply ordered, idempotent artifacts with preconditions, postconditions, and a forward-recovery or verified-backup procedure. Keep progress outside the five application collections.
2. For existing data, deploy compatible readers/writers and add optional fields/indexes.
3. Backfill in bounded restart-safe batches, validate stored documents, then tighten validators later.

Destructive changes are forward-only unless a restore is explicitly approved; there is no automatic data-loss rollback.

- Before unique index creation, stop on duplicate keys or an existing index name with a different definition.
- On existing data, audit invalid documents before changing validators. A temporary `moderate`/`warn` window must end with full backfill/validation and restored `strict`/`error`.
- Changing a validator does not retroactively validate stored documents. Build heavy indexes in a low-traffic window and measure impact.

### 8.2 Bootstrap and seed

1. Confirm authenticated single-member replica-set readiness and a recoverable backup before touching a nonempty database.
2. On an empty database, create exactly the five §3 collections with strict validators. Precheck unique collisions and create §5 indexes with exact names, key order, partial filters, text options, and TTL values.
3. Validate an externally supplied `system_configs` seed containing real targets/rate limits for all four sources and pipeline settings. Insert `_id="global"` only if absent; rerun must not overwrite it. An invalid existing config fails readiness for reviewed repair.
4. Verify five validators, indexes, singleton, and transaction-capable readiness before API readiness or Kafka consumption. Seed no posts, trends, runs, metrics, credentials, or synthetic source status.

If an expected collection already contains unknown validators, indexes, or data, stop for a reviewed migration; never drop/recreate it as a shortcut. After bootstrap, only the API writes `system_configs` through the conditional `PUT` contract.

### 8.3 Verification and recovery

Verify in Docker:

- Fresh/repeated bootstrap, interrupted reruns, unique collisions, strict BSON validation, TTL timing, and reference-protected sweeps.
- The 35,040-snapshot/8-MiB trend bound, API query plans, transaction rollback, ambiguous-commit replay, and Kafka offset safety.
- On an unsafe result, stop new writes/consumption and use a reviewed forward fix or verified backup restore. Do not advance offsets or run destructive automatic rollback.
