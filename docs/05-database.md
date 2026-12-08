# Database Design: Vietnamese Social Media Trend Analysis

> Status: Approved · Updated: 2026-11-01
> Sources: [SRS](02-srs.md), [SAD](03-architecture.md), [API](04-api.md), [trend model](trend.md), [raw event contract](trend-data.md), and [Kafka-to-DB decision](kafka-db.md)
> Current decision: MongoDB aggregate-oriented persistence model
> Governing decision: [ADR-0008](adr/0008-mongodb-aggregate-persistence-model.md), superseding [ADR-0004](adr/0004-mongodb-persistence-engine.md)

This document contains the approved logical MVP model and its MongoDB physical representation. The logical model explains domain relationships; the physical model applies MongoDB embedding, references, validation, and indexes.

## 1. Database Overview

### 1.1 Shared decisions

| Concern | Decision | Source |
| :--- | :--- | :--- |
| Engine | MongoDB with aggregate-oriented documents, bounded embedding, and explicit references between collections. | [ADR-0008](adr/0008-mongodb-aggregate-persistence-model.md) |
| Writers | Backend owns scraper configuration, schedules, and poll history. Processor owns normalized content, observations, processing runs, topics, and trends. | SAD §3; scraper architecture |
| Identity | Public and event identities use UUIDv7. A source item has the natural unique identity `(source, external_id)`. A Kafka batch may use a deterministic identity derived from its sealed offsets. | SRS; `trend-data.md` |
| Missing values | `null` means unavailable, unobserved, or unverified. Zero means an observed zero. Collection time never replaces a missing publication time. | `trend-data.md` §§3, 6 |
| Time | Persist instants in UTC. Preserve `published_at`, `collected_at`, metric `observed_at`, processing windows, and state-transition times as different facts. | `trend-data.md`; `trend.md` |
| History | Processor stores every valid item that passes quality filtering, including items not assigned to a Topic; repeated crawls retain distinct observations. Kafka and database have separate retention policies. | [Kafka-to-DB decision](kafka-db.md) |
| Secrets | Credentials, browser sessions, API keys, and database credentials are deployment secrets and never domain records. | Constitution; API §1 |

## 2. Logical Model

### 2.1 Scope and ownership

| Boundary | Logical entities | Sole writer |
| :--- | :--- | :--- |
| Scraper control | `SCRAPER_CONFIG`, `SCRAPER_SEED_CHANNEL`, `SCRAPER_KEYWORD`, `SCRAPER_RUN` | Backend |
| Item history | `CONTENT_ITEM`, `ITEM_OBSERVATION`, `METRIC_SNAPSHOT`, `DISCOVERY_OBSERVATION` | Processor |
| Processor control | `PROCESSOR_CONFIG`, `PROCESSING_RUN`, `PROCESSING_RUN_OFFSET`, `PROCESSING_STEP_ATTEMPT` | Backend owns the editable config and run requests; Processor records execution, offsets, and step attempts |
| Topic and trend output | `TOPIC`, `TOPIC_ITEM`, `TOPIC_OBSERVATION`, `TREND`, `TREND_OBSERVATION` | Processor |

These are logical entities. The approved physical design embeds bounded child objects such as metrics, discovery, analysis, or evidence and keeps unbounded histories in separate collections.

### 2.2 Logical ERD

```mermaid
erDiagram
    SCRAPER_CONFIG ||--o{ SCRAPER_SEED_CHANNEL : manages
    SCRAPER_CONFIG ||--o{ SCRAPER_KEYWORD : manages
    SCRAPER_CONFIG ||--o{ SCRAPER_RUN : executes
    TOPIC o|--o{ SCRAPER_KEYWORD : suggests

    CONTENT_ITEM ||--o{ ITEM_OBSERVATION : observed_as
    ITEM_OBSERVATION ||--|| METRIC_SNAPSHOT : contains
    ITEM_OBSERVATION ||--|| DISCOVERY_OBSERVATION : records

    PROCESSOR_CONFIG ||--o{ PROCESSING_RUN : governs
    PROCESSING_RUN ||--o{ PROCESSING_RUN_OFFSET : seals
    PROCESSING_RUN ||--o{ PROCESSING_STEP_ATTEMPT : records
    PROCESSING_RUN ||--o{ TOPIC_ITEM : assigns
    PROCESSING_RUN ||--o{ TOPIC_OBSERVATION : evaluates
    PROCESSING_RUN ||--o{ TREND_OBSERVATION : evaluates

    TOPIC ||--o{ TOPIC_ITEM : contains
    CONTENT_ITEM ||--o{ TOPIC_ITEM : contributes_to
    TOPIC ||--o{ TOPIC_OBSERVATION : observed_as
    TOPIC ||--o{ TREND : generates
    TOPIC_OBSERVATION ||--o| TREND : may_create
    TOPIC_OBSERVATION ||--o| TREND_OBSERVATION : informs
    TREND ||--o{ TREND_OBSERVATION : observed_as

    SCRAPER_CONFIG {
        string source PK
        boolean enabled
        boolean schedule_enabled
        string schedule_timezone
        time schedule_anchor_time
        int schedule_interval_minutes
        string schedule_target_scope
        object runtime_overrides
        int revision
        datetime created_at
        datetime updated_at
    }
    SCRAPER_SEED_CHANNEL {
        uuid seed_channel_id PK
        string source FK
        string target_key
        string display_name
        boolean is_active
        object channel_config
        datetime created_at
        datetime updated_at
    }
    SCRAPER_KEYWORD {
        uuid keyword_id PK
        string source FK
        string query
        string origin_type
        uuid origin_topic_id FK
        boolean is_active
        datetime created_at
        datetime updated_at
    }
    SCRAPER_RUN {
        uuid run_id PK
        uuid command_id UK
        string scraper_poll_id UK
        string source FK
        string trigger
        string status
        string health_status
        int config_revision
        datetime requested_at
        datetime started_at
        datetime finished_at
        int targets_requested
        int targets_failed
        int items_published
        object error
    }
    CONTENT_ITEM {
        uuid id PK
        string source
        string external_id
        string content_type
        string canonical_url
        datetime published_at
        datetime first_seen_at
        datetime last_seen_at
    }
    ITEM_OBSERVATION {
        uuid id PK
        uuid content_item_id FK
        int schema_version
        datetime collected_at
        datetime stored_at
        string kafka_topic
        int kafka_partition
        bigint kafka_offset
        datetime observed_published_at
        object content_snapshot
        object author_snapshot
        object source_specific
    }
    METRIC_SNAPSHOT {
        uuid id PK, FK
        datetime observed_at
        string method
        bigint views
        bigint likes
        bigint comments
        bigint shares
        bigint reposts
        bigint quotes
        bigint saves
    }
    DISCOVERY_OBSERVATION {
        uuid id PK, FK
        string method
        string scope
        string target_snapshot
        string query
    }
    PROCESSOR_CONFIG {
        uuid id PK
        string name
        object schedule
        object filter_config
        object algorithm_config
        int revision
        datetime created_at
        datetime updated_at
    }
    PROCESSING_RUN {
        uuid id PK
        uuid processor_config_id FK
        int config_revision
        object config_snapshot
        uuid batch_id
        enum trigger_type
        enum status
        enum current_step
        object item_counts
        object output_counts
        datetime created_at
        datetime started_at
        datetime completed_at
        object error
    }
    PROCESSING_RUN_OFFSET {
        uuid id PK
        uuid processing_run_id FK
        string topic
        int partition
        bigint start_offset
        bigint last_offset
    }
    PROCESSING_STEP_ATTEMPT {
        uuid id PK
        uuid processing_run_id FK
        enum step
        int attempt_number
        enum status
        datetime started_at
        datetime completed_at
        object error
    }
    TOPIC {
        uuid id PK
        string canonical_name
        datetime created_at
        datetime updated_at
        datetime last_observed_at
    }
    TOPIC_ITEM {
        uuid id PK
        uuid topic_id FK
        uuid content_item_id FK, UK
        uuid assigned_by_run_id FK
        datetime assigned_at
        number relevance_score
    }
    TOPIC_OBSERVATION {
        uuid id PK
        uuid topic_id FK
        uuid processing_run_id FK
        datetime window_start
        datetime window_end
        datetime observed_at
        enum status
        enum enough_data
        int new_item_count
        int seed_channel_item_count
        int outside_seed_item_count
        int independent_author_count
        int platform_count
        number outside_seed_author_ratio
        enum activity_direction
        object coverage
        object[] reasons
    }
    TREND {
        uuid id PK
        uuid topic_id FK
        uuid created_from_topic_observation_id FK
        enum current_status
        object analysis
        datetime created_at
        datetime confirmed_at
        datetime closed_at
        datetime archived_at
        datetime updated_at
    }
    TREND_OBSERVATION {
        uuid id PK
        uuid trend_id FK
        uuid topic_observation_id FK
        uuid processing_run_id FK
        datetime window_start
        datetime window_end
        datetime observed_at
        enum status
        enum enough_data
        number trend_score
        number burst_score
        number velocity_score
        number spread_score
        object score_inputs
        object evidence
        object[] reasons
    }
```

### 2.3 Core rules

1. One scraper config exists per source. Seed channels are unique by `(source, target_key)`; keywords are lowercased and unique by `(source, query)`. Runtime overrides are optional and never contain credentials.
2. `SCRAPER_RUN` keeps execution metadata and the immutable control payload used for retries, without scraped content. `command_id` provides backend idempotency; `scraper_poll_id` identifies the scraper poll. A partial unique source index permits at most one unfinished run per source, including paused and pending-control states.
3. A content item is unique by `(source, external_id)`. Kafka `event_id` becomes `ITEM_OBSERVATION.id`; metrics and discovery share that ID. Missing values remain `null`, distinct from observed zero.
4. A processing run stores its effective config snapshot and sealed offset range per Kafka partition. Offset rows are unique by `(processing_run_id, topic, partition)`; step attempts are unique by `(processing_run_id, step, attempt_number)`.
5. Each item has at most one current Topic membership. Topic observations are immutable and preserve `UNKNOWN` for insufficient conditions.
6. A Topic may have several Trend episodes over time but at most one active episode. TrendScore and its components remain `null` when history, calibration, or comparable coverage is insufficient.
7. Analysis and evidence are bounded current objects. Analysis history, membership history, and a separate channel profile are outside MVP.

### 2.4 Open decisions

- Define filtering, retention, evidence limits, Processor step enums, retry policy, and durable checkpoints.
- Define clustering state for matching Topics across batches and the internal shapes of `coverage`, `score_inputs`, `evidence`, and `analysis`.
- Revise the existing trend API to align with the approved physical model.

### 2.5 MongoDB decision

MongoDB is selected because source payloads and evidence data are polymorphic, while most reads follow aggregate boundaries such as one item with an observation or one Trend with its observations. Bounded values are embedded in their owning document; unbounded histories and independently queried data remain separate collections.

MongoDB does not enforce foreign keys. The Backend and Processor validate references in application logic, use unique indexes for identity rules, and use replica-set transactions where one operation must update multiple collections atomically. The rationale and revisit conditions are recorded in [ADR-0008](adr/0008-mongodb-aggregate-persistence-model.md).

## 3. MongoDB Physical Model

The approved model maps the 17 logical entities to 12 collections. It embeds bounded values read with their parent and keeps unbounded histories in separate collections. Root `_id` values use lowercase UUIDv7 strings, except `scraper_configs._id`, which is the source name. Timestamps use BSON UTC dates; enums use strings.

### 3.1 MongoDB collection schemas

`Required = Conditional` means the field is required only when its parent object exists or its stated business condition is true. Dotted paths describe embedded fields; `[]` describes array elements. UUIDv7 values are stored as lowercase BSON strings for consistent use by Go, Python, Kafka, and the public API.

#### `scraper_configs`

One document per scraper source.

| Field path | BSON type | Required | Constraints/default | Description |
| :--- | :--- | :--- | :--- | :--- |
| `_id` | string | Yes | `threads`, `tiktok`, `youtube`, `news`; immutable | Scraper source and document identity. |
| `is_enabled` | bool | Yes | Default `true` | Allows the Backend to dispatch polls to this scraper. |
| `schedule` | object | Yes | Closed object | Scheduled-poll configuration. |
| `schedule.is_enabled` | bool | Yes | Default `false` | Enables automatic polling. |
| `schedule.timezone` | string | Yes | IANA timezone | Timezone used to interpret the daily anchor. |
| `schedule.anchor_time` | string | Yes | `HH:mm` | First scheduled time of each local day. |
| `schedule.interval_minutes` | int | Yes | `> 0` | Minutes between scheduled polls. |
| `schedule.target_scope` | string | No | `ALL`, `SEEDS`, `KEYWORDS`; missing means `ALL`; News never `KEYWORDS` | Target groups each scheduled run polls. |
| `runtime_overrides` | object or null | No | Default `null`; no secrets | Optional values sent to the scraper; omitted values use scraper defaults. |
| `revision` | int | Yes | Starts at `1`; increases on change | Configuration revision recorded by scraper runs. |
| `created_at` | date | Yes | UTC; immutable | Creation time. |
| `updated_at` | date | Yes | UTC | Last configuration change. |

#### `scraper_seed_channels`

Targets crawled directly by one scraper source.

| Field path | BSON type | Required | Constraints/default | Description |
| :--- | :--- | :--- | :--- | :--- |
| `_id` | string | Yes | UUIDv7; immutable | Seed-channel identity. |
| `source` | string | Yes | Source enum | Owning scraper source. |
| `target_key` | string | Yes | Non-empty | Exact target value sent to the private poll API. |
| `display_name` | string | Yes | Non-empty | Human-readable target name. |
| `is_active` | bool | Yes | Default `true` | Whether the target may be selected for a poll. |
| `channel_config` | object or null | No | Default `null` | Source-specific metadata required by YouTube or News. |
| `created_at` | date | Yes | UTC; immutable | Creation time. |
| `updated_at` | date | Yes | UTC | Last update time. |

#### `scraper_keywords`

Search terms owned by one scraper source.

| Field path | BSON type | Required | Constraints/default | Description |
| :--- | :--- | :--- | :--- | :--- |
| `_id` | string | Yes | UUIDv7; immutable | Keyword identity. |
| `source` | string | Yes | Source enum | Scraper that executes this keyword. |
| `query` | string | Yes | Trimmed, lowercase, non-empty | Search query stored in canonical form. |
| `origin` | object | Yes | Closed object | Where the keyword came from. |
| `origin.type` | string | Yes | `USER` or `TOPIC` | Keyword origin type. |
| `origin.topic_id` | string or null | Conditional | UUIDv7 for `TOPIC`; otherwise `null` | Topic that suggested the keyword. |
| `is_active` | bool | Yes | Default `true` | Whether the keyword may be selected for a poll. |
| `created_at` | date | Yes | UTC; immutable | Creation time. |
| `updated_at` | date | Yes | UTC | Last update time. |

#### `scraper_runs`

Execution history for scraper polls. Internal command snapshots preserve the exact targets and supplied overrides across retries and server restarts; they contain no scraped items.

| Field path | BSON type | Required | Constraints/default | Description |
| :--- | :--- | :--- | :--- | :--- |
| `_id` | string | Yes | UUIDv7; immutable | Backend run identity. |
| `command_id` | string | Yes | UUIDv7; unique | Idempotency identity sent to the scraper. |
| `scraper_poll_id` | string or null | No | Partial unique when non-null | Poll identity returned by the scraper. |
| `source` | string | Yes | Source enum | Scraper that executes the run. |
| `trigger` | string | Yes | `SCHEDULED` or `MANUAL` | How the run was requested. |
| `status` | string | Yes | `QUEUED`, `RUNNING`, `PAUSE_REQUESTED`, `PAUSED`, `RESUME_REQUESTED`, `CANCEL_REQUESTED`, `COMPLETED`, `FAILED`, `CANCELLED`, `UNKNOWN` | Current aggregate execution status; `UNKNOWN` means the outcome cannot be confirmed. |
| `health_status` | string or null | Yes | `HEALTHY`, `DEGRADED`, `DOWN`; default `null` | Observed terminal collection coverage, independent of execution status. |
| `config_revision` | int | Yes | `>= 1` | Scraper config revision used by the run. |
| `control_revision` | long | No | Default `0`; non-negative | Revision of the latest durable control intent. |
| `control_action` | string | No | Empty for legacy; `pause`, `resume`, `cancel` | Latest action; a newer intent supersedes an undelivered older one. |
| `control_requested_at` | date or null | No | Default `null` | Acceptance time of the latest intent. |
| `acknowledged_control_revision` | long | No | Default `0`; no greater than control revision | Latest intent received by the scraper; effective state remains separately confirmed. |
| `snapshot_revision` | long | No | Default `0`; non-negative; internal | Latest accepted scraper snapshot ordering guard. |
| `requested_at` | date | Yes | UTC; immutable | Request acceptance time. |
| `started_at` | date or null | Yes | Default `null` | Execution start time. |
| `finished_at` | date or null | Yes | Default `null` | Terminal completion time. |
| `counts` | object | Yes | Closed object | Aggregate run counters. |
| `counts.targets_requested` | long | Yes | Default `0`; `>= 0` | Number of targets requested. |
| `counts.targets_failed` | long | Yes | Default `0`; `>= 0` | Number of targets that failed. |
| `counts.items_published` | long | Yes | Default `0`; `>= 0` | Number of Kafka items published. |
| `counts.media_discovered`, `counts.media_stored`, `counts.media_failed` | long or null | No | `>= 0` when reported | Image references discovered, available in storage, or failed. Legacy absence means unknown. |
| `counts.media_bytes_stored`, `counts.items_media_incomplete` | long or null | No | `>= 0` when reported | Newly uploaded bytes and items whose media coverage is incomplete/unknown. |
| `error` | object or null | Yes | Default `null` | Terminal error summary without secrets. |
| `input` | object | Yes | Immutable; internal only | Exact control payload saved before dispatch. |
| `input.targets` | array of objects | Yes | Non-empty; immutable | Complete `SEED` and `KEYWORD` definitions from the private API contract in `04-api.md` §6. |
| `input.options` | object or null | Yes | Supplied overrides only | Omitted fields still use scraper environment defaults. |
| `revision` | long | Yes | Starts at `1`; internal only | Compare-and-swap guard against stale progress updates. |
| `updated_at` | date | Yes | UTC; internal only | Last confirmed update; bounds loss-of-contact tolerance. |

#### `content_items`

Stable identity and current Topic membership for one source item.

| Field path | BSON type | Required | Constraints/default | Description |
| :--- | :--- | :--- | :--- | :--- |
| `_id` | string | Yes | UUIDv7; immutable | Internal item identity. |
| `source` | string | Yes | Source enum | Source platform. |
| `external_id` | string | Yes | Non-empty | Stable platform item ID. |
| `content_type` | string | Yes | Contract enum | Video, post, article, quote, or repost. |
| `canonical_url` | string | Yes | Absolute URL | Current canonical item URL. |
| `published_at` | date or null | Yes | Never replaced by collection time | Verified source publication time. |
| `first_seen_at` | date | Yes | UTC; immutable | First accepted observation time. |
| `last_seen_at` | date | Yes | `>= first_seen_at` | Latest accepted observation time. |
| `topic_membership` | object or null | Yes | Default `null` | Current one-Topic membership. |
| `topic_membership.topic_id` | string | Conditional | UUIDv7 reference | Assigned Topic. |
| `topic_membership.assigned_by_run_id` | string | Conditional | UUIDv7 reference | Processing run that created the assignment. |
| `topic_membership.assigned_at` | date | Conditional | UTC | Assignment time. |
| `topic_membership.relevance_score` | double or null | Conditional | `0..1` when present | Semantic relevance to the Topic. |

#### `item_observations`

One accepted `RawPostEvent`; metrics and discovery are embedded one-to-one snapshots.

| Field path | BSON type | Required | Constraints/default | Description |
| :--- | :--- | :--- | :--- | :--- |
| `_id` | string | Yes | Kafka `event_id`; UUIDv7; immutable | Observation and replay-deduplication identity. |
| `content_item_id` | string | Yes | UUIDv7 reference | Stable item being observed. |
| `schema_version` | int | Yes | `>= 1` | Raw event contract version. |
| `collected_at` | date | Yes | UTC; immutable | Time the scraper collected the item. |
| `stored_at` | date | Yes | UTC; immutable | Time the Processor persisted the event. |
| `observed_published_at` | date or null | Yes | Source value from this event | Publication time observed in this event. |
| `kafka` | object | Yes | Closed object | Kafka origin coordinates. |
| `kafka.topic` | string | Yes | Raw topic name | Kafka topic containing the event. |
| `kafka.partition` | int | Yes | `>= 0` | Kafka partition. |
| `kafka.offset` | long | Yes | `>= 0` | Offset within the partition. |
| `content` | object | Yes | Follows `trend-data.md` | Content snapshot from the event. |
| `content.title` | string or null | Yes | No fabricated title | Original title. |
| `content.text` | string or null | Yes | Preserve accepted source text | Text used by the Processor. |
| `content.tags` | array<string> or null | Yes | No fabricated tags | Observed hashtags or tags. |
| `content.language` | string or null | Yes | Language code when observed | Observed language. |
| `content.thumbnail_url` | string or null | Yes | Absolute URL when present | Thumbnail URL. |
| `content.duration_seconds` | int or null | Yes | `>= 0` | Video duration. |
| `author` | object | Yes | Follows `trend-data.md` | Author or publisher snapshot. |
| `author.external_id` | string or null | Yes | Stable source identity when known | Author/channel identity. |
| `author.username` | string or null | Yes | — | Platform username. |
| `author.display_name` | string or null | Yes | Not sufficient for identity | Display name. |
| `author.followers` | long or null | Yes | `>= 0` | Followers observed at collection time. |
| `author.verified` | bool or null | Yes | — | Verification state when observed. |
| `metrics` | object | Yes | One snapshot per event | Engagement snapshot. |
| `metrics.observed_at` | date | Yes | UTC | Metric observation time. |
| `metrics.method` | string | Yes | Contract enum | Metric collection method. |
| `metrics.views` | long or null | Yes | `>= 0` | Observed views. |
| `metrics.likes` | long or null | Yes | `>= 0` | Observed likes. |
| `metrics.comments` | long or null | Yes | `>= 0` | Observed comments. |
| `metrics.shares` | long or null | Yes | `>= 0` | Observed shares. |
| `metrics.reposts` | long or null | Yes | `>= 0` | Observed reposts. |
| `metrics.quotes` | long or null | Yes | `>= 0` | Observed quotes. |
| `metrics.saves` | long or null | Yes | `>= 0` | Observed saves. |
| `discovery` | object | Yes | One path per event | How the scraper found the item. |
| `discovery.method` | string | Yes | Contract enum | Discovery method. |
| `discovery.scope` | string | Yes | `seed` or `expanded` | Discovery scope. |
| `discovery.target` | string or null | Yes | — | Seed account, channel, or RSS target. |
| `discovery.query` | string or null | Yes | — | Keyword or hashtag used. |
| `source_specific` | object | Yes | Default `{}` | Source fields not used by common processing. |

#### `processor_configs`

Editable Processor configuration.

| Field path | BSON type | Required | Constraints/default | Description |
| :--- | :--- | :--- | :--- | :--- |
| `_id` | string | Yes | UUIDv7; immutable | Processor configuration identity. |
| `name` | string | Yes | Non-empty | Human-readable configuration name. |
| `revision` | int | Yes | Starts at `1`; increases on change | Configuration revision. |
| `schedule` | object | Yes | Closed object | Processing schedule. |
| `schedule.is_enabled` | bool | Yes | Default `false` | Enables scheduled processing. |
| `schedule.timezone` | string | Yes | IANA timezone | Schedule timezone. |
| `schedule.anchor_time` | string | Yes | `HH:mm` | First processing time of each local day. |
| `schedule.interval_minutes` | int | Yes | `> 0` | Minutes between scheduled runs. |
| `filter_config` | object | Yes | No secrets | Preprocess admission and quality rules. |
| `algorithm_config` | object | Yes | No model credentials | Clustering, scoring, and analysis parameters. |
| `created_at` | date | Yes | UTC; immutable | Creation time. |
| `updated_at` | date | Yes | UTC | Last configuration update. |

#### `processing_runs`

One Processor execution with bounded Kafka offsets and step-attempt history embedded.

| Field path | BSON type | Required | Constraints/default | Description |
| :--- | :--- | :--- | :--- | :--- |
| `_id` | string | Yes | UUIDv7; immutable | Processing run identity. |
| `processor_config_id` | string | Yes | UUIDv7 reference | Configuration used by the run. |
| `config_revision` | int | Yes | `>= 1` | Configuration revision used. |
| `config_snapshot` | object | Yes | Immutable after start | Effective configuration for replay and audit. |
| `batch_id` | string or null | Yes | UUID after offsets are sealed | Stable Kafka input-set identity. |
| `trigger_type` | string | Yes | Processing trigger enum | How the run was requested. |
| `status` | string | Yes | Processing-run status enum | Aggregate run status. |
| `current_step` | string or null | Yes | Processing-step enum | Step currently executing. |
| `offsets` | array<object> | Yes | Default `[]`; bounded by input partitions | Sealed Kafka input ranges. |
| `offsets[].topic` | string | Conditional | Non-empty | Kafka topic. |
| `offsets[].partition` | int | Conditional | `>= 0` | Kafka partition. |
| `offsets[].start_offset` | long | Conditional | `>= 0` | First included offset. |
| `offsets[].last_offset` | long | Conditional | `>= start_offset` | Last included offset. |
| `step_attempts` | array<object> | Yes | Default `[]`; append-only | Execution and retry history for real steps. |
| `step_attempts[].id` | string | Conditional | UUIDv7 | Attempt identity. |
| `step_attempts[].step` | string | Conditional | Processing-step enum | Executed step. |
| `step_attempts[].attempt_number` | int | Conditional | Starts at `1` per step | Retry number. |
| `step_attempts[].status` | string | Conditional | Step-status enum | Attempt status. |
| `step_attempts[].started_at` | date | Conditional | UTC | Attempt start time. |
| `step_attempts[].completed_at` | date or null | Conditional | UTC | Attempt completion time. |
| `step_attempts[].error` | object or null | Conditional | Default `null` | Attempt error summary. |
| `item_counts` | object | Yes | Default `{}` | Input and admission counters. |
| `output_counts` | object or null | Yes | Default `null` | Topic and Trend output counters when available. |
| `created_at` | date | Yes | UTC; immutable | Run creation time. |
| `started_at` | date or null | Yes | Default `null` | Execution start time. |
| `completed_at` | date or null | Yes | Default `null` | Terminal completion time. |
| `error` | object or null | Yes | Default `null` | Run-level error summary. |

#### `topics`

Stable semantic-group identity. Topic members are queried through `content_items.topic_membership.topic_id`; no unbounded item array is stored here.

| Field path | BSON type | Required | Constraints/default | Description |
| :--- | :--- | :--- | :--- | :--- |
| `_id` | string | Yes | UUIDv7; immutable | Topic identity. |
| `canonical_name` | string | Yes | Non-empty | Current representative Topic name. |
| `created_at` | date | Yes | UTC; immutable | Topic creation time. |
| `updated_at` | date | Yes | UTC | Last Topic metadata change. |
| `last_observed_at` | date or null | Yes | Default `null` | Cached latest Topic observation time. |

#### `topic_observations`

Immutable output of one Topic evaluation.

| Field path | BSON type | Required | Constraints/default | Description |
| :--- | :--- | :--- | :--- | :--- |
| `_id` | string | Yes | UUIDv7; immutable | Topic-observation identity. |
| `topic_id` | string | Yes | UUIDv7 reference | Evaluated Topic. |
| `processing_run_id` | string | Yes | UUIDv7 reference | Run that produced the observation. |
| `window` | object | Yes | Closed object | Evaluated time window. |
| `window.start` | date | Yes | UTC | Window start. |
| `window.end` | date | Yes | `> window.start` | Window end. |
| `observed_at` | date | Yes | UTC | Evaluation time. |
| `status` | string | Yes | Topic-status enum | Topic evaluation result. |
| `enough_data` | string | Yes | `TRUE`, `FALSE`, `UNKNOWN` | Whether the evaluation has sufficient comparable data. |
| `activity_direction` | string | Yes | `INCREASING`, `STABLE`, `FALLING`, `UNKNOWN` | Direction of new activity. |
| `counts` | object | Yes | Nonnegative counters | Evaluation aggregates. |
| `counts.new_items` | int | Yes | `>= 0` | New related items in the window. |
| `counts.seed_channel_items` | int | Yes | `>= 0` | Related items from seed authors. |
| `counts.outside_seed_items` | int | Yes | `>= 0` | Related items from authors outside the seed set. |
| `counts.independent_authors` | int | Yes | `>= 0` | Distinct reliably identified authors. |
| `counts.platforms` | int | Yes | `>= 0` | Represented source platforms. |
| `outside_seed_author_ratio` | double or null | Yes | `0..1` | Share of identified authors outside the seed set. |
| `coverage` | object | Yes | Immutable | Collection scope used to judge comparability. |
| `reasons` | array<object> | Yes | Default `[]` | Structured reason codes supporting the status. |

#### `trends`

One attention episode associated with a Topic.

| Field path | BSON type | Required | Constraints/default | Description |
| :--- | :--- | :--- | :--- | :--- |
| `_id` | string | Yes | UUIDv7; immutable | Trend identity. |
| `topic_id` | string | Yes | UUIDv7 reference | Topic represented by this episode. |
| `created_from_topic_observation_id` | string | Yes | UUIDv7 reference | Topic observation that created the candidate. |
| `current_status` | string | Yes | Trend-status enum | Current lifecycle projection. |
| `analysis` | object or null | Yes | Default `null`; current version only | Current optional LLM analysis. |
| `analysis.summary` | string | Conditional | Non-empty | Generated Trend summary. |
| `analysis.keywords` | array<string> | Conditional | Bounded | Display keywords. |
| `analysis.sentiment` | object | Conditional | Model output | Current sentiment result. |
| `analysis.risk_level` | string or null | Conditional | Analysis enum when available | Current risk classification. |
| `analysis.generated_at` | date | Conditional | UTC | Analysis generation time. |
| `analysis.model` | string | Conditional | Non-empty | Model or analysis-version identity. |
| `analysis.source_trend_observation_id` | string | Conditional | UUIDv7 reference | Trend observation analyzed. |
| `created_at` | date | Yes | UTC; immutable | Candidate creation time. |
| `confirmed_at` | date or null | Yes | First `RISING` transition | Confirmation time. |
| `closed_at` | date or null | Yes | `ENDED` or `DISMISSED` transition | Episode closure time. |
| `archived_at` | date or null | Yes | `ARCHIVED` transition | Archive time. |
| `updated_at` | date | Yes | UTC | Last lifecycle or analysis update. |

#### `trend_observations`

Immutable lifecycle and experimental TrendScore result for one window.

| Field path | BSON type | Required | Constraints/default | Description |
| :--- | :--- | :--- | :--- | :--- |
| `_id` | string | Yes | UUIDv7; immutable | Trend-observation identity. |
| `trend_id` | string | Yes | UUIDv7 reference | Evaluated Trend. |
| `topic_observation_id` | string | Yes | UUIDv7 reference | Topic evidence used for evaluation. |
| `processing_run_id` | string | Yes | UUIDv7 reference | Run that produced the observation. |
| `window` | object | Yes | Closed object | Evaluated time window. |
| `window.start` | date | Yes | UTC | Window start. |
| `window.end` | date | Yes | `> window.start` | Window end. |
| `observed_at` | date | Yes | UTC | Evaluation time. |
| `status` | string | Yes | Trend-status enum | Lifecycle result after evaluation. |
| `enough_data` | string | Yes | `TRUE`, `FALSE`, `UNKNOWN` | Whether status and score may be evaluated reliably. |
| `score` | object | Yes | Closed object | Experimental TrendScore result. |
| `score.total` | double or null | Yes | `0..100` | Overall TrendScore. |
| `score.burst` | double or null | Yes | `0..1` | Burst component. |
| `score.velocity` | double or null | Yes | `0..1` | Velocity component. |
| `score.spread` | double or null | Yes | `0..1` | Spread component. |
| `score.inputs` | object | Yes | Immutable | Raw aggregates and parameter values used for calculation. |
| `evidence` | array<object> | Yes | Default `[]`; bounded | Representative evidence items. |
| `evidence[].content_item_id` | string | Conditional | UUIDv7 reference | Selected evidence item. |
| `evidence[].item_observation_id` | string | Conditional | UUIDv7 reference | Observation providing evidence metrics. |
| `evidence[].rank` | int | Conditional | `>= 1` | Display order. |
| `evidence[].reason` | string | Conditional | Reason-code enum | Why the item was selected. |
| `reasons` | array<object> | Yes | Default `[]` | Structured reasons supporting status and score availability. |

Embedded logical mappings: `METRIC_SNAPSHOT → item_observations.metrics`, `DISCOVERY_OBSERVATION → item_observations.discovery`, `TOPIC_ITEM → content_items.topic_membership`, `PROCESSING_RUN_OFFSET → processing_runs.offsets[]`, and `PROCESSING_STEP_ATTEMPT → processing_runs.step_attempts[]`. No parent document contains an unbounded item or observation array.

### 3.2 Required indexes

| Collection | Index | Purpose |
| :--- | :--- | :--- |
| `scraper_seed_channels` | unique `(source, target_key)` | Prevent duplicate targets per source. |
| `scraper_keywords` | unique `(source, query)` | Prevent duplicate normalized keywords per source. |
| `scraper_runs` | unique `command_id`; partial unique `scraper_poll_id` when string; partial unique `source` while status is unfinished (including paused and pending-control states); `(source, requested_at desc, _id)` | Preserve command/poll identity, enforce one active run per source, and serve source history. |
| `content_items` | unique `(source, external_id)` | Upsert one stable item across repeated crawls. |
| `content_items` | `(topic_membership.topic_id, published_at)` | Read current Topic members by time. |
| `item_observations` | unique `(kafka.topic, kafka.partition, kafka.offset)` | Prevent duplicate persistence of one Kafka record. |
| `item_observations` | `(content_item_id, collected_at)` | Read an item's observation history. |
| `processing_runs` | `(status, created_at)`; `batch_id` | Operate runs and find retries of the same batch. |
| `topic_observations` | `(topic_id, observed_at)` | Read Topic history chronologically. |
| `trends` | `(topic_id, current_status)`; `(current_status, updated_at)` | Find Topic episodes and active/ranked Trend lists. |
| `trend_observations` | `(trend_id, observed_at)` | Read Trend lifecycle history chronologically. |

TTL indexes are deferred until evidence survival and collection-specific retention periods are defined.

### 3.3 References and integrity

MongoDB does not enforce SQL-style foreign key constraints. This model uses manual references such as `content_item_id`, `topic_id`, and `trend_id`; the stored value has the same type as the target document `_id`. `$jsonSchema` validators can enforce field presence and type but cannot prove that the referenced document exists.

The owning Backend or Processor must validate reference existence, define deletion behavior, and use a multi-document transaction when related writes must succeed or fail together. Queries may resolve references with a second query or `$lookup`. Use manual references rather than DBRefs; DBRefs do not add referential enforcement and are not resolved automatically by MongoDB.


Migration index và quy tắc revision/state của scraper run được mô tả tại [scraper-run-control.md](scraper-run-control.md). Migration yêu cầu maintenance window không có run hoạt động và backend writes đã dừng; không tự sửa index khi service đang phục vụ.


## API read indexes and reconstructible cache (v0.9.12)

[ADR-0051](adr/0051-redis-api-cache-aside.md) uses database 2 of the existing Coolify Redis resource for production API result data, under thesis:api:v1 keys. It is not an authoritative database or a worker cache. Entries have finite TTLs and an API-wide generation fence; global memory and persistence policy belong to the shared resource. Only the disposable local Redis has a 128 MiB maxmemory limit. Losing Redis must not lose committed MongoDB data.

Bootstrap adds these non-unique secondary indexes idempotently, using Vietnamese collation (`locale: vi`, `strength: 2`) for analytical list reads:

| Collection | Index | Ordered keys |
|---|---|---|
| topics | api_topics_namespace_recent | namespace:1, last_seen_at:-1, _id:1 |
| trends | api_trends_topic_open | topic_id:1, namespace:1, status:1, updated_at:-1, _id:1 |
| topic_observations | api_topic_latest | topic_id:1, observed_at:-1, _id:-1 |
| trend_observations | api_trend_latest | trend_id:1, observed_at:-1, _id:-1 |
| topic_assignments | api_current_membership_days | topic_id:1, run_id:1, published_at:1, source:1 |

These are additive metadata changes, not record migrations. The integration fixture verifies the matching-collation latest-observation query selects `api_topic_latest`; it does not claim every possible filter/sort uses an index or avoids a sort. See [local verification](v0.9.12-verification.md) for measured API behavior and limitations.
