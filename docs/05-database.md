# Database schema

> Source-reviewed on 2026-12-24; analytical collections and pipeline parameters reviewed again on 2026-12-28 against v0.9.30. This reference describes the implemented MongoDB write contracts: 43 collections, their nested documents, identities, indexes and update rules. It does not certify the installed indexes or existing data of a production deployment.

## 1. Storage conventions

MongoDB holds accepted observations, Backend control state and Processor analytical output. Scrapers publish Kafka events and do not access MongoDB. Media bytes and backup archives live in S3-compatible/remote object storage; MongoDB stores their references. Redis response caches and worker in-memory jobs are reconstructible and are not collections in this schema. Architecture rationale is in the [SAD](03-architecture.md); API representations are in the [API contract](04-api.md).

- Collection and field names below are exact persisted names. API read structs often project only a subset, rename fields or add computed values; those responses are not the physical schema.
- IDs are strings unless explicitly `objectId`. UUIDs are stored as strings, not BSON UUID binary. `run_logs._id` is an ObjectId. Singleton keys and deterministic identity recipes are stated per collection.
- `date` means a BSON UTC datetime with millisecond precision. Raw-event ISO timestamps remain strings inside `item_observations`, including nested transcript/comment/media metadata. Derived document timestamps are converted to BSON dates where specified.
- Python integer values encode as BSON int32 or int64 according to magnitude; Go int64 fields encode as int64. Floating values encode as double. Embeddings/centroids use generic binary subtype 0 containing float32 bytes, rather than JSON arrays or a MongoDB vector index.
- **Presence**: `R` = emitted by the current writer when this shape is written; `O` = conditional/omitted or legacy-compatible. `null allowed` explicitly permits a stored BSON null. A nested shape's R fields apply only when its parent exists and is non-null. Historical records may predate newer R fields.
- **Default**: `—` means no database default and no fixed default asserted here. `App insert` is an application initialization value. `Worker fallback` is the Python job parser's missing-field fallback, which can differ from Backend defaults used to seed current configuration. Actual effective settings are stored in `processing_config.parameters` and run snapshots. Deploy-specific secrets/configuration values are not copied into this document.
- **Key / Constraints**: `PK` is `_id`; `REF` marks a logical reference. MongoDB enforces `_id` and the unique/partial/TTL indexes listed below. The checked-in bootstrap does not create collection JSON Schema validators or foreign keys. `App:` constraints describe writer/service checks, not database guarantees. No reference has database `ON DELETE CASCADE` behavior.
- An open `document<string, T>` intentionally allows dynamic keys but fixes their value type. Diagnostic/audit maps explicitly accepting arbitrary BSON values are not closed records; their producer owns additional keys.

## 2. Collection directory


| Group | Collections |
| --- | --- |
| Accepted source data | [content_items](#content_items), [item_observations](#item_observations), [item_documents](#item_documents), [item_comments](#item_comments) |
| Enrichment and caches | [media_ocr](#media_ocr), [document_embeddings](#document_embeddings), [query_embeddings](#query_embeddings), [composed_texts](#composed_texts), [llm_analysis_cache](#llm_analysis_cache) |
| Per-run analytical artifacts | [run_documents](#run_documents), [run_clusters](#run_clusters), [run_cluster_maps](#run_cluster_maps), [topic_assignments](#topic_assignments) |
| Topics and trends | [topics](#topics), [topic_observations](#topic_observations), [topic_analyses](#topic_analyses), [topic_checks](#topic_checks), [trends](#trends) |
| Discovery policy | [keyword_proposals](#keyword_proposals), [keyword_policy](#keyword_policy) |
| Scraper control | [scraper_configs](#scraper_configs), [scraper_seed_channels](#scraper_seed_channels), [scraper_keywords](#scraper_keywords), [scraper_runs](#scraper_runs) |
| Pipeline control | [pipeline_runs](#pipeline_runs), [processing_config](#processing_config), [processing_config_history](#processing_config_history), [pipeline_schedule](#pipeline_schedule), [backtest_series](#backtest_series), [analytics_resets](#analytics_resets), [kafka_offset_resets](#kafka_offset_resets) |
| Authentication | [auth_users](#auth_users), [auth_sessions](#auth_sessions), [auth_login_states](#auth_login_states) |
| Operations and public site | [backup_settings](#backup_settings), [backup_runs](#backup_runs), [storage_stats](#storage_stats), [notification_settings](#notification_settings), [manual_actions](#manual_actions), [public_site_config](#public_site_config), [public_feedback](#public_feedback), [public_traffic](#public_traffic), [run_logs](#run_logs) |

Quick links: [relationships](#3-logical-relationships), [collection fields](#4-physical-collection-schema), [nested fields](#5-embedded-document-schema), [implemented indexes](#implemented-indexes), [name rules](#62-names).

## 3. Logical relationships

Each edge is an application reference, not an enforced foreign key. One item may have many observations, versions and assignments. A topic may have many trends, one per hot period. Optional/no-longer-existing referenced records are possible after admin resets, retention sweeps or historical writes. Singleton settings, content-addressed caches and aggregate counters intentionally stand alone.

### Source data and analytical subjects

```mermaid
erDiagram
    CONTENT_ITEMS {
        string _id PK
    }
    ITEM_OBSERVATIONS {
        string _id PK
        string content_item_id FK
    }
    ITEM_DOCUMENTS {
        string _id PK
        string content_item_id FK
    }
    ITEM_COMMENTS {
        string _id PK
        string content_item_id FK
    }
    MEDIA_OCR {
        string _id PK
    }
    DOCUMENT_EMBEDDINGS {
        string _id PK
        string document_id FK
    }
    QUERY_EMBEDDINGS {
        string _id PK
    }
    COMPOSED_TEXTS {
        string _id PK
    }
    LLM_ANALYSIS_CACHE {
        string _id PK
    }
    RUN_DOCUMENTS {
        string _id PK
        string document_id FK
        string content_item_id FK
    }
    RUN_CLUSTERS {
        string _id PK
    }
    RUN_CLUSTER_MAPS {
        string _id PK
    }
    TOPIC_ASSIGNMENTS {
        string _id PK
        string topic_id FK
        string document_id FK
        string content_item_id FK
    }
    TOPICS {
        string _id PK
    }
    TOPIC_OBSERVATIONS {
        string _id PK
        string topic_id FK
        string trend_id FK
    }
    TOPIC_ANALYSES {
        string _id PK
        string topic_id FK
    }
    TRENDS {
        string _id PK
        string topic_id FK
    }
    PIPELINE_RUNS {
        string _id PK
    }
    CONTENT_ITEMS ||--o{ ITEM_OBSERVATIONS : observed
    CONTENT_ITEMS ||--o{ ITEM_DOCUMENTS : versioned
    CONTENT_ITEMS ||--o| ITEM_COMMENTS : sampled
    ITEM_DOCUMENTS ||--o{ DOCUMENT_EMBEDDINGS : encoded
    ITEM_DOCUMENTS ||--o{ RUN_DOCUMENTS : selected
    PIPELINE_RUNS ||--o{ RUN_DOCUMENTS : selects
    PIPELINE_RUNS ||--o{ RUN_CLUSTERS : clusters
    PIPELINE_RUNS ||--o{ RUN_CLUSTER_MAPS : maps
    ITEM_DOCUMENTS ||--o{ TOPIC_ASSIGNMENTS : current_topic
    TOPICS ||--o{ TOPIC_ASSIGNMENTS : current_posts
    TOPICS ||--o{ RUN_DOCUMENTS : posts_at_run
    TOPICS ||--o{ TOPIC_OBSERVATIONS : evaluated
    TOPICS ||--o{ TOPIC_ANALYSES : analyzed
    TOPICS ||--o{ TRENDS : hot_periods
    TRENDS ||--o{ TOPIC_OBSERVATIONS : numbers
```

### Discovery and orchestration

```mermaid
erDiagram
    TOPICS {
        string _id PK
    }
    KEYWORD_PROPOSALS {
        string _id PK
        string topic_id FK
    }
    KEYWORD_POLICY {
        string _id PK
    }
    SCRAPER_CONFIGS {
        string _id PK
    }
    SCRAPER_SEED_CHANNELS {
        string _id PK
    }
    SCRAPER_KEYWORDS {
        string _id PK
    }
    SCRAPER_RUNS {
        string _id PK
    }
    PIPELINE_RUNS {
        string _id PK
    }
    PROCESSING_CONFIG {
        string _id PK
    }
    PROCESSING_CONFIG_HISTORY {
        string _id PK
    }
    PIPELINE_SCHEDULE {
        string _id PK
    }
    BACKTEST_SERIES {
        string _id PK
    }
    ANALYTICS_RESETS {
        string _id PK
    }
    KAFKA_OFFSET_RESETS {
        string _id PK
    }
    TOPICS ||--o{ KEYWORD_PROPOSALS : proposes
    SCRAPER_CONFIGS ||--o{ SCRAPER_RUNS : snapshotted_source
    SCRAPER_CONFIGS ||--o{ SCRAPER_SEED_CHANNELS : owns_source
    SCRAPER_CONFIGS ||--o{ SCRAPER_KEYWORDS : owns_source
    TOPICS |o--o{ SCRAPER_KEYWORDS : optional_origin
    BACKTEST_SERIES |o--o{ PIPELINE_RUNS : dispatches
```

### Access, operations and public site

```mermaid
erDiagram
    AUTH_USERS {
        string _id PK
    }
    AUTH_SESSIONS {
        string _id PK
    }
    AUTH_LOGIN_STATES {
        string _id PK
    }
    BACKUP_SETTINGS {
        string _id PK
    }
    BACKUP_RUNS {
        string _id PK
    }
    STORAGE_STATS {
        string _id PK
    }
    NOTIFICATION_SETTINGS {
        string _id PK
    }
    MANUAL_ACTIONS {
        string _id PK
    }
    PUBLIC_SITE_CONFIG {
        string _id PK
    }
    PUBLIC_FEEDBACK {
        string _id PK
    }
    PUBLIC_TRAFFIC {
        string _id PK
    }
    RUN_LOGS {
        ObjectId _id PK
    }
    AUTH_USERS ||--o{ AUTH_SESSIONS : logs_in
    BACKUP_RUNS ||--o| STORAGE_STATS : measures
```

Additional references: observation/component provenance points back to `item_observations`; run arrays and producer-run fields point to `pipeline_runs`; `topic_assignments.topic_id` points to the topic a post belongs to; representative/sample/evidence/top-document arrays point to `item_documents`. Cache identities are configuration fingerprints, not MongoDB entity IDs. `manual_actions.subject_id` is polymorphic (topic or trend); `before`/`after` preserve action-specific changed values.

## 4. Physical collection schema

### Accepted source data

<a id="content_items"></a>
#### `content_items`

Current summary of a stable source item.

**Identity:** UUIDv5(source, external_id); unique (source, external_id). **Writes/lifecycle:** Summary fields are recomputed from accepted history.

**Source:** [apps/processor/src/trend_processor/preprocessing/selection.py](../apps/processor/src/trend_processor/preprocessing/selection.py).

| Field | BSON type / embedded shape | Presence / null | Default | Key | Constraints | Description |
| --- | --- | --- | --- | --- | --- | --- |
| `_id` | `string` | R | — | PK | DB: unique, immutable `_id`. | Deterministic UUIDv5 of source and external ID. |
| `source` | `string` | R | — | — | — | Origin platform: threads, tiktok, youtube, news, or facebook. |
| `external_id` | `string` | R | — | — | — | Source-side stable item identifier. |
| `content_type` | `string` | R | — | — | — | Latest observed content classification. |
| `canonical_url` | `string` | R | — | — | — | Canonical source URL from the latest observation. |
| `published_at` | `date` | R; null allowed | — | — | — | First non-null observed publication time, clamped when implausibly in the future. |
| `author_external_id` | `string` | R; null allowed | — | — | — | Latest observed source author identifier. |
| `first_seen_at` | `date` | R | — | — | — | Earliest collection timestamp among accepted observations. |
| `last_seen_at` | `date` | R | — | — | — | Latest collection timestamp among accepted observations. |
| `observation_count` | `int32/int64` | R | — | — | — | Recomputed count of distinct accepted source events for this item. |
| `latest_observation_id` | `string` | R | — | REF | Logical reference to `item_observations._id`; no DB FK. | Reference to item_observations._id selected by collection time and Kafka tie-break. |

<a id="item_observations"></a>
#### `item_observations`

Immutable accepted source observations.

**Identity:** _id = event_id; content_item_id is deterministic from (source, external_id). **Writes/lifecycle:** Insert-only; duplicate event IDs are replayed, not new observations.

**Source:** [apps/processor/src/trend_processor/preprocessing/records.py](../apps/processor/src/trend_processor/preprocessing/records.py).

Raw contract timestamps intentionally remain strings. Rebuilding a Kafka broker can reuse coordinates: the current kafka_coordinates index is non-unique.

| Field | BSON type / embedded shape | Presence / null | Default | Key | Constraints | Description |
| --- | --- | --- | --- | --- | --- | --- |
| `_id` | `string` | R | — | PK | DB: unique, immutable `_id`. | Event UUIDv7; identical to event_id, not the content item ID. |
| `schema_version` | `int32/int64` | R | — | — | — | RawPostEvent version; current producer version is 2. |
| `event_id` | `string` | R | — | — | — | Original source event UUIDv7 preserved unchanged. |
| `source` | `string` | R | — | — | — | Origin platform: threads, tiktok, youtube, news, or facebook. |
| `external_id` | `string` | R | — | — | — | Stable source-side post/video/article identifier. |
| `content_type` | `string` | R | — | — | — | video, post, quote, repost, or article. |
| `url` | `string` | R | — | — | — | Source URL or canonical seed URL, according to the containing record. |
| `published_at` | `string (ISO-8601 UTC)` | R; null allowed | — | — | — | Observed source publication time; null means the source did not establish it. |
| `collected_at` | `string (ISO-8601 UTC)` | R | — | — | — | Time the source observation was collected. |
| `content` | [RawContent](#rawcontent) | R | — | — | — | Source content plus optional collection outcomes. |
| `author` | [Author](#author) | R | — | — | — | Observed author metadata; unknown values remain null. |
| `metrics` | [MetricsSnapshot](#metricssnapshot) | R; null allowed | — | — | — | Unmodified observed source metrics. |
| `discovery` | [Discovery](#discovery) | R | — | — | — | Seed/expanded discovery evidence. |
| `source_specific` | [SourceSpecific](#sourcespecific) | R | — | — | — | Source extension metadata, not a uniform normalized document. |
| `content_item_id` | `string` | R | — | REF | Logical reference to `content_items._id`; no DB FK. | Reference to the stable content_items._id, independent of document version. |
| `kafka` | [KafkaPosition](#kafkaposition) | R | — | — | — | Original source Kafka coordinates retained for replay provenance. |
| `ingest_run_id` | `string` | R | — | REF | Logical reference to `pipeline_runs._id`; no DB FK. | Pipeline run that first accepted this event. |
| `stored_at` | `date` | R | — | — | — | Wall-clock time persistence or object archival completed. |

<a id="item_documents"></a>
#### `item_documents`

Versioned cleaned analysis documents, including documents later excluded from analysis.

**Identity:** UUIDv5(item, preprocessing version); unique (content_item_id, preprocessing_version). **Writes/lifecycle:** Replace/upsert same version; transcript/OCR updates can change text under the same ID. Embedding reuse also checks text_sha256.

**Source:** [apps/processor/src/trend_processor/preprocessing/selection.py](../apps/processor/src/trend_processor/preprocessing/selection.py).

| Field | BSON type / embedded shape | Presence / null | Default | Key | Constraints | Description |
| --- | --- | --- | --- | --- | --- | --- |
| `_id` | `string` | R | — | PK | DB: unique, immutable `_id`. | Deterministic UUIDv5 of content_item_id and preprocessing_version. |
| `content_item_id` | `string` | R | — | REF | Logical reference to `content_items._id`; no DB FK. | Reference to the stable content_items._id, independent of document version. |
| `preprocessing_version` | `string` | R | — | — | — | Version of cleaning/composition rules used to build this record. |
| `observation_id` | `string` | R | — | REF | Logical reference to `item_observations._id`; no DB FK. | Latest observation supplying title/body/tags for this build. |
| `source` | `string` | R | — | — | — | Origin platform: threads, tiktok, youtube, news, or facebook. |
| `channel` | `string` | R; null allowed | — | — | — | source:author channel key; null when no usable author identity exists. |
| `published_at` | `date` | R; null allowed | — | — | — | Observed source publication time; null means the source did not establish it. |
| `collected_at` | `date` | R | — | — | — | Time the source observation was collected. |
| `analysis_text` | `string` | R | — | — | — | Default composed text consumed by analysis and embeddings. |
| `text_parts` | `array<`[TextPart](#textpart)`>` | R | — | — | — | Per-component provenance and truncation of default analysis_text. |
| `char_length` | `int32/int64` | R | — | — | — | Character count of analysis_text. |
| `flags` | [DocumentFlags](#documentflags) | R | — | — | — | Explicit inclusion/exclusion diagnostics. |
| `parts` | [DocumentParts](#documentparts) | R | — | — | — | Cleaned separated components for alternate composition recipes. |
| `removed_hashtags` | `array<string>` | R | — | — | — | Generic/signature hashtags removed by cleaning. |
| `built_by_run_id` | `string` | R | — | REF | Logical reference to `pipeline_runs._id`; no DB FK. | Ingest/preprocessing run that last built this versioned document. |
| `built_at` | `date` | R | — | — | — | Wall-clock document build time. |

<a id="item_comments"></a>
#### `item_comments`

Latest useful anonymized comment sample for an item.

**Identity:** _id = content_item_id. **Writes/lifecycle:** Newer samples replace older ones; failed/skipped attempts do not overwrite an existing SUCCESS sample. CommentItem.published_at remains an ISO string.

**Source:** [apps/processor/src/trend_processor/storage/comments.py](../apps/processor/src/trend_processor/storage/comments.py).

| Field | BSON type / embedded shape | Presence / null | Default | Key | Constraints | Description |
| --- | --- | --- | --- | --- | --- | --- |
| `_id` | `string` | R | — | PK | DB: unique, immutable `_id`. | Same stable content item ID as content_item_id. |
| `content_item_id` | `string` | R | — | REF | Logical reference to `content_items._id`; no DB FK. | Reference to the stable content_items._id, independent of document version. |
| `source` | `string` | R | — | — | — | Origin platform: threads, tiktok, youtube, news, or facebook. |
| `status` | `string` | R; null allowed | — | — | — | SUCCESS, UNAVAILABLE, FAILED, or SKIPPED sample outcome. |
| `observed_at` | `date` | R | — | — | — | Sample time converted from the raw ISO timestamp, or collection/write fallback. |
| `order` | `string` | R; null allowed | — | — | — | Source-side sampling order. |
| `items` | `array<`[CommentItem](#commentitem)`>` | R | — | — | — | Freshest retained anonymized sample, not every comment ever observed. |
| `error_code` | `string` | R; null allowed | — | — | — | Latest accepted failure/skip reason. |
| `updated_at` | `date` | R | — | — | — | Latest application update time; analytical records may use evaluation time rather than wall time. |

### Enrichment and caches

<a id="media_ocr"></a>
#### `media_ocr`

OCR cache for archived image bytes and an OCR identity.

**Identity:** Image SHA-256 plus OCR identity key. **Writes/lifecycle:** Upsert; no TTL index.

**Source:** [apps/processor/src/trend_processor/storage/ocr.py](../apps/processor/src/trend_processor/storage/ocr.py).

| Field | BSON type / embedded shape | Presence / null | Default | Key | Constraints | Description |
| --- | --- | --- | --- | --- | --- | --- |
| `_id` | `string` | R | — | PK | DB: unique, immutable `_id`. | sha256:identity_key cache key. |
| `sha256` | `string` | R | — | — | — | Content digest of the archived immutable image bytes. |
| `identity_key` | `string` | R | — | — | — | Stable fingerprint of the producer configuration; separates incompatible cached/vector spaces. |
| `identity` | [OCRIdentity](#ocridentity) | R | — | — | — | Producer identity object for cached/OCR/vector results, or initial story snapshot on trends. |
| `status` | `string` | R | App result fallback: error | — | — | OCR outcome; current implementation writes success or error. |
| `text` | `string` | R | App result fallback: empty string | — | — | Recognized text, empty on an unsuccessful/empty result. |
| `regions` | `int32/int64` | R | App result fallback: 0 | — | — | Number of recognized regions, not bounding-box objects. |
| `error_type` | `string` | R; null allowed | — | — | — | OCR exception class/reason. |
| `seconds` | `double` | R; null allowed | — | — | — | Measured OCR execution duration. |
| `run_id` | `string` | R | — | — | — | Owning or producing pipeline run; a logical reference, not a database-enforced foreign key. |
| `created_at` | `date` | R | — | — | — | Creation time of this record; analytical records use evaluation time where noted. |

<a id="document_embeddings"></a>
#### `document_embeddings`

Reusable embeddings for analysis documents.

**Identity:** document_id:identity_key. **Writes/lifecycle:** Upsert by cache key; no TTL.

**Source:** [apps/processor/src/trend_processor/storage/processing.py](../apps/processor/src/trend_processor/storage/processing.py).

Nondefault composition recipes extend the embedding identity key; text changes invalidate document reuse.

| Field | BSON type / embedded shape | Presence / null | Default | Key | Constraints | Description |
| --- | --- | --- | --- | --- | --- | --- |
| `_id` | `string` | R | — | PK | DB: unique, immutable `_id`. | document_id:identity_key; the identity key can include a nondefault recipe suffix. |
| `document_id` | `string` | R | — | REF | Logical reference to `item_documents._id`; no DB FK. | Reference to item_documents._id for the selected preprocessing version. |
| `identity_key` | `string` | R | — | — | — | Stable fingerprint of the producer configuration; separates incompatible cached/vector spaces. |
| `identity` | [EmbedderIdentity](#embedderidentity) | R | — | — | — | Producer identity object for cached/OCR/vector results, or initial story snapshot on trends. |
| `text_sha256` | `string` | R | — | — | — | SHA-256 of the exact encoded text; must match before reuse. |
| `vector` | `binData (subtype 0)` | R | — | — | — | Contiguous float32 bytes; decode with recorded dimension and encoder identity. |
| `dimension` | `int32/int64` | R | — | — | — | Number of float32 elements, not byte length. |
| `run_id` | `string` | R | — | — | — | Owning or producing pipeline run; a logical reference, not a database-enforced foreign key. |
| `created_at` | `date` | R | — | — | — | Creation time of this record; analytical records use evaluation time where noted. |

<a id="query_embeddings"></a>
#### `query_embeddings`

Reusable embeddings for query relevance checks.

**Identity:** SHA-256(UTF-8 query):identity_key. **Writes/lifecycle:** Upsert by cache key; no TTL.

**Source:** [apps/processor/src/trend_processor/storage/processing.py](../apps/processor/src/trend_processor/storage/processing.py).

Nondefault composition recipes extend the embedding identity key; text changes invalidate document reuse.

| Field | BSON type / embedded shape | Presence / null | Default | Key | Constraints | Description |
| --- | --- | --- | --- | --- | --- | --- |
| `_id` | `string` | R | — | PK | DB: unique, immutable `_id`. | SHA-256(UTF-8 query):identity_key; query hash is not a hash of the combined fields. |
| `query` | `string` | R | — | — | — | Normalized search phrase used for discovery, matching, or keyword review. |
| `identity_key` | `string` | R | — | — | — | Stable fingerprint of the producer configuration; separates incompatible cached/vector spaces. |
| `identity` | [EmbedderIdentity](#embedderidentity) | R | — | — | — | Producer identity object for cached/OCR/vector results, or initial story snapshot on trends. |
| `vector` | `binData (subtype 0)` | R | — | — | — | Contiguous float32 bytes; decode with recorded dimension and encoder identity. |
| `dimension` | `int32/int64` | R | — | — | — | Number of float32 elements, not byte length. |
| `run_id` | `string` | R | — | — | — | Owning or producing pipeline run; a logical reference, not a database-enforced foreign key. |
| `created_at` | `date` | R | — | — | — | Creation time of this record; analytical records use evaluation time where noted. |

<a id="composed_texts"></a>
#### `composed_texts`

Content-addressed alternate composition texts.

**Identity:** SHA-256(text). **Writes/lifecycle:** Upsert when text/token version is not cached.

**Source:** [apps/processor/src/trend_processor/steps/select_documents.py](../apps/processor/src/trend_processor/steps/select_documents.py).

| Field | BSON type / embedded shape | Presence / null | Default | Key | Constraints | Description |
| --- | --- | --- | --- | --- | --- | --- |
| `_id` | `string` | R | — | PK | DB: unique, immutable `_id`. | SHA-256 of the exact composed text. |
| `text` | `string` | R | — | — | — | Full alternate-recipe composed text, reused by run_documents.text_sha256. |
| `keyword_tokens` | `string` | R | — | — | — | Encoded segmented keyword tokens. |
| `keyword_version` | `string` | R | — | — | — | Tokenizer identity for deciding whether tokens need rebuilding. |
| `created_at` | `date` | R | — | — | — | Time this text/token version was written; can advance on retokenization. |

<a id="llm_analysis_cache"></a>
#### `llm_analysis_cache`

Content-addressed cache of complete LLM results.

**Identity:** SHA-256(kind, analyzer identity, exact evidence). **Writes/lifecycle:** Only complete results are stored; explicit reanalysis bypasses lookup but can replace cache content; no TTL.

**Source:** [apps/processor/src/trend_processor/processing/llm_cache.py](../apps/processor/src/trend_processor/processing/llm_cache.py).

| Field | BSON type / embedded shape | Presence / null | Default | Key | Constraints | Description |
| --- | --- | --- | --- | --- | --- | --- |
| `_id` | `string` | R | — | PK | DB: unique, immutable `_id`. | SHA-256 of kind, identity_key and exact rendered evidence joined with U+001F; the attempt number is added to the evidence when a topic is written again. |
| `kind` | `string` | R | — | — | — | Per topic: `cluster`, `topic_writing`, `topic_review`, `topic_matter`, `topic_pair`, `topic_events`, `topic_posts`. Names and matters: `name_search`, `name_pair`, `matter_fit`, `matter_widen`. Facets: `facet_plan`, `facet_sorting`, `facet_summaries`. |
| `identity_key` | `string` | R | — | — | — | Stable fingerprint of the producer configuration; separates incompatible cached/vector spaces. |
| `result` | `document` | R | — | — | App: shape depends on `kind` | Encoded answer: the probabilities of a cluster verdict (`one_story`, `advertising`, `same`), the written identity and content of a topic, its sentiment, risk and keyword scores, the probabilities that each new development is a repeat or only opinion and that a major one is missing, groups of names that may be one story, a rewritten matter, or the names, posts and summaries of facets. |
| `usage` | [Usage](#usage) | R | — | — | — | Usage of the original model call; cache reads report zero new token usage. |
| `created_at` | `date` | R | — | — | — | Creation time of this record; analytical records use evaluation time where noted. |

### Per-run analytical artifacts

<a id="run_documents"></a>
#### `run_documents`

Every post a pipeline run considered, with why it was left out or which topic took it.

**Identity:** run_id:document_id. **Writes/lifecycle:** Replaced for the run by SELECT_DOCUMENTS; FILTER_OFF_QUERY, CLUSTER_DOCUMENTS and MATCH_TOPICS fill the later fields. Rows of live runs are deleted 7 days after the run finished unless the run is pinned; backtest rows stay until the series is deleted.

**Source:** [apps/processor/src/trend_processor/storage/processing.py](../apps/processor/src/trend_processor/storage/processing.py).

| Field | BSON type / embedded shape | Presence / null | Default | Key | Constraints | Description |
| --- | --- | --- | --- | --- | --- | --- |
| `_id` | `string` | R | — | PK | DB: unique, immutable `_id`. | run_id:document_id. |
| `run_id` | `string` | R | — | REF | Logical reference to `pipeline_runs._id`; no DB FK. | Owning run. |
| `document_id` | `string` | R | — | REF | Logical reference to `item_documents._id`; no DB FK. | Selected document. |
| `content_item_id` | `string` | R | — | REF | Logical reference to `content_items._id`; no DB FK. | Source post of the document. |
| `source` | `string` | R | — | — | — | Origin platform. |
| `channel` | `string` | R; null allowed | — | — | — | source:author key used to count channels. |
| `published_at` | `date` | R; null allowed | — | — | — | Publication time. |
| `namespace` | `string` | R; null allowed | — | — | — | Topic namespace of the run: null for live data, the series name for a backtest. |
| `evaluated_at` | `date` | R | — | — | — | Sealed evaluation time T of the run. |
| `excluded_reason` | `string` | R; null allowed | — | — | — | Why the post was left out before clustering (`off_query`); null when it took part. |
| `query_relevance` | `double` | R; null allowed | — | — | — | Centered cosine to the crawl query, for keyword-search posts only. |
| `cluster_label` | `int32/int64` | R; null allowed | — | — | — | Cluster of the run; -1 is an outlier. |
| `regroup_label` | `int32/int64` | O | — | — | — | Label of the cluster made from leftover posts; `cluster_label` keeps the first clustering. |
| `topic_id` | `string` | R; null allowed | — | REF | Logical reference to `topics._id`; no DB FK. | Topic the post belongs to in this run. |
| `assigned_by` | `string` | R; null allowed | — | — | App: CLUSTER, LOOSE | CLUSTER: the topic took the whole cluster. LOOSE: only in runs before v0.9.24, when posts outside every cluster were counted for a close topic. |
| `text_sha256` | `string` | O | — | — | — | Link to composed_texts._id when an alternate recipe is selected. |

<a id="run_clusters"></a>
#### `run_clusters`

Clusters of one run and what MATCH_TOPICS decided about each.

**Identity:** run_id:label; labels have no identity across runs. **Writes/lifecycle:** Replaced for the run on cluster retries. Rows of live runs are deleted after 7 days like `run_documents`.

**Source:** [apps/processor/src/trend_processor/storage/processing.py](../apps/processor/src/trend_processor/storage/processing.py).

The loader reconstructs members from run_documents.cluster_label; a members array is not persisted here.

| Field | BSON type / embedded shape | Presence / null | Default | Key | Constraints | Description |
| --- | --- | --- | --- | --- | --- | --- |
| `_id` | `string` | R | — | PK | DB: unique, immutable `_id`. | run_id:label. |
| `run_id` | `string` | R | — | REF | Logical reference to `pipeline_runs._id`; no DB FK. | Owning run. |
| `label` | `int32/int64` | R | — | — | — | Run-local cluster label. |
| `size` | `int32/int64` | R | — | — | — | Posts of the cluster. |
| `centroid` | `binData (subtype 0)` | R | — | — | — | L2-normalized float32 mean vector. |
| `representative_document_ids` | `array<string>` | R | — | — | — | Posts nearest the centre. |
| `sample_document_ids` | `array<string>` | R | — | — | — | Random member posts. |
| `sources` | `document<string, int32/int64>` | R | — | — | — | Posts per platform. |
| `identity_key` | `string` | R | — | — | — | Fingerprint of the encoder; vectors of different keys are never compared. |
| `embedding_model` | `string` | R | — | — | — | Readable model@revision label. |
| `regrouped` | `bool` | O | — | — | — | True for a cluster MATCH_TOPICS made from leftover posts; its members carry `regroup_label`. |
| `decision` | [ClusterDecision](#clusterdecision) | O | — | — | — | Set by MATCH_TOPICS; absent while the step has not run. |

<a id="run_cluster_maps"></a>
#### `run_cluster_maps`

Bounded display projections of the clusters of one run.

**Identity:** _id = run_id; unique run_id index. **Writes/lifecycle:** Replaced per run; sampling does not alter cluster membership.

**Source:** [apps/processor/src/trend_processor/processing/cluster_map.py](../apps/processor/src/trend_processor/processing/cluster_map.py).

MapPoint positions stores pca_2d/umap_2d layouts. MapTopic names and trend links are API enrichment, not persisted map fields.

| Field | BSON type / embedded shape | Presence / null | Default | Key | Constraints | Description |
| --- | --- | --- | --- | --- | --- | --- |
| `_id` | `string` | R | — | PK | DB: unique, immutable `_id`. | Same value as run_id. |
| `run_id` | `string` | R | — | — | — | Owning or producing pipeline run; a logical reference, not a database-enforced foreign key. |
| `projection` | `string` | R | — | — | — | Default map layout: pca_2d or umap_2d. |
| `projections` | `array<string>` | R | — | — | — | Available map layouts recorded in this artifact. |
| `total_documents` | `int32/int64` | R | — | — | — | Full document population represented by the cluster-map artifact. |
| `sampled_documents` | `int32/int64` | R | — | — | — | Number of actual sampled points stored in the artifact. |
| `max_points` | `int32/int64` | R | — | — | — | Hard cap applied to the sampled cluster-map artifact. |
| `created_at` | `date` | R | — | — | — | Creation time of this record; analytical records use evaluation time where noted. |
| `clusters` | `array<`[pipeline_model_MapCluster](#pipeline_model_mapcluster)`>` | R | — | — | — | Final cluster summaries; excludes binary centroids and API topic/trend enrichment. |
| `points` | `array<`[pipeline_model_MapPoint](#pipeline_model_mappoint)`>` | R | — | — | — | Bounded sample of document positions, previews and cluster labels. |

<a id="topic_assignments"></a>
#### `topic_assignments`

The current topic of every post: one row per post and namespace.

**Identity:** Deterministic from namespace and document. **Writes/lifecycle:** MATCH_TOPICS replaces the rows of the posts in its window. ANALYZE_TOPICS writes the facet fields and moves the rows of a topic merged because of its name, as REVIEW_TOPICS does for its merges. `before` keeps the row as it was before the last run that changed it, so running that run again starts from the same state.

**Source:** [apps/processor/src/trend_processor/storage/assignments.py](../apps/processor/src/trend_processor/storage/assignments.py).

| Field | BSON type / embedded shape | Presence / null | Default | Key | Constraints | Description |
| --- | --- | --- | --- | --- | --- | --- |
| `_id` | `string` | R | — | PK | DB: unique, immutable `_id`. | Namespace and document. |
| `namespace` | `string` | R; null allowed | — | — | — | Topic namespace of the run: null for live data, the series name for a backtest. |
| `document_id` | `string` | R | — | REF | Logical reference to `item_documents._id`; no DB FK. | Assigned document. |
| `content_item_id` | `string` | R | — | REF | Logical reference to `content_items._id`; no DB FK. | Its source post. |
| `source` | `string` | R | — | — | — | Origin platform. |
| `published_at` | `date` | R; null allowed | — | — | — | Publication time. |
| `topic_id` | `string` | R; null allowed | — | REF | Logical reference to `topics._id`; no DB FK. | Current topic. |
| `assigned_by` | `string` | R; null allowed | — | — | App: CLUSTER, LOOSE | As in `run_documents`. |
| `run_id` | `string` | R | — | REF | Logical reference to `pipeline_runs._id`; no DB FK. | Run that wrote the row last. |
| `evaluated_at` | `date` | R | — | — | — | Evaluation time of that run. |
| `cluster_topic_id` | `string` | R; null allowed | — | REF | Logical reference to `topics._id`; no DB FK. | Topic that last held the post through a whole cluster; shared posts are counted on it. |
| `cluster_run_id` | `string` | R; null allowed | — | REF | Logical reference to `pipeline_runs._id`; no DB FK. | Run of that cluster. |
| `before` | `document` | R; null allowed | — | — | — | The same fields before the last change. |
| `facet_id` | `string` | O | — | REF | Logical reference to `topics.facets.id`; no DB FK. | Facet of the post, `{topic_id}:OTHER` when it is about the topic but in no facet, or `{topic_id}:OFF_TOPIC`. An ID that belongs to another topic means the post was not sorted here yet. |
| `facet_run_id` | `string` | O | — | REF | Logical reference to `pipeline_runs._id`; no DB FK. | Run that sorted the post. |
| `facet_before` | `string` | O; null allowed | — | — | — | `facet_id` before that run, used when it is run again. |


### Topics and trends

<a id="topics"></a>
#### `topics`

One story: its permanent identity, its current posts and its current text.

**Identity:** UUID from the creating run and cluster. **Writes/lifecycle:** `subject`, `anchor_document_ids`, `name` and `domain` are written once and never replaced by a run. `matter` may only be widened to what the name covers ([ADR-0062](adr/0062-merge-same-names-and-widen-matter.md)). Everything else follows the current posts. Operator fields survive every run.

**Source:** [apps/processor/src/trend_processor/steps/match_topics.py](../apps/processor/src/trend_processor/steps/match_topics.py).

| Field | BSON type / embedded shape | Presence / null | Default | Key | Constraints | Description |
| --- | --- | --- | --- | --- | --- | --- |
| `_id` | `string` | R | — | PK | DB: unique, immutable `_id`. | Topic ID. |
| `namespace` | `string` | R; null allowed | — | — | — | Topic namespace of the run: null for live data, the series name for a backtest. |
| `subject` | `string` | R; null allowed | — | — | — | Permanent main subject; null until ANALYZE_TOPICS wrote it. |
| `matter` | `string` | R; null allowed | — | — | — | Main matter, written neutrally and as wide as the name. Matching and reviewing compare posts with it. Widened when it is narrower than the name: before it is first stored, or after other topics were merged in because of their names. |
| `anchor_document_ids` | `array<string>` | R | — | — | — | Up to 10 posts that defined the topic when it was created. |
| `name` | `string` | R | — | — | — | Locked display name; the text of a central post while the topic has no written name. |
| `domain` | `string` | R; null allowed | — | — | App: NEWS, DRAMA, ECONOMY, TECH, ENTERTAINMENT, SPORTS, LIFESTYLE, OTHER | Locked field of the topic. |
| `identity_run_id` | `string` | O | — | REF | Logical reference to `pipeline_runs._id`; no DB FK. | Run that wrote the identity. |
| `confirmed` | `bool` | R | — | — | — | The language model judged a cluster of the topic to be one story. Only confirmed topics get text and open a trend without growth. |
| `names_compared_run_id` | `string` | O | — | REF | Logical reference to `pipeline_runs._id`; no DB FK. | Run that compared the name of the topic with the other names. A topic without it counts as new in the next comparison. |
| `facets` | array<[TopicFacet](#topicfacet)> | O | — | — | — | Parts of a large event ([ADR-0061](adr/0061-facets-inside-topics.md)); absent while the topic was never large enough, empty when it has none. |
| `facets_other_size` | `int32/int64` | O | — | — | — | Posts about the topic but in none of its facets. |
| `facets_state` | [TopicFacetsState](#topicfacetsstate) | O | — | — | — | Bookkeeping of the division. |
| `analysis` | [TopicAnalysis](#topicanalysis) | R; null allowed | — | — | — | Current text and labels. |
| `events` | `array<document>` | R | — | — | — | Developments found so far: date, text, posts and run. A day takes at most 5, over all runs. |
| `size` | `int32/int64` | R | — | — | — | Posts held through clusters in the last run that had one. |
| `sources` | `document<string, int32/int64>` | R | — | — | — | Those posts per platform. |
| `clusters` | `int32/int64` | R | — | — | — | Clusters joined in that run. |
| `centroid` | `binData (subtype 0)` | R | — | — | — | Mean vector of those posts. |
| `identity_key` | `string` | R | — | — | — | Encoder fingerprint. |
| `embedding_model` | `string` | R | — | — | — | Readable model@revision label. |
| `representative_document_ids` | `array<string>` | R | — | — | — | Posts nearest the centre. |
| `sample_document_ids` | `array<string>` | R | — | — | — | Random posts. |
| `dropped_cluster` | `document` | R; null allowed | — | — | — | Last cluster that shared posts with the topic but was dropped or skipped, with the reason. |
| `dynamics` | [TrendDynamics](#trenddynamics) | O | — | — | — | Posts, channels and platforms per 6-hour window. |
| `engagement` | `document` | O | — | — | — | Views and interactions of the current posts, as read up to the evaluation time of the run. |
| `created_by_run_id` | `string` | R | — | REF | Logical reference to `pipeline_runs._id`; no DB FK. | Creating run. |
| `last_run_id` | `string` | R | — | REF | Logical reference to `pipeline_runs._id`; no DB FK. | Last run in which a cluster joined the topic. |
| `changed_by_run_id` | `string` | R | — | REF | Logical reference to `pipeline_runs._id`; no DB FK. | Last run that changed the member fields. |
| `before` | `document` | R; null allowed | — | — | — | Member fields before that run, used when it is run again. |
| `created_at` | `date` | R | — | — | — | Evaluation time of the creating run. |
| `last_seen_at` | `date` | R | — | — | — | Evaluation time of `last_run_id`. |
| `updated_at` | `date` | R | — | — | — | Last write. |
| `name_override` | `string` | O | — | — | — | Operator name; wins over `name`. |
| `event_edits` | array<[EventEdit](#eventedit)> | O | — | — | — | Developments an operator corrected or deleted; readers apply them on top of `events`. Only the server writes it; absent when nothing is edited ([ADR-0059](adr/0059-timeline-edits-apart-from-runs.md)). |
| `domain_override` | `string` | O | — | — | — | Operator domain. |
| `hidden` | [HiddenDecision](#hiddendecision) | O | — | — | — | Operator hid the topic; its open trend ends in the next run. |
| `removed` | `document` | O | — | — | App: reason OFF_MATTER or DUPLICATE | REVIEW_TOPICS, or ANALYZE_TOPICS for new topics and equal names, took the topic down or merged it: reason, `into` (the topic that stays), `check_id`, `run_id`, `at`. Unset by a restore. |
| `review_locked` | `bool` | O | — | — | — | An operator restored the topic; REVIEW_TOPICS leaves it alone. |
| `trend_blocked_until` | `date` | O | — | — | — | Set when an operator dismissed a trend of the topic: no new trend opens before that time. |
| `archived_model` | `bool` | O | — | — | — | Topic of the pipeline before the overhaul: shown, never matched. |
| `publication` | [internal_publication_Publication](#internal_publication_publication) | O | — | — | — | Public-site decision. |

<a id="topic_observations"></a>
#### `topic_observations`

The numbers of one topic in one run; also the history of its trends.

**Identity:** Deterministic from run and topic. **Writes/lifecycle:** Replaced for the run on retries. A topic with an open trend has a row in every run, also with zero posts.

**Source:** [apps/processor/src/trend_processor/steps/detect_trends.py](../apps/processor/src/trend_processor/steps/detect_trends.py).

| Field | BSON type / embedded shape | Presence / null | Default | Key | Constraints | Description |
| --- | --- | --- | --- | --- | --- | --- |
| `_id` | `string` | R | — | PK | DB: unique, immutable `_id`. | Run and topic. |
| `run_id` | `string` | R | — | REF | Logical reference to `pipeline_runs._id`; no DB FK. | Evaluating run. |
| `topic_id` | `string` | R | — | REF | Logical reference to `topics._id`; no DB FK. | Topic. |
| `namespace` | `string` | R; null allowed | — | — | — | Topic namespace of the run: null for live data, the series name for a backtest. |
| `observed_at` | `date` | R | — | — | — | Evaluation time T. |
| `posts_24h` | `int32/int64` | R | — | — | — | Posts published in the 24 hours before T. |
| `previous_posts_24h` | `int32/int64` | R | — | — | — | The 24 hours before that. |
| `channels_24h` | `int32/int64` | R | — | — | — | Different channels in the last 24 hours. |
| `sources_24h` | `document<string, int32/int64>` | R | — | — | — | Posts per platform in the last 24 hours. |
| `posts` | `int32/int64` | R | — | — | — | Posts of the 7-day window. |
| `interactions` | `int32/int64/double` | O; null allowed | — | — | — | Total interactions of the topic as known at T; null when no source reports any, missing in runs before v0.9.25. Used for the previous rank. |
| `loose_posts` | `int32/int64` | O | — | — | — | Posts attached one by one, without a cluster; only in runs before v0.9.24. |
| `sources` | `document<string, int32/int64>` | R | — | — | — | Posts of the window per platform. |
| `down_sources` | `document` | R | — | — | — | Platforms that collected far less than usual, with their share of the topic; they lower the opening threshold. |
| `trend_id` | `string` | R; null allowed | — | REF | Logical reference to `trends._id`; no DB FK. | Trend open in this run. |
| `trend_status` | `string` | R; null allowed | — | — | App: RISING, FALLING, ENDED | Its status after the run. |
| `low_streak` | `int32/int64` | R; null allowed | — | — | — | Consecutive runs under 20 posts. |
| `peak_posts` | `int32/int64` | R; null allowed | — | — | — | Highest `posts_24h` of the trend. |
| `peak_at` | `date` | R; null allowed | — | — | — | Run of the peak. |
| `end_reason` | `string` | R; null allowed | — | — | — | Set in the run that ended the trend. |
| `opening` | `document` | R; null allowed | — | — | — | Outcome of the opening rules for a topic without an open trend: opens, reason, threshold, growth. |

<a id="topic_analyses"></a>
#### `topic_analyses`

Append-only history of the text ANALYZE_TOPICS wrote.

**Identity:** Deterministic from run and topic. **Writes/lifecycle:** One row per run that wrote or updated the topic; not every run does.

**Source:** [apps/processor/src/trend_processor/steps/analyze_topics.py](../apps/processor/src/trend_processor/steps/analyze_topics.py).

| Field | BSON type / embedded shape | Presence / null | Default | Key | Constraints | Description |
| --- | --- | --- | --- | --- | --- | --- |
| `_id` | `string` | R | — | PK | DB: unique, immutable `_id`. | Run and topic. |
| `topic_id` | `string` | R | — | REF | Logical reference to `topics._id`; no DB FK. | Topic. |
| `run_id` | `string` | R | — | REF | Logical reference to `pipeline_runs._id`; no DB FK. | Run. |
| `evaluated_at` | `date` | R | — | — | — | Evaluation time. |
| `namespace` | `string` | R; null allowed | — | — | — | Topic namespace of the run: null for live data, the series name for a backtest. |
| `reason` | `string` | R | — | — | — | Why the text was written again. |
| `member_count` | `int32/int64` | R | — | — | — | Posts of the topic then. |
| `read_document_ids` | `array<string>` | O | — | — | — | Posts the writer read, at most 18. Later runs never read them again as new; missing before `topic-writer-v4`. |
| `name` | `string` | R | — | — | — | Name of the topic. |
| `domain` | `string` | R | — | — | — | Domain of the topic. |
| `new_events` | `array<document>` | R | — | — | — | Developments added by this analysis. |
| `dropped_events` | `array<document>` | O | — | — | — | Developments the writer gave that the event check called repeated or only opinion. |
| `rewrites` | `integer` | O | — | — | App: 0–2 | Times the topic was written again in this run because the answer had flaws. |
| `flaws` | `array<string>` | O | — | — | App: `WRONG_YEAR`, `MISSING_EVENT`, `FEW_ACTIONS` | What was still wrong with the kept answer; empty when nothing was. |
| `summary, development, entities, search_queries, selected_posts, marketing, social_management, risk_reason, sentiment, risk, review_status, review_identity_key, identity_key, model, reasoning_effort, prompt_version, analyzed_run_id, analyzed_at, usage` | see [TopicAnalysis](#topicanalysis) | R | — | — | — | Copy of the text and labels. |

<a id="topic_checks"></a>
#### `topic_checks`

One check of a topic or a pair of topics, with the answer and its effect.

**Identity:** Deterministic from the run and the topic or pair. **Writes/lifecycle:** Written by REVIEW_TOPICS, and by ANALYZE_TOPICS for new topics and names. The server sets `undone_at` when an operator restores the topic, and gives the topic that stayed its `matter_before` back unless the matter changed again since or another merge still rests on it.

**Source:** [apps/processor/src/trend_processor/storage/topic_checks.py](../apps/processor/src/trend_processor/storage/topic_checks.py).

| Field | BSON type / embedded shape | Presence / null | Default | Key | Constraints | Description |
| --- | --- | --- | --- | --- | --- | --- |
| `_id` | `string` | R | — | PK | DB: unique, immutable `_id`. | Check ID. |
| `kind` | `string` | R | — | — | App: MATTER, PAIR, NAME | One topic against its founding story, two topics against each other, or two topics whose names look alike. |
| `namespace` | `string` | R; null allowed | — | — | — | Topic namespace of the run: null for live data, the series name for a backtest. |
| `run_id` | `string` | R | — | REF | Logical reference to `pipeline_runs._id`; no DB FK. | Run that asked. |
| `topic_id` | `string` | R | — | REF | Logical reference to `topics._id`; no DB FK. | Topic checked; of a pair, the one that stays: the wider, otherwise the older. |
| `other_topic_id` | `string` | R; null allowed | — | REF | Logical reference to `topics._id`; no DB FK. | The other topic of a pair. |
| `evaluated_at` | `date` | R | — | — | — | Evaluation time. |
| `outcome` | `string` | R | — | — | App: KEPT, REMOVED, WATCH, FAILED, MERGED, DIFFERENT, UNSURE, HELD | What was done. HELD: one story, but an operator edited one of the topics, so nothing was merged. |
| `reason` | `string` | R; null allowed | — | — | App: OFF_MATTER, DUPLICATE | Reason copied to `topics.removed`; null when nothing was removed. |
| `order` | `int32/int64` | R | — | — | — | Position in the run; effects are undone in reverse. Rows of kind NAME start at 100000. |
| `signals` | `array<string>` | O | — | — | — | Why a topic was asked about: CLUSTER_DROPPED, SCHEDULED, PENDING, NEW_TOPIC, RETURNED. For NAME: IDENTICAL_NAME when the names are the same and nothing was asked. |
| `probabilities` | `document<string, double>` | R | — | — | — | Probability of every answer; empty when the call failed or nothing was asked. Of a pair: SAME, FIRST_IN_SECOND, SECOND_IN_FIRST, DIFFERENT. |
| `model` | `string` | O | — | — | — | Model that answered. |
| `prompt_version` | `string` | O | — | — | — | Version of the question, on PAIR and NAME. A pair found DIFFERENT is asked again only when it changes. |
| `matter_before, matter_after` | `string` | O | — | — | — | Matter of the topic that stays, before and after a merge widened it. |
| `sampled, posts` | `int32/int64` | O | — | — | — | Posts read, and posts held. |
| `similarity, shared` | `double` | O | — | — | — | Centred cosine of a pair, and the share of posts they had in common. |
| `before` | `document` | R; null allowed | — | — | — | State needed to undo the effect. |
| `undone_at` | `date` | O | — | — | — | An operator restored the topic. |

<a id="trends"></a>
#### `trends`

One hot period of a topic. It holds numbers and a status only; name and text come from the topic.

**Identity:** Deterministic from the opening run and topic. **Writes/lifecycle:** Opened by DETECT_TRENDS, moved by UPDATE_TRENDS. An ended trend never reopens: when the topic heats up again it gets a new trend.

**Source:** [apps/processor/src/trend_processor/steps/update_trends.py](../apps/processor/src/trend_processor/steps/update_trends.py).

| Field | BSON type / embedded shape | Presence / null | Default | Key | Constraints | Description |
| --- | --- | --- | --- | --- | --- | --- |
| `_id` | `string` | R | — | PK | DB: unique, immutable `_id`. | Trend ID. |
| `topic_id` | `string` | R | — | REF | Logical reference to `topics._id`; no DB FK. | Topic. |
| `namespace` | `string` | R; null allowed | — | — | — | Topic namespace of the run: null for live data, the series name for a backtest. |
| `status` | `string` | R | — | — | App: EMERGING, RISING, FALLING, ENDED, DISMISSED | EMERGING in its first 4 runs unless it loses posts, then the direction of the last run (never RISING under 20 posts), ended, or dismissed by an operator. |
| `open_reason` | `string` | R | — | — | — | Rule that opened it, for example `confirmed` or `growing`. |
| `open_threshold` | `int32/int64` | R | — | — | — | Post threshold that applied then. |
| `started_at` | `date` | R | — | — | — | Evaluation time of the opening run. |
| `created_by_run_id` | `string` | R | — | REF | Logical reference to `pipeline_runs._id`; no DB FK. | Opening run. |
| `observed_at` | `date` | R | — | — | — | Evaluation time of the last update. |
| `last_run_id` | `string` | R | — | REF | Logical reference to `pipeline_runs._id`; no DB FK. | Run of the last update. |
| `posts_24h` | `int32/int64` | R | — | — | — | As in `topic_observations`. |
| `previous_posts_24h` | `int32/int64` | R | — | — | — | As above. |
| `channels_24h` | `int32/int64` | R | — | — | — | As above. |
| `sources_24h` | `document<string, int32/int64>` | R | — | — | — | As above. |
| `peak_posts` | `int32/int64` | R | — | — | — | Highest `posts_24h`. |
| `peak_at` | `date` | R | — | — | — | Run of the peak. |
| `low_streak` | `int32/int64` | R | — | — | — | Consecutive runs under 20 posts; 8 end the trend. |
| `end_reason` | `string` | R; null allowed | — | — | — | COOLED_DOWN, TOPIC_HIDDEN, TOPIC_REMOVED, TOPIC_MERGED, or the reason stored by the migration. |
| `ended_at` | `date` | R; null allowed | — | — | — | Evaluation time of the ending run. |
| `ended_run_id` | `string` | R; null allowed | — | REF | Logical reference to `pipeline_runs._id`; no DB FK. | Ending run. |
| `dismissed_by` | `string` | O | — | — | — | USER when an operator dismissed the trend. |
| `dismissal` | `document` | O | — | — | — | Reason, note, time and the status to restore. |
| `label` | `document` | O | — | — | — | Operator review for evaluation: CONFIRMED or FALSE_ALARM, note and time. |
| `updated_at` | `date` | R | — | — | — | Last write. |


### Discovery policy

<a id="keyword_proposals"></a>
#### `keyword_proposals`

Search phrases derived from topic analysis.

**Identity:** Deterministic UUID from normalized query; query uniqueness is global, including namespaces. **Writes/lifecycle:** PENDING, APPROVED, REJECTED, EXPIRED; renewal can reopen an eligible APPROVED proposal.

**Source:** [apps/server/internal/proposal/model/proposal.go](../apps/server/internal/proposal/model/proposal.go).

| Field | BSON type / embedded shape | Presence / null | Default | Key | Constraints | Description |
| --- | --- | --- | --- | --- | --- | --- |
| `_id` | `string` | R | — | PK | DB: unique, immutable `_id`. | Primary document identity; its collection-specific construction is stated above the table. |
| `topic_id` | `string` | R | — | REF | Logical reference to `topics._id`; no DB FK. | Application reference to topics._id; MongoDB does not enforce a foreign key. |
| `query` | `string` | R | — | — | — | Normalized search phrase used for discovery, matching, or keyword review. |
| `status` | `string` | R | App insert: PENDING | — | App: PENDING, APPROVED, REJECTED, EXPIRED | Current state in the owning module; allowed states are listed in the lifecycle notes. |
| `topic_name` | `string` | R; null allowed | — | — | — | Topic name captured when creating the proposal or keyword; not automatically refreshed with every rename. |
| `created_by_run_id` | `string` | R | — | REF | Logical reference to `pipeline_runs._id`; no DB FK. | Pipeline run that originally created this proposal or analytical subject. |
| `namespace` | `string` | R; null allowed | — | — | — | Namespace is the topic namespace of the creating run: nil for live data, the series name for a backtest. |
| `created_at` | `date` | R | — | — | — | Creation time of this record; analytical records use evaluation time where noted. |
| `revision` | `int64` | R | App insert: 0 | — | — | Optimistic concurrency revision; updates compare the prior revision before advancing it. |
| `decided_at` | `date` | O | — | — | — | Time the proposal was approved, rejected, or expired. |
| `decided_by` | `string` | O | — | — | — | DecidedBy records ADMIN or LLM when decided; empty on legacy or expired proposals. |
| `keywords` | `array<`[proposal_model_LinkedKeyword](#proposal_model_linkedkeyword)`>` | O | — | — | — | Per-source scraper keywords created, found, or reactivated by approval. |
| `expired_reason` | `string` | O | — | — | — | ExpiredReason is set with StatusExpired. |
| `restored_at` | `date` | O | — | — | — | RestoredAt marks the last time an admin restored an expired proposal to PENDING; TTL restarts from here. |
| `is_renewal` | `bool` | O | — | — | — | IsRenewal marks a proposal re-opened to renew a previously expired keyword (plan v0.9 3.13). |
| `natural_items_count` | `int32/int64` | O | — | — | — | NaturalItemsCount counts seed/RSS items in the topic when proposed so reviewers see organic signal. |
| `review` | [KeywordReview](#keywordreview) | O | — | — | — | Review is the LLM score the Processor writes in LLM_ASSISTED mode (ADR-0034); nil when not reviewed. |

<a id="keyword_policy"></a>
#### `keyword_policy`

Proposal expiry, keyword expiry, renewal and approval policy.

**Identity:** Singleton _id = current. **Writes/lifecycle:** Seed defaults on first read; revision-guarded replacement.

**Source:** [apps/server/internal/proposal/model/policy.go](../apps/server/internal/proposal/model/policy.go).

| Field | BSON type / embedded shape | Presence / null | Default | Key | Constraints | Description |
| --- | --- | --- | --- | --- | --- | --- |
| `_id` | `string` | R | — | PK | DB: unique, immutable `_id`. | Primary document identity; its collection-specific construction is stated above the table. |
| `proposal_ttl_hours` | `int32/int64` | R | App seed/read fallback: 24 | — | — | ProposalTTLHours expires a PENDING proposal this long after it was proposed or restored. |
| `expire_proposals_when_topic_inactive` | `bool` | R | App seed/read fallback: true | — | — | ExpireProposalsWhenTopicInactive expires a PENDING proposal once its topic is no longer ACTIVE. |
| `keyword_ttl_hours` | `int32/int64` | R | App seed/read fallback: 24 | — | — | KeywordTTLHours stops a TOPIC keyword this long after it was turned on (plan v0.9 3.13). |
| `user_keyword_default_ttl_hours` | `int32/int64` | O | App seed/read fallback: null | — | — | UserKeywordDefaultTTLHours is the optional default TTL in hours pre-filled when creating or restoring a USER keyword; nil means no expiry. |
| `keyword_after_topic_inactive_hours` | `int32/int64` | R | App seed/read fallback: 24 | — | — | KeywordAfterTopicInactiveHours stops a TOPIC keyword this long after its topic left ACTIVE. |
| `keyword_max_empty_crawls` | `int32/int64` | R | App seed/read fallback: 4 | — | — | KeywordMaxEmptyCrawls stops a TOPIC keyword after this many consecutive crawls pulled nothing into its topic. |
| `action` | `string` | R | App seed/read fallback: "ARCHIVE" | — | — | Action applies to every keyword expiry rule: NOTIFY flags without stopping; ARCHIVE stops and moves to Archive. |
| `keyword_archive_retention_days` | `int32/int64` | R | App seed/read fallback: 7 | — | — | KeywordArchiveRetentionDays deletes archived keywords after this many days; 0 keeps them indefinitely. |
| `proposal_archive_retention_days` | `int32/int64` | R | App seed/read fallback: 7 | — | — | ProposalArchiveRetentionDays deletes expired (archived) live proposals after this many days; 0 keeps them indefinitely. |
| `renewal_min_natural_items` | `int32/int64` | R | App seed/read fallback: 3 | — | — | RenewalMinNaturalItems is the minimum seed/RSS items a topic needs for the Processor to propose renewing an expired keyword. |
| `max_keywords_per_topic` | `int32/int64` | R | App seed/read fallback: 3 | — | — | MaxKeywordsPerTopic caps active TOPIC keywords of one topic; approving one more replaces the oldest. |
| `max_topic_keywords` | `int32/int64` | R | App seed/read fallback: 30 | — | — | MaxTopicKeywords caps active TOPIC keywords system-wide; approvals beyond it are refused. |
| `sweep_enabled` | `bool` | R | App seed/read fallback: true | — | — | SweepEnabled turns the periodic sweep on or off. |
| `auto_approve` | `bool` | R | App seed/read fallback: false | — | — | AutoApprove lets the server automatically approve high-scoring live proposals after a completed run (plan v0.9 3.14, ADR-0041). |
| `auto_approve_min_score` | `int32/int64` | R | App seed/read fallback: 80 | — | — | AutoApproveMinScore is the minimum LLM review score (0-100) required for automatic approval. |
| `auto_approve_sources` | `array<string>` | R; null allowed | App seed/read fallback: ["threads", "tiktok", "youtube", "facebook"] | — | — | AutoApproveSources lists the scraper sources enabled whenever a proposal is auto-approved. |
| `revision` | `int64` | R | — | — | — | Optimistic concurrency revision; updates compare the prior revision before advancing it. |
| `updated_at` | `date` | R | — | — | — | Latest application update time; analytical records may use evaluation time rather than wall time. |

### Scraper control

<a id="scraper_configs"></a>
#### `scraper_configs`

Per-source scraper configuration.

**Identity:** _id is the source name. **Writes/lifecycle:** Revision-guarded replacement; defaults are seeded by the server.

**Source:** [apps/server/internal/scraper/model/config.go](../apps/server/internal/scraper/model/config.go).

| Field | BSON type / embedded shape | Presence / null | Default | Key | Constraints | Description |
| --- | --- | --- | --- | --- | --- | --- |
| `_id` | `string` | R | — | PK | DB: unique, immutable `_id`. | Primary document identity; its collection-specific construction is stated above the table. |
| `is_enabled` | `bool` | R | — | — | — | Whether the scraper or schedule is enabled. |
| `schedule` | [scraper_model_Schedule](#scraper_model_schedule) | R | — | — | — | Validated local-time schedule in the named IANA timezone. |
| `runtime_overrides` | [scraper_model_RuntimeOverrides](#scraper_model_runtimeoverrides) | R; null allowed | — | — | — | Optional source-specific runtime overrides; omitted values inherit worker configuration. |
| `revision` | `int64` | R | — | — | — | Optimistic concurrency revision; updates compare the prior revision before advancing it. |
| `created_at` | `date` | R | — | — | — | Creation time of this record; analytical records use evaluation time where noted. |
| `updated_at` | `date` | R | — | — | — | Latest application update time; analytical records may use evaluation time rather than wall time. |

<a id="scraper_seed_channels"></a>
#### `scraper_seed_channels`

Curated source collection targets.

**Identity:** UUID; unique (source, target_key). **Writes/lifecycle:** Editable active/inactive targets.

**Source:** [apps/server/internal/scraper/model/seed_channel.go](../apps/server/internal/scraper/model/seed_channel.go).

| Field | BSON type / embedded shape | Presence / null | Default | Key | Constraints | Description |
| --- | --- | --- | --- | --- | --- | --- |
| `_id` | `string` | R | — | PK | DB: unique, immutable `_id`. | Primary document identity; its collection-specific construction is stated above the table. |
| `source` | `string` | R | — | — | — | Origin platform: threads, tiktok, youtube, news, or facebook. |
| `target_key` | `string` | R | — | — | — | Canonical source-specific seed identity; stable within its source. |
| `display_name` | `string` | R | — | — | — | Seed/channel label for operators; it is not a topic analysis name. |
| `url` | `string` | O | — | — | — | Source URL or canonical seed URL, according to the containing record. |
| `is_active` | `bool` | R | — | — | — | Whether this seed or keyword is eligible for future collection. |
| `channel_config` | [scraper_model_SeedChannelConfig](#scraper_model_seedchannelconfig) | R; null allowed | — | — | — | Source-specific seed options captured for reproducible collection. |
| `created_at` | `date` | R | — | — | — | Creation time of this record; analytical records use evaluation time where noted. |
| `updated_at` | `date` | R | — | — | — | Latest application update time; analytical records may use evaluation time rather than wall time. |

<a id="scraper_keywords"></a>
#### `scraper_keywords`

User-created and topic-approved discovery queries.

**Identity:** UUID; unique (source, query). **Writes/lifecycle:** Expiry/archive sweep follows keyword_policy; origin separates USER and TOPIC.

**Source:** [apps/server/internal/scraper/model/keyword.go](../apps/server/internal/scraper/model/keyword.go).

| Field | BSON type / embedded shape | Presence / null | Default | Key | Constraints | Description |
| --- | --- | --- | --- | --- | --- | --- |
| `_id` | `string` | R | — | PK | DB: unique, immutable `_id`. | Primary document identity; its collection-specific construction is stated above the table. |
| `source` | `string` | R | — | — | — | Origin platform: threads, tiktok, youtube, news, or facebook. |
| `query` | `string` | R | — | — | — | Normalized search phrase used for discovery, matching, or keyword review. |
| `origin` | [scraper_model_KeywordOrigin](#scraper_model_keywordorigin) | R | — | — | — | USER or TOPIC provenance, with originating topic reference when applicable. |
| `is_active` | `bool` | R | — | — | — | Whether this seed or keyword is eligible for future collection. |
| `created_at` | `date` | R | — | — | — | Creation time of this record; analytical records use evaluation time where noted. |
| `updated_at` | `date` | R | — | — | — | Latest application update time; analytical records may use evaluation time rather than wall time. |
| `activated_at` | `date` | O | — | — | — | ActivatedAt is the last time the keyword was turned on; nil means CreatedAt. |
| `expires_at` | `date` | O | — | — | — | ExpiresAt is an explicit end of life; for USER keywords it is the only expiry rule. |
| `archived_at` | `date` | O | — | — | — | ArchivedAt marks when the keyword moved to the archive (plan v0.9 3.13); nil means active or manually disabled in the main list. |
| `disabled_at` | `date` | O | — | — | — | DisabledAt and DisabledReason record the sweep (or admin) turning the keyword off. |
| `disabled_reason` | `string` | O | — | — | — | Reason this crawler keyword was stopped. |
| `flagged_reason` | `string` | O | — | — | — | FlaggedReason is set instead of disabling when the expiry action is NOTIFY. |
| `last_hit_at` | `date` | O | — | — | — | LastHitAt is the end of the last evaluated crawl that pulled an item into the keyword's topic. |
| `empty_crawls` | `int32/int64` | O | — | — | — | EmptyCrawls counts consecutive evaluated crawls that pulled nothing into the topic. |
| `items_into_topic` | `int64` | O | — | — | — | ItemsIntoTopic totals items the keyword's crawls pulled into its topic. |
| `evaluated_until` | `date` | O | — | — | — | EvaluatedUntil is the finish time of the last crawl the sweep evaluated. |

<a id="scraper_runs"></a>
#### `scraper_runs`

Durable scraper command, input snapshot, controls and outcomes.

**Identity:** UUID; unique command_id. **Writes/lifecycle:** QUEUED, RUNNING, PAUSE_REQUESTED, PAUSED, RESUME_REQUESTED, CANCEL_REQUESTED; terminal CANCELLED, COMPLETED, FAILED, UNKNOWN.

**Source:** [apps/server/internal/scraper/model/run.go](../apps/server/internal/scraper/model/run.go).

| Field | BSON type / embedded shape | Presence / null | Default | Key | Constraints | Description |
| --- | --- | --- | --- | --- | --- | --- |
| `control_revision` | `int64` | R | — | — | — | Monotonically increasing pause/resume/cancel command revision. |
| `control_action` | `string` | R | — | — | — | Most recently requested control action. |
| `control_requested_at` | `date` | R; null allowed | — | — | — | Wall-clock time the current control action was requested. |
| `acknowledged_control_revision` | `int64` | R | — | — | — | Latest control revision acknowledged by the scraper. |
| `snapshot_revision` | `int64` | R | — | — | — | Highest accepted worker snapshot revision; older snapshots cannot overwrite newer state. |
| `_id` | `string` | R | — | PK | DB: unique, immutable `_id`. | Primary document identity; its collection-specific construction is stated above the table. |
| `command_id` | `string` | R | — | — | — | Idempotent command identity used for dispatch/reconciliation. |
| `scraper_poll_id` | `string` | R; null allowed | — | — | — | Worker poll ID once accepted; absent/null before acknowledgement. |
| `source` | `string` | R | — | — | — | Origin platform: threads, tiktok, youtube, news, or facebook. |
| `trigger` | `string` | R | — | — | — | Origin of the command: manual or scheduled; backup also supports restore. |
| `scheduled_for` | `date` | O | — | — | — | ScheduledFor is the schedule slot a SCHEDULED run serves; nil for manual runs. |
| `target_scope` | `string` | R | — | — | — | ALL, SEEDS, or KEYWORDS collection targets. |
| `status` | `string` | R | — | — | — | Current state in the owning module; allowed states are listed in the lifecycle notes. |
| `health_status` | `string` | R; null allowed | — | — | — | Latest scraper source-health outcome associated with the run. |
| `config_revision` | `int64` | R | — | — | — | Revision of the source configuration snapshotted for this run. |
| `requested_at` | `date` | R | — | — | — | Wall-clock time this durable command or offset reset was created. |
| `started_at` | `date` | R; null allowed | — | — | — | Time execution of this run, attempt or step actually began. |
| `finished_at` | `date` | R; null allowed | — | — | — | Terminal execution time; null while unfinished. |
| `paused_at` | `date` | O | — | — | — | Start of the current/last pause, when recorded. |
| `paused_duration_ms` | `int64` | O | — | — | — | Accumulated paused execution time in milliseconds. |
| `counts` | [scraper_model_RunCounts](#scraper_model_runcounts) | R | — | — | — | Final named counters reported by the worker; keys depend on the executed step. |
| `error` | [scraper_model_RunError](#scraper_model_runerror) | R; null allowed | — | — | — | Structured execution failure or null when no failure was recorded. |
| `input` | [scraper_model_PollInput](#scraper_model_pollinput) | R | — | — | — | Immutable dispatched job/poll input; pipeline attempts serialize JSON bytes as BSON binary. |
| `revision` | `int64` | R | — | — | — | Optimistic concurrency revision; updates compare the prior revision before advancing it. |
| `updated_at` | `date` | R | — | — | — | Latest application update time; analytical records may use evaluation time rather than wall time. |

### Pipeline control

<a id="pipeline_runs"></a>
#### `pipeline_runs`

Durable INGEST, REPROCESS or EVALUATE execution.

**Identity:** UUID; unique command_id; lock is pipeline. **Writes/lifecycle:** Revision-guarded snapshots; active statuses as scraper runs; terminal CANCELLED, COMPLETED, FAILED, UNKNOWN.

**Source:** [apps/server/internal/pipeline/model/run.go](../apps/server/internal/pipeline/model/run.go).

| Field | BSON type / embedded shape | Presence / null | Default | Key | Constraints | Description |
| --- | --- | --- | --- | --- | --- | --- |
| `_id` | `string` | R | — | PK | DB: unique, immutable `_id`. | Primary document identity; its collection-specific construction is stated above the table. |
| `command_id` | `string` | R | — | — | — | Idempotent command identity used for dispatch/reconciliation. |
| `lock` | `string` | R | — | — | App: literal pipeline; DB partial unique active-run index | Partial-unique-index lock token; pipeline uses pipeline and backups omit it when terminal. |
| `kind` | `string` | R | — | — | App: INGEST, REPROCESS, EVALUATE | Run/cache/log discriminant defined by the containing collection. |
| `trigger` | `string` | R | — | — | — | Origin of the command: manual or scheduled; backup also supports restore. |
| `scheduled_for` | `date` | O | — | — | — | ScheduledFor is the schedule slot a SCHEDULED run serves; nil for manual runs. |
| `status` | `string` | R | — | — | — | Current state in the owning module; allowed states are listed in the lifecycle notes. |
| `criteria` | [pipeline_model_Criteria](#pipeline_model_criteria) | R; null allowed | — | — | — | Source/last-seen boundaries used for database selection. |
| `evaluated_at` | `date` | R; null allowed | — | — | — | EvaluatedAt is the requested evaluation time of an EVALUATE run. |
| `parameters` | [pipeline_model_ProcessingParameters](#pipeline_model_processingparameters) | R; null allowed | — | — | — | Parameters is the Processing snapshot taken at creation; retries reuse it unchanged. |
| `config_revision` | `int64` | O | — | — | — | ConfigRevision is the stored processing configuration the snapshot came from (0: environment values, or a run before v0.6). |
| `overrides` | `array<`[pipeline_model_ConfigChange](#pipeline_model_configchange)`>` | O | — | — | — | Overrides are the parameters this run replaced on top of that configuration, with both values. |
| `sealed` | [pipeline_model_Sealed](#pipeline_model_sealed) | R; null allowed | — | — | — | Immutable half-open Kafka ranges or database criteria sealed for this run. |
| `preprocessing_version` | `string` | R | — | — | — | Selected preprocessing identity; reused by retries. |
| `steps` | `array<`[pipeline_model_Step](#pipeline_model_step)`>` | R; null allowed | — | — | — | Ordered processing stages or backup step names, according to the containing collection. |
| `control_revision` | `int64` | R | — | — | — | Monotonically increasing pause/resume/cancel command revision. |
| `control_action` | `string` | R | — | — | — | Most recently requested control action. |
| `control_requested_at` | `date` | R; null allowed | — | — | — | Wall-clock time the current control action was requested. |
| `error` | [pipeline_model_RunError](#pipeline_model_runerror) | R; null allowed | — | — | — | Structured execution failure or null when no failure was recorded. |
| `requested_at` | `date` | R | — | — | — | Wall-clock time this durable command or offset reset was created. |
| `started_at` | `date` | R; null allowed | — | — | — | Time execution of this run, attempt or step actually began. |
| `finished_at` | `date` | R; null allowed | — | — | — | Terminal execution time; null while unfinished. |
| `updated_at` | `date` | R | — | — | — | Latest application update time; analytical records may use evaluation time rather than wall time. |
| `revision` | `int64` | R | — | — | — | Optimistic concurrency revision; updates compare the prior revision before advancing it. |

<a id="processing_config"></a>
#### `processing_config`

Current effective processing configuration.

**Identity:** Singleton _id = current. **Writes/lifecycle:** Seed defaults once; update using revision comparison.

**Source:** [apps/server/internal/pipeline/mongo/config.go](../apps/server/internal/pipeline/mongo/config.go).

| Field | BSON type / embedded shape | Presence / null | Default | Key | Constraints | Description |
| --- | --- | --- | --- | --- | --- | --- |
| `_id` | `string` | R | — | PK | DB: unique, immutable `_id`. | Primary document identity; its collection-specific construction is stated above the table. |
| `revision` | `int64` | R | — | — | — | Optimistic concurrency revision; updates compare the prior revision before advancing it. |
| `parameters` | [pipeline_model_ProcessingParameters](#pipeline_model_processingparameters) | R | — | — | — | Effective immutable ProcessingParameters snapshot for this run/configuration. |
| `updated_at` | `date` | R | — | — | — | Latest application update time; analytical records may use evaluation time rather than wall time. |
| `note` | `string` | R | — | — | — | Note is the reason given with the last change; empty for the version seeded from the environment. |

<a id="processing_config_history"></a>
#### `processing_config_history`

Audit trail of configuration differences.

**Identity:** UUID plus unique revision. **Writes/lifecycle:** Append-only changes, not a full parameters snapshot.

**Source:** [apps/server/internal/pipeline/model/config.go](../apps/server/internal/pipeline/model/config.go).

| Field | BSON type / embedded shape | Presence / null | Default | Key | Constraints | Description |
| --- | --- | --- | --- | --- | --- | --- |
| `_id` | `string` | R | — | PK | DB: unique, immutable `_id`. | Primary document identity; its collection-specific construction is stated above the table. |
| `revision` | `int64` | R | — | — | — | Optimistic concurrency revision; updates compare the prior revision before advancing it. |
| `changes` | `array<`[pipeline_model_ConfigChange](#pipeline_model_configchange)`>` | R; null allowed | — | — | — | Field-level key/before/after configuration differences for this revision. |
| `note` | `string` | R | — | — | — | Optional operator annotation recorded with the change. |
| `at` | `date` | R | — | — | — | UTC time of this recorded action or measurement. |

<a id="pipeline_schedule"></a>
#### `pipeline_schedule`

Automatic INGEST schedule.

**Identity:** Singleton _id = ingest. **Writes/lifecycle:** Seed revision 1; compare revision on edits.

**Source:** [apps/server/internal/pipeline/mongo/schedule.go](../apps/server/internal/pipeline/mongo/schedule.go).

| Field | BSON type / embedded shape | Presence / null | Default | Key | Constraints | Description |
| --- | --- | --- | --- | --- | --- | --- |
| `_id` | `string` | R | — | PK | DB: unique, immutable `_id`. | Primary document identity; its collection-specific construction is stated above the table. |
| `revision` | `int64` | R | — | — | — | Optimistic concurrency revision; updates compare the prior revision before advancing it. |
| `enabled` | `bool` | R | — | — | — | Whether this schedule is permitted to dispatch future work. |
| `anchor_time` | `string` | R | — | — | — | Local HH:MM anchor for a repeating daily schedule. |
| `interval_minutes` | `int32/int64` | R | — | — | — | Minutes between anchored schedule slots; validated by the owning schedule API. |
| `timezone` | `string` | R | — | — | — | IANA timezone used for local scheduling or retention boundaries. |
| `updated_at` | `date` | R | — | — | — | Latest application update time; analytical records may use evaluation time rather than wall time. |

<a id="backtest_series"></a>
#### `backtest_series`

Repeated isolated evaluations across a historical interval.

**Identity:** UUID; globally unique name. **Writes/lifecycle:** RUNNING, PAUSED, COMPLETED, FAILED, CANCELLED; parameters snapshotted on creation.

**Source:** [apps/server/internal/pipeline/model/backtest.go](../apps/server/internal/pipeline/model/backtest.go).

| Field | BSON type / embedded shape | Presence / null | Default | Key | Constraints | Description |
| --- | --- | --- | --- | --- | --- | --- |
| `_id` | `string` | R | — | PK | DB: unique, immutable `_id`. | Primary document identity; its collection-specific construction is stated above the table. |
| `name` | `string` | R | — | — | — | Human-readable name of the subject at this write; see collection-specific identity rules. |
| `from` | `date` | R | — | — | — | Inclusive start of the historical interval or restore object-time interval. |
| `to` | `date` | R | — | — | — | End boundary of the historical interval or restore object-time interval. |
| `step_hours` | `int64` | R | — | — | — | Interval between consecutive backtest evaluations, in hours. |
| `status` | `string` | R | — | — | — | Current state in the owning module; allowed states are listed in the lifecycle notes. |
| `next_at` | `date` | R; null allowed | — | — | — | Next evaluation time to dispatch; absent/null when finished. |
| `run_ids` | `array<string>` | R; null allowed | — | — | — | Pipeline run IDs already created by this backtest series. |
| `active_run_id` | `string` | R | — | REF | Logical reference to `pipeline_runs._id`; no DB FK. | Currently dispatched child pipeline run, if any. |
| `error` | `string` | R | — | — | — | Structured execution failure or null when no failure was recorded. |
| `parameter_overrides` | `document<string, BSON value>` | O | — | — | — | ParameterOverrides are the requested flat config overrides, retained for compatibility and inspection. |
| `parameters` | [pipeline_model_ProcessingParameters](#pipeline_model_processingparameters) | O | — | — | — | Parameters is the full effective snapshot pinned at creation; nil identifies a legacy series to pin before its next run. |
| `config_revision` | `int64` | O | — | — | — | ConfigRevision and Overrides record the live configuration revision and the differences applied once to it. |
| `overrides` | `array<`[pipeline_model_ConfigChange](#pipeline_model_configchange)`>` | O | — | — | — | Requested field differences applied to the snapshotted base processing configuration. |
| `created_at` | `date` | R | — | — | — | Creation time of this record; analytical records use evaluation time where noted. |
| `updated_at` | `date` | R | — | — | — | Latest application update time; analytical records may use evaluation time rather than wall time. |
| `finished_at` | `date` | R; null allowed | — | — | — | Terminal execution time; null while unfinished. |
| `revision` | `int64` | R | — | — | — | Optimistic concurrency revision; updates compare the prior revision before advancing it. |

<a id="analytics_resets"></a>
#### `analytics_resets`

Development/admin analytical-reset receipts.

**Identity:** UUID. **Writes/lifecycle:** Append-only deletion counts; include_backtests controls reset scope.

**Source:** [apps/server/internal/pipeline/model/devtools.go](../apps/server/internal/pipeline/model/devtools.go).

| Field | BSON type / embedded shape | Presence / null | Default | Key | Constraints | Description |
| --- | --- | --- | --- | --- | --- | --- |
| `_id` | `string` | R | — | PK | DB: unique, immutable `_id`. | Primary document identity; its collection-specific construction is stated above the table. |
| `at` | `date` | R | — | — | — | UTC time of this recorded action or measurement. |
| `include_backtests` | `bool` | R | — | — | — | Whether the reset included namespaced backtest analytical records. |
| `deleted` | `document<string, int64>` | R; null allowed | — | — | — | Deleted-document count per affected collection. |

<a id="kafka_offset_resets"></a>
#### `kafka_offset_resets`

Explicit ingestion offset reset audit.

**Identity:** UUID. **Writes/lifecycle:** Append-only before/after offsets per partition.

**Source:** [apps/server/internal/pipeline/model/offset_reset.go](../apps/server/internal/pipeline/model/offset_reset.go).

| Field | BSON type / embedded shape | Presence / null | Default | Key | Constraints | Description |
| --- | --- | --- | --- | --- | --- | --- |
| `_id` | `string` | R | — | PK | DB: unique, immutable `_id`. | Primary document identity; its collection-specific construction is stated above the table. |
| `requested_at` | `date` | R | — | — | — | Wall-clock time this durable command or offset reset was created. |
| `target` | `string` | R | — | — | — | Offset reset destination mode, or target context on a run log entry. |
| `at` | `date` | R; null allowed | — | — | — | UTC time of this recorded action or measurement. |
| `reason` | `string` | R | — | — | — | Why an action, analysis, or state transition was performed. |
| `partitions` | `array<`[pipeline_model_ResetPartition](#pipeline_model_resetpartition)`>` | R; null allowed | — | — | — | Per-partition low/high watermarks and cursor positions before and after reset. |

### Authentication

<a id="auth_users"></a>
#### `auth_users`

Authorized login identities and roles.

**Identity:** _id is normalized email. **Writes/lifecycle:** ADMIN or VIEWER; bootstrap flag is computed and not stored.

**Source:** [apps/server/internal/auth/model.go](../apps/server/internal/auth/model.go).

| Field | BSON type / embedded shape | Presence / null | Default | Key | Constraints | Description |
| --- | --- | --- | --- | --- | --- | --- |
| `_id` | `string` | R | — | PK | DB: unique, immutable `_id`. | Primary document identity; its collection-specific construction is stated above the table. |
| `role` | `string` | R | — | — | App: ADMIN or VIEWER | ADMIN/VIEWER on auth users; media role is typed separately. |
| `added_by` | `string` | R | — | — | — | Actor that added this user to the access list. |
| `created_at` | `date` | R | — | — | — | Creation time of this record; analytical records use evaluation time where noted. |
| `updated_at` | `date` | R | — | — | — | Latest application update time; analytical records may use evaluation time rather than wall time. |

<a id="auth_sessions"></a>
#### `auth_sessions`

Authenticated browser sessions.

**Identity:** _id is SHA-256 of the opaque session cookie, never its plaintext. **Writes/lifecycle:** Expires via absolute TTL plus application expiry checking.

**Source:** [apps/server/internal/auth/model.go](../apps/server/internal/auth/model.go).

| Field | BSON type / embedded shape | Presence / null | Default | Key | Constraints | Description |
| --- | --- | --- | --- | --- | --- | --- |
| `_id` | `string` | R | — | PK | DB: unique, immutable `_id`. | Primary document identity; its collection-specific construction is stated above the table. |
| `email` | `string` | R | — | — | — | Application reference to auth_users._id, normalized to lowercase. |
| `picture` | `string` | O | — | — | — | Validated HTTPS avatar URL; not an authentication token. |
| `created_at` | `date` | R | — | — | — | Creation time of this record; analytical records use evaluation time where noted. |
| `expires_at` | `date` | R | — | — | — | Expiry deadline; only auth expiry fields have a MongoDB TTL index. |

<a id="auth_login_states"></a>
#### `auth_login_states`

Short-lived OIDC state, nonce and PKCE verifier.

**Identity:** Opaque login state key. **Writes/lifecycle:** Consumed during callback; TTL cleans expired abandoned flows.

**Source:** [apps/server/internal/auth/model.go](../apps/server/internal/auth/model.go).

| Field | BSON type / embedded shape | Presence / null | Default | Key | Constraints | Description |
| --- | --- | --- | --- | --- | --- | --- |
| `_id` | `string` | R | — | PK | DB: unique, immutable `_id`. | Primary document identity; its collection-specific construction is stated above the table. |
| `nonce` | `string` | R | — | — | — | Single-use OIDC nonce stored only for the pending sign-in flow. |
| `verifier` | `string` | R | — | — | — | PKCE verifier for the pending sign-in attempt; sensitive, never public API data. |
| `return_to` | `string` | R | — | — | — | Validated local return path after authentication; defaults to /admin if unsafe. |
| `expires_at` | `date` | R | — | — | — | Expiry deadline; only auth expiry fields have a MongoDB TTL index. |

### Operations and public site

<a id="backup_settings"></a>
#### `backup_settings`

Backup scheduling, retention and media cleanup settings.

**Identity:** Singleton _id = backup. **Writes/lifecycle:** Revision-guarded settings; runs keep their own snapshots.

**Source:** [apps/server/internal/backup/store.go](../apps/server/internal/backup/store.go).

| Field | BSON type / embedded shape | Presence / null | Default | Key | Constraints | Description |
| --- | --- | --- | --- | --- | --- | --- |
| `_id` | `string` | R | — | PK | DB: unique, immutable `_id`. | Primary document identity; its collection-specific construction is stated above the table. |
| `daily_time` | `string` | R | App seed/read fallback: "02:30" | — | — | DailyTime is the local "HH:MM" of the scheduled run, in Timezone. |
| `timezone` | `string` | R | App seed/read fallback: "Asia/Ho_Chi_Minh" | — | — | IANA timezone used for local scheduling or retention boundaries. |
| `paused` | `bool` | R | App seed/read fallback: true | — | — | Paused stops scheduled runs; manual runs and restores still work. |
| `retention_daily` | `int32/int64` | R | App seed/read fallback: 7 | — | App: 1–60 | Number of recent days retaining their newest database backup. |
| `retention_weekly` | `int32/int64` | R | App seed/read fallback: 4 | — | App: 0–52 | Number of recent ISO weeks retaining their newest database backup. |
| `media_hot_days` | `int32/int64` | R | App seed/read fallback: 30 | — | App: 7–3650 | Age threshold in days before backed-up local media may be eligible for cleanup. |
| `cleanup_enabled` | `bool` | R | App seed/read fallback: false | — | — | Explicit switch required before local media cleanup is permitted. |
| `revision` | `int64` | R | App seed/read fallback: 1 | — | — | Optimistic concurrency revision; updates compare the prior revision before advancing it. |
| `updated_at` | `date` | R | — | — | — | Latest application update time; analytical records may use evaluation time rather than wall time. |

<a id="backup_runs"></a>
#### `backup_runs`

Ordered backup/restore/measurement command and step state.

**Identity:** UUID. **Writes/lifecycle:** QUEUED, RUNNING, SUCCEEDED, FAILED, CANCELLED; lock is present only while active.

**Source:** [apps/server/internal/backup/model.go](../apps/server/internal/backup/model.go).

| Field | BSON type / embedded shape | Presence / null | Default | Key | Constraints | Description |
| --- | --- | --- | --- | --- | --- | --- |
| `_id` | `string` | R | — | PK | DB: unique, immutable `_id`. | Primary document identity; its collection-specific construction is stated above the table. |
| `trigger` | `string` | R | — | — | — | Origin of the command: manual or scheduled; backup also supports restore. |
| `scheduled_for` | `date` | O | — | — | — | ScheduledFor is the slot a scheduled run belongs to; unique, so one slot never runs twice. |
| `steps` | `array<string>` | R; null allowed | — | — | — | Ordered processing stages or backup step names, according to the containing collection. |
| `settings` | [internal_backupwire_Settings](#internal_backupwire_settings) | R | — | — | — | Backup execution settings snapshotted when the run was created. |
| `restore` | [internal_backupwire_RestoreParams](#internal_backupwire_restoreparams) | O | — | — | — | Optional selected backup filename and media time boundaries for restore jobs. |
| `status` | `string` | R | — | — | — | Current state in the owning module; allowed states are listed in the lifecycle notes. |
| `step_states` | `array<`[internal_backupwire_StepState](#internal_backupwire_stepstate)`>` | R; null allowed | — | — | — | Ordered step progress, timing, failure and step-specific result. |
| `lock` | `string` | O | — | — | — | Lock is "backup" while the run is active; a unique partial index allows one active run. |
| `cancel_requested` | `bool` | R | — | — | — | Whether the operator requested this backup job to cancel. |
| `cancel_delivered` | `bool` | R | — | — | — | Whether cancellation was delivered to the worker. |
| `error` | [internal_backup_RunError](#internal_backup_runerror) | R; null allowed | — | — | — | Structured execution failure or null when no failure was recorded. |
| `created_at` | `date` | R | — | — | — | Creation time of this record; analytical records use evaluation time where noted. |
| `started_at` | `date` | R; null allowed | — | — | — | Time execution of this run, attempt or step actually began. |
| `finished_at` | `date` | R; null allowed | — | — | — | Terminal execution time; null while unfinished. |
| `last_contact_at` | `date` | R; null allowed | — | — | — | LastContactAt is the last time the backup worker answered about this run. |
| `updated_at` | `date` | R | — | — | — | Latest application update time; analytical records may use evaluation time rather than wall time. |

<a id="storage_stats"></a>
#### `storage_stats`

Storage usage measurement history.

**Identity:** _id is the backup/measurement run ID. **Writes/lifecycle:** MEASURE retries replace their own measurement.

**Source:** [apps/server/internal/backupwire/wire.go](../apps/server/internal/backupwire/wire.go).

| Field | BSON type / embedded shape | Presence / null | Default | Key | Constraints | Description |
| --- | --- | --- | --- | --- | --- | --- |
| `_id` | `string` | R | — | PK | DB: unique, immutable `_id`. | Primary document identity; its collection-specific construction is stated above the table. |
| `at` | `date` | R | — | — | — | UTC time of this recorded action or measurement. |
| `mongo` | [internal_backupwire_MongoSize](#internal_backupwire_mongosize) | R | — | — | — | MongoDB data/storage/index size totals and per-collection measurements. |
| `media` | [internal_backupwire_ObjectsSize](#internal_backupwire_objectssize) | R | — | — | — | Local media object count and bytes. |
| `remote` | [internal_backupwire_ObjectsSize](#internal_backupwire_objectssize) | R | — | — | — | Remote backup object count and bytes. |

<a id="notification_settings"></a>
#### `notification_settings`

Notification channels, digest timing and delivery cursors.

**Identity:** Singleton _id = current. **Writes/lifecycle:** Revision-guarded preferences plus delivery outcome updates.

**Source:** [apps/server/internal/notify/repository.go](../apps/server/internal/notify/repository.go).

| Field | BSON type / embedded shape | Presence / null | Default | Key | Constraints | Description |
| --- | --- | --- | --- | --- | --- | --- |
| `_id` | `string` | R | — | PK | DB: unique, immutable `_id`. | Primary document identity; its collection-specific construction is stated above the table. |
| `email_enabled` | `bool` | R | App seed/read fallback: false | — | — | Whether email notifications are enabled. |
| `email_recipients` | `array<string>` | R; null allowed | App seed/read fallback: [] | — | App: at most 20; valid email destinations | Configured email recipients; SMTP credentials are not persisted here. |
| `telegram_enabled` | `bool` | R | App seed/read fallback: false | — | — | Whether Telegram notifications are enabled. |
| `telegram_chat_ids` | `array<string>` | R; null allowed | App seed/read fallback: [] | — | App: at most 20; numeric chat IDs or accepted @channel names | Configured destination chat IDs; bot token is not persisted here. |
| `on_auto_approve` | `bool` | R | App seed/read fallback: true | — | — | Whether automatic keyword approval generates a notification. |
| `on_alerts` | `bool` | R | App seed/read fallback: true | — | — | Whether operational alerts generate notifications. |
| `on_new_trend` | `bool` | R | App seed/read fallback: false | — | — | Whether newly opened trends generate notifications. |
| `digest` | [internal_notify_DigestSchedule](#internal_notify_digestschedule) | R | — | — | — | Digest schedule in the selected timezone. |
| `last_digest_slot` | `date` | O | — | — | — | UTC BSON date of the most recently processed digest slot. |
| `last_notified_trends` | `document<string, string>` | O | App seed/read fallback: {} | — | — | Delivery cursor mapping trend IDs to last-notified state strings. |
| `last_sent_at` | `date` | O | — | — | — | Time of the latest successful notification delivery. |
| `last_error` | `string` | O | — | — | — | Most recent delivery error text. |
| `last_error_at` | `date` | O | — | — | — | Time of the most recent delivery error. |
| `revision` | `int64` | R | — | — | — | Optimistic concurrency revision; updates compare the prior revision before advancing it. |
| `updated_at` | `date` | R | — | — | — | Latest application update time; analytical records may use evaluation time rather than wall time. |

<a id="manual_actions"></a>
#### `manual_actions`

Audit of operator topic/trend/publication actions.

**Identity:** UUID. **Writes/lifecycle:** Append-only before/after snapshots; no MongoDB FK enforcement.

**Source:** [apps/server/internal/analytics/repository.go](../apps/server/internal/analytics/repository.go).

| Field | BSON type / embedded shape | Presence / null | Default | Key | Constraints | Description |
| --- | --- | --- | --- | --- | --- | --- |
| `_id` | `string` | R | — | PK | DB: unique, immutable `_id`. | Primary document identity; its collection-specific construction is stated above the table. |
| `subject` | `string` | R | — | — | — | Audit subject kind, topic or trend. |
| `subject_id` | `string` | R | — | — | — | Referenced topic/trend ID for this manual action. |
| `action` | `string` | R | — | — | — | Operation name for this audit record; policy.action separately means NOTIFY or ARCHIVE. |
| `reason` | `string` | R; null allowed | — | — | — | Why an action, analysis, or state transition was performed. |
| `note` | `string` | R | — | — | — | Optional operator annotation recorded with the change. |
| `before` | `document<string, BSON value>` | R; null allowed | — | — | — | Prior values changed by this action; an audit snapshot, not a full subject copy. |
| `after` | `document<string, BSON value>` | R; null allowed | — | — | — | Values written by this action; an audit snapshot, not a full subject copy. |
| `at` | `date` | R | — | — | — | UTC time of this recorded action or measurement. |

<a id="public_site_config"></a>
#### `public_site_config`

Global public-site publication rules.

**Identity:** Singleton _id = rules. **Writes/lifecycle:** Defaults are returned when missing; explicit admin save upserts the rules.

**Source:** [apps/server/internal/publication/model.go](../apps/server/internal/publication/model.go).

| Field | BSON type / embedded shape | Presence / null | Default | Key | Constraints | Description |
| --- | --- | --- | --- | --- | --- | --- |
| `_id` | `string` | R | — | PK | DB: unique, immutable `_id`. | Singleton rules key. |
| `high_risk` | `string` | R | App seed/read fallback: "PUBLISH" | — | — | HighRisk decides AUTO topics whose open trend is HIGH risk. |
| `archive_enabled` | `bool` | R | App seed/read fallback: true | — | — | ArchiveEnabled keeps topics whose trend ended on the archive pages. |
| `channel_name_min_followers` | `int64` | R | App seed/read fallback: 0 | — | — | ChannelNameMinFollowers is the follower count from which a social channel's name is shown; 0 shows every name. |
| `updated_at` | `date` | R | — | — | — | UpdatedAt is when an admin last saved the rules; zero for defaults. |

<a id="public_feedback"></a>
#### `public_feedback`

Public feedback inbox.

**Identity:** UUID. **Writes/lifecycle:** NEW, RESOLVED, ARCHIVED; server validates message and category.

**Source:** [apps/server/internal/publication/community.go](../apps/server/internal/publication/community.go).

| Field | BSON type / embedded shape | Presence / null | Default | Key | Constraints | Description |
| --- | --- | --- | --- | --- | --- | --- |
| `_id` | `string` | R | — | PK | DB: unique, immutable `_id`. | Primary document identity; its collection-specific construction is stated above the table. |
| `category` | `string` | R | — | — | App: SUGGESTION, BUG, CONTENT, OTHER | Public feedback category: SUGGESTION, BUG, CONTENT, or OTHER. |
| `message` | `string` | R | — | — | App: 10–1000 Unicode code points | Diagnostic or user-submitted text, according to the containing document. |
| `page_path` | `string` | R | — | — | — | Page path from which public feedback was submitted. |
| `status` | `string` | R | App: NEW | — | App: NEW, RESOLVED, ARCHIVED | Current state in the owning module; allowed states are listed in the lifecycle notes. |
| `ip_hash` | `string` | R | — | — | — | Hashed visitor IP used for abuse control; raw IP is not stored in this document. |
| `created_at` | `date` | R | — | — | — | Creation time of this record; analytical records use evaluation time where noted. |
| `resolved_at` | `date` | O | — | — | — | Time feedback was resolved; absent while unresolved. |
| `resolved_by` | `string` | O | — | — | — | Operator identity that resolved the feedback. |

<a id="public_traffic"></a>
#### `public_traffic`

Daily public page-view aggregate.

**Identity:** _id = YYYY-MM-DD in Asia/Ho_Chi_Minh; month = YYYY-MM. **Writes/lifecycle:** Atomic view increments; live-presence/deduplication memory is not persisted.

**Source:** [apps/server/internal/publication/community.go](../apps/server/internal/publication/community.go).

| Field | BSON type / embedded shape | Presence / null | Default | Key | Constraints | Description |
| --- | --- | --- | --- | --- | --- | --- |
| `_id` | `string` | R | — | PK | DB: unique, immutable `_id`. | Primary document identity; its collection-specific construction is stated above the table. |
| `month` | `string` | R | — | — | — | Vietnam-local YYYY-MM reporting month containing this day. |
| `views` | `int64` | R | — | — | — | Observed view count, or daily public page views in public_traffic. |
| `updated_at` | `date` | R | — | — | — | Latest counted page view time. |

<a id="run_logs"></a>
#### `run_logs`

Structured worker/server run log entries.

**Identity:** MongoDB-generated ObjectId. **Writes/lifecycle:** Append-only; at-based TTL is 14 days.

**Source:** [apps/server/internal/runlogs/runlogs.go](../apps/server/internal/runlogs/runlogs.go).

| Field | BSON type / embedded shape | Presence / null | Default | Key | Constraints | Description |
| --- | --- | --- | --- | --- | --- | --- |
| `_id` | `objectId` | O | — | PK | DB: unique, immutable `_id`. | Primary document identity; its collection-specific construction is stated above the table. |
| `run_id` | `string` | R | — | — | — | Owning or producing pipeline run; a logical reference, not a database-enforced foreign key. |
| `kind` | `string` | R | — | — | — | Run/cache/log discriminant defined by the containing collection. |
| `step` | `string` | O | — | — | — | Pipeline step name associated with this log/end action. |
| `attempt` | `int64` | O | — | — | — | Pipeline attempt number associated with this log entry. |
| `target` | `string` | O | — | — | — | Offset reset destination mode, or target context on a run log entry. |
| `seq` | `int64` | O | — | — | — | Worker-provided sequence number when available. |
| `at` | `date` | R | — | — | — | UTC time of this recorded action or measurement. |
| `level` | `string` | R | — | — | — | Structured log severity. |
| `logger` | `string` | O | — | — | — | Logger/module name emitted by the producer. |
| `message` | `string` | R | — | — | — | Diagnostic or user-submitted text, according to the containing document. |
| `fields` | `document<string, BSON value>` | O | — | — | — | Open structured diagnostic attributes supplied by the logging producer. |
| `exception` | `string` | R; null allowed | — | — | — | Exception traceback/text when provided, otherwise null. |

## 5. Embedded document schema

These are embedded objects, not additional collections. Types shared by several collections are defined once here. The package prefix distinguishes similarly named Go structs; the BSON field names remain exactly as shown.

<a id="author"></a>
### `Author`

**Source:** [packages/contracts/src/trend_contracts/contracts.py](../packages/contracts/src/trend_contracts/contracts.py).

| Field | BSON type / embedded shape | Presence / null | Default | Key | Constraints | Description |
| --- | --- | --- | --- | --- | --- | --- |
| `external_id` | `string` | R; null allowed | — | — | — | Source-specific author ID; Facebook personal authors may be pseudonymized. |
| `username` | `string` | R; null allowed | — | — | — | Observed account handle when the platform exposes one. |
| `display_name` | `string` | R; null allowed | — | — | — | Observed public author/channel name. |
| `followers` | `int32/int64` | R; null allowed | — | — | — | Observed follower count, never synthesized from engagement. |
| `verified` | `bool` | R; null allowed | — | — | — | Observed verification flag; null means not reported. |

<a id="backupstepresult"></a>
### `BackupStepResult`

**Source:** [apps/server/internal/backupworker/steps.go](../apps/server/internal/backupworker/steps.go).

Optional keys depend on the step type. Result values pass through map[string]any JSON decoding, so numeric values in stored server snapshots can be BSON double rather than integer; no fixed numeric subtype is enforced for this open result map.

| Field | BSON type / embedded shape | Presence / null | Default | Key | Constraints | Description |
| --- | --- | --- | --- | --- | --- | --- |
| `mongo_storage_bytes` | `double` | O | — | — | — | MEASURE: allocated MongoDB storage bytes. |
| `mongo_data_bytes` | `double` | O | — | — | — | MEASURE: logical MongoDB data bytes. |
| `mongo_index_bytes` | `double` | O | — | — | — | MEASURE: allocated MongoDB index bytes. |
| `media_objects` | `double` | O | — | — | — | MEASURE: local media object count. |
| `media_bytes` | `double` | O | — | — | — | MEASURE: local media bytes. |
| `remote_objects` | `double` | O | — | — | — | MEASURE: remote object count. |
| `remote_bytes` | `double` | O | — | — | — | MEASURE: remote bytes. |
| `backup` | `string` | O | — | — | — | BACKUP_MONGO/RESTORE_MONGO: archive filename. |
| `size_bytes` | `double` | O | — | — | — | BACKUP_MONGO: compressed archive length. |
| `sha256` | `string` | O | — | — | — | BACKUP_MONGO/RESTORE_MONGO: archive checksum. |
| `pruned` | `double` | O | — | — | — | BACKUP_MONGO: old archives removed under retention policy. |
| `kept` | `double` | O | — | — | — | BACKUP_MONGO: number of retained archive timestamps. |
| `copied` | `double` | O | — | — | — | BACKUP_MEDIA/RESTORE_MEDIA: copied object count reported by rclone. |
| `checked` | `bool` | O | — | — | — | BACKUP_MEDIA: true after copy verification. |
| `deleted` | `double` | O | — | — | — | CLEANUP_MEDIA: count of eligible local objects deleted. |
| `deleted_bytes` | `double` | O | — | — | — | CLEANUP_MEDIA: planned deleted object bytes. |
| `protected` | `double` | O | — | — | — | CLEANUP_MEDIA: objects protected by active analytical references. |
| `not_on_remote` | `double` | O | — | — | — | CLEANUP_MEDIA: objects retained because no verified remote copy exists. |
| `cutoff` | `string (RFC3339)` | O | — | — | — | CLEANUP_MEDIA: UTC cutoff, serialized through the worker JSON snapshot. |
| `restored` | `double` | O | — | — | — | RESTORE_MONGO: reported successfully restored document count. |
| `already_present` | `double` | O | — | — | — | RESTORE_MONGO: mongorestore reported failure count, interpreted by the current writer as existing documents. |
| `from` | `string (RFC3339)` | O | — | — | — | RESTORE_MEDIA: optional lower modification-time filter serialized through JSON. |
| `to` | `string (RFC3339)` | O | — | — | — | RESTORE_MEDIA: optional upper modification-time filter serialized through JSON. |
| `collections` | `double` | O | — | — | — | MEASURE: number of measured MongoDB collections. |

<a id="clusterdecision"></a>
### `ClusterDecision`

What MATCH_TOPICS decided about a cluster.

| Field | BSON type / embedded shape | Presence / null | Default | Key | Constraints | Description |
| --- | --- | --- | --- | --- | --- | --- |
| `action` | `string` | R | — | — | App: CREATED, JOINED, DROPPED, SKIPPED | Outcome. |
| `topic_id` | `string` | R; null allowed | — | REF | Logical reference to `topics._id`; no DB FK. | Topic created or joined. |
| `reason` | `string` | R; null allowed | — | — | — | Why it was dropped or skipped: NOT_ONE_STORY, ADVERTISING, NOT_VIETNAMESE, LLM_FAILED. STICKY on a joined cluster: most of its posts were already in the topic ([ADR-0060](adr/0060-one-event-one-topic.md)). |
| `one_story` | `double` | R; null allowed | — | — | — | Probability that the cluster is one story; null without the model. |
| `advertising` | `double` | R; null allowed | — | — | — | Probability that most posts sell something. |
| `compared` | `array<document>` | R | — | — | — | Up to 3 existing topics: shared posts, share of the cluster, share of the topic, similarity and the probability `same`. |

<a id="commentitem"></a>
### `CommentItem`

**Source:** [packages/contracts/src/trend_contracts/contracts.py](../packages/contracts/src/trend_contracts/contracts.py).

| Field | BSON type / embedded shape | Presence / null | Default | Key | Constraints | Description |
| --- | --- | --- | --- | --- | --- | --- |
| `external_id` | `string` | R | — | — | — | Source comment identifier. |
| `text` | `string` | R | — | — | — | Public sampled comment text. |
| `likes` | `int32/int64` | R; null allowed | — | — | — | Observed comment like count. |
| `published_at` | `string (ISO-8601 UTC)` | R; null allowed | — | — | — | Observed source publication time; null means the source did not establish it. |
| `author_hash` | `string` | R; null allowed | — | — | — | Anonymized comment-author fingerprint; not a stored author profile. |
| `is_reply` | `bool` | R | — | — | — | Whether this sampled comment is a reply. |

<a id="commentsample"></a>
### `CommentSample`

**Source:** [packages/contracts/src/trend_contracts/contracts.py](../packages/contracts/src/trend_contracts/contracts.py).

| Field | BSON type / embedded shape | Presence / null | Default | Key | Constraints | Description |
| --- | --- | --- | --- | --- | --- | --- |
| `status` | `string` | R | — | — | App: SUCCESS, UNAVAILABLE, FAILED, SKIPPED | SUCCESS, UNAVAILABLE, FAILED, or SKIPPED. |
| `observed_at` | `string (ISO-8601 UTC)` | R | — | — | — | Time the measurement or observation represents. |
| `order` | `string` | R; null allowed | — | — | App: relevance, top, or null | Source sampling order, such as top or relevance. |
| `items` | `array<`[CommentItem](#commentitem)`>` | R | — | — | App: at most 200; unique external_id; empty unless SUCCESS | Bounded public comment sample; empty when none retained. |
| `error_code` | `string` | R; null allowed | — | — | — | Collection failure/skip reason. |

<a id="discovery"></a>
### `Discovery`

**Source:** [packages/contracts/src/trend_contracts/contracts.py](../packages/contracts/src/trend_contracts/contracts.py).

| Field | BSON type / embedded shape | Presence / null | Default | Key | Constraints | Description |
| --- | --- | --- | --- | --- | --- | --- |
| `method` | `string` | R | — | — | — | target_account, keyword_search, hashtag_search, rss, public_profile_web, or authenticated_profile_web. |
| `scope` | `string` | R | — | — | — | seed or expanded provenance, not analytical EVENT/GENERAL scope. |
| `target` | `string` | R; null allowed | — | — | — | Account/profile/feed used for discovery. |
| `query` | `string` | R; null allowed | — | — | — | Normalized search phrase used for discovery, matching, or keyword review. |

<a id="documentflags"></a>
### `DocumentFlags`

**Source:** [apps/processor/src/trend_processor/preprocessing/selection.py](../apps/processor/src/trend_processor/preprocessing/selection.py).

| Field | BSON type / embedded shape | Presence / null | Default | Key | Constraints | Description |
| --- | --- | --- | --- | --- | --- | --- |
| `empty_text` | `bool` | R | — | — | — | True when the composed analysis text is empty. |
| `short_text` | `bool` | R | — | — | — | Nonempty text below the configured short-text boundary. |
| `bot_author` | `bool` | R | — | — | — | Known low-value/bot-author exclusion rule matched. |
| `reply` | `bool` | R | — | — | — | Source text was classified as a reply rather than a standalone analyzable post. |
| `low_content` | `bool` | R | — | — | — | Low-content exclusion rules matched. |

<a id="documentparts"></a>
### `DocumentParts`

**Source:** [apps/processor/src/trend_processor/preprocessing/compose.py](../apps/processor/src/trend_processor/preprocessing/compose.py).

| Field | BSON type / embedded shape | Presence / null | Default | Key | Constraints | Description |
| --- | --- | --- | --- | --- | --- | --- |
| `title` | `string` | R; null allowed | — | — | — | Cleaned title kept separately from default composition. |
| `text` | `string` | R; null allowed | — | — | — | Cleaned source body. |
| `transcript` | `string` | R; null allowed | — | — | — | Cleaned existing subtitles, possibly borrowed from an older successful observation. |
| `ocr` | `string` | R; null allowed | — | — | — | Cleaned OCR text from archived images. |
| `hashtags` | `array<string>` | R | — | — | — | Cleaned usable hashtags. |
| `sources` | `document<string, string>` | R | — | — | — | Observation IDs by component name, including any borrowed component source. |

<a id="dynamicswindow"></a>
### `DynamicsWindow`

**Source:** [apps/processor/src/trend_processor/processing/dynamics.py](../apps/processor/src/trend_processor/processing/dynamics.py).

| Field | BSON type / embedded shape | Presence / null | Default | Key | Constraints | Description |
| --- | --- | --- | --- | --- | --- | --- |
| `start` | `date` | R | — | — | — | Start of one dynamics time bucket. |
| `posts` | `int32/int64` | R | — | — | — | Posts in this bucket. |
| `channels` | `int32/int64` | R | — | — | — | Distinct known channels in this bucket. |
| `new_channels` | `int32/int64` | R | — | — | — | Channels first seen in this dynamics interval. |

<a id="embedderidentity"></a>
### `EmbedderIdentity`

**Source:** [apps/processor/src/trend_processor/processing/embedding.py](../apps/processor/src/trend_processor/processing/embedding.py).

| Field | BSON type / embedded shape | Presence / null | Default | Key | Constraints | Description |
| --- | --- | --- | --- | --- | --- | --- |
| `model` | `string` | R | — | — | — | Model identifier used to produce this result, not an API credential. |
| `revision` | `string` | R | — | — | — | Exact encoder revision. |
| `prompt` | `string` | R | — | — | — | Encoder prompt or empty string. |
| `max_seq_length` | `int32/int64` | R | — | — | — | Token truncation limit for this encoder. |
| `normalize` | `bool` | R | — | — | — | Whether output vectors are normalized; current default true. |
| `dtype` | `string` | R | — | — | — | Serialized numeric dtype; current encoder uses float32. |

<a id="facebookgroup"></a>
### `FacebookGroup`

**Source:** [apps/scraper/facebook/src/facebook_scraper/parser.py](../apps/scraper/facebook/src/facebook_scraper/parser.py).

| Field | BSON type / embedded shape | Presence / null | Default | Key | Constraints | Description |
| --- | --- | --- | --- | --- | --- | --- |
| `id` | `string` | R | — | — | — | Public group external ID. |
| `name` | `string` | R; null allowed | — | — | — | Observed public group label. |

<a id="facebookmetadata"></a>
### `FacebookMetadata`

**Source:** [apps/scraper/facebook/src/facebook_scraper/parser.py](../apps/scraper/facebook/src/facebook_scraper/parser.py).

| Field | BSON type / embedded shape | Presence / null | Default | Key | Constraints | Description |
| --- | --- | --- | --- | --- | --- | --- |
| `surface` | `string` | R | — | — | — | page_timeline, permalink, or observed search surface. |
| `result_rank` | `int32/int64` | R; null allowed | — | — | — | Rank in page/search discovery. |
| `discovered_via` | `string` | O | — | — | — | facebook_search or duckduckgo when expanded search discovered the post. |
| `group` | [FacebookGroup](#facebookgroup) | O | — | — | — | Public group attached to the story. |

<a id="eventedit"></a>
### `EventEdit`

One element of `topics.event_edits`.

| Field | BSON type / embedded shape | Presence / null | Default | Key | Constraints | Description |
| --- | --- | --- | --- | --- | --- | --- |
| `first_seen_run_id` | `string` | R | — | — | With `original_text`: names the event. | Run that recorded the event. |
| `original_text` | `string` | R | — | — | — | Recorded text. |
| `original_date` | `string` | R; null allowed | — | — | `YYYY-MM-DD` | Recorded day. |
| `original_major` | `bool` | R | — | — | — | Recorded weight. |
| `date` | `string` | R; null allowed | — | — | App: `YYYY-MM-DD` | Day readers see. |
| `text` | `string` | R | — | — | App: 1 to 300 characters. | Text readers see. |
| `major` | `bool` | R | — | — | — | Whether readers see a turning point. |
| `deleted` | `bool` | R | — | — | — | No reader sees the event. |
| `at` | `date` | R | — | — | — | Time of the last change. |

<a id="hiddendecision"></a>
### `HiddenDecision`

**Source:** [apps/server/internal/analytics/repository.go](../apps/server/internal/analytics/repository.go).

| Field | BSON type / embedded shape | Presence / null | Default | Key | Constraints | Description |
| --- | --- | --- | --- | --- | --- | --- |
| `reason` | `string` | R | — | — | — | Hidden-topic reason code. |
| `note` | `string` | R | — | — | — | Optional operator annotation recorded with the change. |
| `at` | `date` | R | — | — | — | UTC time of this recorded action or measurement. |

<a id="internal_backup_runerror"></a>
### `internal_backup_RunError`

**Source:** [apps/server/internal/backup/model.go](../apps/server/internal/backup/model.go).

RunError explains why a run failed outside a step.

| Field | BSON type / embedded shape | Presence / null | Default | Key | Constraints | Description |
| --- | --- | --- | --- | --- | --- | --- |
| `code` | `string` | R | — | — | — | Stable application error code; consumers must not parse free-form messages. |
| `message` | `string` | R | — | — | — | Diagnostic or user-submitted text, according to the containing document. |

<a id="internal_backupwire_collectionsize"></a>
### `internal_backupwire_CollectionSize`

**Source:** [apps/server/internal/backupwire/wire.go](../apps/server/internal/backupwire/wire.go).

CollectionSize is the size of one MongoDB collection.

| Field | BSON type / embedded shape | Presence / null | Default | Key | Constraints | Description |
| --- | --- | --- | --- | --- | --- | --- |
| `name` | `string` | R | — | — | — | Human-readable name of the subject at this write; see collection-specific identity rules. |
| `documents` | `int64` | R | — | — | — | Number of MongoDB documents measured in this collection. |
| `data_bytes` | `int64` | R | — | — | — | Logical uncompressed MongoDB document data size in bytes. |
| `storage_bytes` | `int64` | R | — | — | — | Allocated collection storage size in bytes. |
| `index_bytes` | `int64` | R | — | — | — | Allocated index size in bytes. |

<a id="internal_backupwire_mongosize"></a>
### `internal_backupwire_MongoSize`

**Source:** [apps/server/internal/backupwire/wire.go](../apps/server/internal/backupwire/wire.go).

MongoSize totals the collections of the measured database.

| Field | BSON type / embedded shape | Presence / null | Default | Key | Constraints | Description |
| --- | --- | --- | --- | --- | --- | --- |
| `data_bytes` | `int64` | R | — | — | — | Logical uncompressed MongoDB document data size in bytes. |
| `storage_bytes` | `int64` | R | — | — | — | Allocated collection storage size in bytes. |
| `index_bytes` | `int64` | R | — | — | — | Allocated index size in bytes. |
| `collections` | `array<`[internal_backupwire_CollectionSize](#internal_backupwire_collectionsize)`>` | R; null allowed | — | — | — | Individual collection size/count measurements. |

<a id="internal_backupwire_objectssize"></a>
### `internal_backupwire_ObjectsSize`

**Source:** [apps/server/internal/backupwire/wire.go](../apps/server/internal/backupwire/wire.go).

ObjectsSize is an object count and byte total of a bucket or remote folder.

| Field | BSON type / embedded shape | Presence / null | Default | Key | Constraints | Description |
| --- | --- | --- | --- | --- | --- | --- |
| `objects` | `int64` | R | — | — | — | Number of objects measured in this object-storage location. |
| `bytes` | `int64` | R | — | — | — | Total measured object bytes. |

<a id="internal_backupwire_restoreparams"></a>
### `internal_backupwire_RestoreParams`

**Source:** [apps/server/internal/backupwire/wire.go](../apps/server/internal/backupwire/wire.go).

RestoreParams selects what a restore job brings back.

| Field | BSON type / embedded shape | Presence / null | Default | Key | Constraints | Description |
| --- | --- | --- | --- | --- | --- | --- |
| `backup` | `string` | O | — | — | — | Backup is the Mongo backup file name for RESTORE_MONGO. |
| `from` | `date` | O | — | — | — | From and To bound the modification time of media objects for RESTORE_MEDIA; nil means unbounded. |
| `to` | `date` | O | — | — | — | End boundary of the historical interval or restore object-time interval. |

<a id="internal_backupwire_settings"></a>
### `internal_backupwire_Settings`

**Source:** [apps/server/internal/backupwire/wire.go](../apps/server/internal/backupwire/wire.go).

Settings are the backup parameters the server snapshots into every job.

| Field | BSON type / embedded shape | Presence / null | Default | Key | Constraints | Description |
| --- | --- | --- | --- | --- | --- | --- |
| `retention_daily` | `int32/int64` | R | — | — | App: 1–60 | RetentionDaily is how many most recent days keep their newest Mongo backup. |
| `retention_weekly` | `int32/int64` | R | — | — | App: 0–52 | RetentionWeekly is how many most recent ISO weeks keep their newest Mongo backup. |
| `media_hot_days` | `int32/int64` | R | — | — | App: 7–3650 | MediaHotDays is the age after which a media object may leave local storage. |
| `cleanup_enabled` | `bool` | R | — | — | — | CleanupEnabled must be true for CLEANUP_MEDIA to delete anything (default false, plan Q8). |
| `timezone` | `string` | R | — | — | — | Timezone is the IANA zone that defines "day" and "week" for retention. |

<a id="internal_backupwire_stepstate"></a>
### `internal_backupwire_StepState`

**Source:** [apps/server/internal/backupwire/wire.go](../apps/server/internal/backupwire/wire.go).

StepState is the progress of one step of a job.

| Field | BSON type / embedded shape | Presence / null | Default | Key | Constraints | Description |
| --- | --- | --- | --- | --- | --- | --- |
| `type` | `string` | R | — | — | App: MEASURE, BACKUP_MONGO, BACKUP_MEDIA, CLEANUP_MEDIA, RESTORE_MONGO, RESTORE_MEDIA | Origin kind USER/TOPIC, or backup step type in the backup step schema. |
| `status` | `string` | R | — | — | App: PENDING, RUNNING, SUCCEEDED, FAILED, SKIPPED, CANCELLED | Current state in the owning module; allowed states are listed in the lifecycle notes. |
| `started_at` | `date` | O | — | — | — | Time execution of this run, attempt or step actually began. |
| `finished_at` | `date` | O | — | — | — | Terminal execution time; null while unfinished. |
| `error` | `string` | O | — | — | — | Structured execution failure or null when no failure was recorded. |
| `result` | [BackupStepResult](#backupstepresult) | O | — | — | — | Step-specific result keys; see the complete discriminated map below. |

<a id="internal_notify_digestschedule"></a>
### `internal_notify_DigestSchedule`

**Source:** [apps/server/internal/notify/model.go](../apps/server/internal/notify/model.go).

DigestSchedule controls periodic system status digests using the shared daily-anchored schedule rules.

| Field | BSON type / embedded shape | Presence / null | Default | Key | Constraints | Description |
| --- | --- | --- | --- | --- | --- | --- |
| `enabled` | `bool` | R | App seed/read fallback: true | — | — | Whether this schedule is permitted to dispatch future work. |
| `anchor_time` | `string` | R | App seed/read fallback: "08:00" | — | — | Local HH:MM anchor for a repeating daily schedule. |
| `interval_minutes` | `int32/int64` | R | App seed/read fallback: 1440 | — | App: 60–1440; schedule validation also checks anchor/timezone | Minutes between anchored schedule slots; validated by the owning schedule API. |
| `timezone` | `string` | R | App seed/read fallback: "Asia/Ho_Chi_Minh" | — | — | IANA timezone used for local scheduling or retention boundaries. |

<a id="internal_publication_publication"></a>
### `internal_publication_Publication`

**Source:** [apps/server/internal/publication/model.go](../apps/server/internal/publication/model.go).

Publication is the admin decision stored in `topics.publication`; only this package writes it.

| Field | BSON type / embedded shape | Presence / null | Default | Key | Constraints | Description |
| --- | --- | --- | --- | --- | --- | --- |
| `mode` | `string` | R | — | — | App: AUTO, APPROVED, HIDDEN | Per-topic publication override mode. |
| `pinned` | `bool` | R | — | — | — | Whether the topic is pinned in public-site ordering. |
| `hidden_reason` | `string` | R; null allowed | — | — | — | Optional reason for forcing public visibility off. |
| `by` | `string` | R | — | — | — | Actor that made the manual decision. |
| `at` | `date` | R | — | — | — | UTC time of this recorded action or measurement. |

<a id="kafkaposition"></a>
### `KafkaPosition`

**Source:** [apps/processor/src/trend_processor/preprocessing/records.py](../apps/processor/src/trend_processor/preprocessing/records.py).

| Field | BSON type / embedded shape | Presence / null | Default | Key | Constraints | Description |
| --- | --- | --- | --- | --- | --- | --- |
| `topic` | `string` | R | — | — | — | Raw source Kafka topic carrying this event. |
| `partition` | `int32/int64` | R | — | — | — | Kafka partition number. |
| `offset` | `int32/int64` | R | — | — | — | Offset of this immutable event within its source partition. |

<a id="keywordreview"></a>
### `KeywordReview`

**Source:** [apps/processor/src/trend_processor/processing/topic_review.py](../apps/processor/src/trend_processor/processing/topic_review.py).

| Field | BSON type / embedded shape | Presence / null | Default | Key | Constraints | Description |
| --- | --- | --- | --- | --- | --- | --- |
| `status` | `string` | R | — | — | — | Review execution result: OK, REFUSED, or INCOMPLETE. |
| `decision` | `string` | R; null allowed | — | — | — | APPROVE or REJECT recommendation, not an approval side effect. |
| `score` | `int32/int64` | R; null allowed | — | — | — | Review score from 0 to 100. |
| `reason` | `string` | R; null allowed | — | — | — | Explanation for the recommendation. |
| `flags` | `document<string, bool>` | O | — | — | — | Named review issue flags; only in reviews made before v0.9.24. |
| `approve_probability` | `double` | R; null allowed | — | — | — | Calibrated APPROVE probability. |
| `flag_probabilities` | `document<string, double>` | O | — | — | — | Probability for each review issue flag; only in reviews made before v0.9.24. |
| `judgement_status` | `document<string, string>` | R | — | — | — | Per-question judgement status. |
| `reason_status` | `string` | R; null allowed | — | — | — | Status of the explanation generation call. |
| `incomplete_reason` | `string` | R; null allowed | — | — | — | Provider/truncation/empty-output reason when a complete description was unavailable. |
| `identity_key` | `string` | R | — | — | — | Stable fingerprint of the producer configuration; separates incompatible cached/vector spaces. |
| `model` | `string` | R | — | — | — | Model identifier used to produce this result, not an API credential. |
| `prompt_version` | `string` | R | — | — | — | Version of the analyzer instructions and decision questions. |
| `run_id` | `string` | R | — | — | — | Owning or producing pipeline run; a logical reference, not a database-enforced foreign key. |
| `reviewed_at` | `date` | R | — | — | — | Wall-clock time this review was produced. |

<a id="mediareference"></a>
### `MediaReference`

**Source:** [packages/contracts/src/trend_contracts/contracts.py](../packages/contracts/src/trend_contracts/contracts.py).

| Field | BSON type / embedded shape | Presence / null | Default | Key | Constraints | Description |
| --- | --- | --- | --- | --- | --- | --- |
| `role` | `string` | R | — | — | — | Image role: thumbnail or attachment according to scraper output. |
| `position` | `int32/int64` | R | — | — | — | Zero-based image position within its media role. |
| `original_url` | `string` | R | — | — | — | Observed remote image URL; bytes are referenced through storage. |
| `status` | `string` | R | — | — | App: NOT_REQUESTED, STORED, FAILED | NOT_REQUESTED, STORED, or FAILED archival outcome. |
| `storage` | [MediaStorage](#mediastorage) | R; null allowed | — | — | — | Immutable object reference when archival succeeded. |
| `error_code` | `string` | R; null allowed | — | — | — | Archival failure/skip reason code. |

<a id="mediastorage"></a>
### `MediaStorage`

**Source:** [packages/contracts/src/trend_contracts/contracts.py](../packages/contracts/src/trend_contracts/contracts.py).

| Field | BSON type / embedded shape | Presence / null | Default | Key | Constraints | Description |
| --- | --- | --- | --- | --- | --- | --- |
| `bucket` | `string` | R | — | — | — | Object-storage bucket name, not a credential. |
| `object_key` | `string` | R | — | — | — | Object-storage key of the archived media bytes. |
| `sha256` | `string` | R | — | — | — | Content digest of the archived immutable image bytes. |
| `mime_type` | `string` | R | — | — | — | Observed archived media MIME type. |
| `size_bytes` | `int32/int64` | R | — | — | — | Archived object length in bytes. |
| `stored_at` | `string (ISO-8601 UTC)` | R | — | — | — | Wall-clock time persistence or object archival completed. |

<a id="metricssnapshot"></a>
### `MetricsSnapshot`

**Source:** [packages/contracts/src/trend_contracts/contracts.py](../packages/contracts/src/trend_contracts/contracts.py).

| Field | BSON type / embedded shape | Presence / null | Default | Key | Constraints | Description |
| --- | --- | --- | --- | --- | --- | --- |
| `observed_at` | `string (ISO-8601 UTC)` | R | — | — | — | Time the measurement or observation represents. |
| `method` | `string` | R | — | — | — | official_api, public_web, or authenticated_web. |
| `views` | `int32/int64` | R; null allowed | — | — | — | Observed views; null must not be replaced with zero. |
| `likes` | `int32/int64` | R; null allowed | — | — | — | Observed likes/reactions. |
| `comments` | `int32/int64` | R; null allowed | — | — | — | Observed source comment count, distinct from sampled comments. |
| `shares` | `int32/int64` | R; null allowed | — | — | — | Observed shares. |
| `reposts` | `int32/int64` | R; null allowed | — | — | — | Observed reposts. |
| `quotes` | `int32/int64` | R; null allowed | — | — | — | Observed quote posts. |
| `saves` | `int32/int64` | R; null allowed | — | — | — | Observed saves/bookmarks. |

<a id="ocridentity"></a>
### `OCRIdentity`

**Source:** [apps/processor/src/trend_processor/processing/ocr.py](../apps/processor/src/trend_processor/processing/ocr.py).

| Field | BSON type / embedded shape | Presence / null | Default | Key | Constraints | Description |
| --- | --- | --- | --- | --- | --- | --- |
| `provider` | `string` | R | — | — | — | OCR provider implementation identifier. |
| `model` | `string` | R | — | — | — | Model identifier used to produce this result, not an API credential. |

<a id="pipeline_model_attempt"></a>
### `pipeline_model_Attempt`

**Source:** [apps/server/internal/pipeline/model/run.go](../apps/server/internal/pipeline/model/run.go).

Attempt is one dispatched worker job for one step.

| Field | BSON type / embedded shape | Presence / null | Default | Key | Constraints | Description |
| --- | --- | --- | --- | --- | --- | --- |
| `number` | `int64` | R | — | — | — | One-based attempt number within this step. |
| `job_id` | `string` | R | — | — | — | Worker job identity for this specific attempt. |
| `status` | `string` | R | — | — | App: same processing StepStatus values | Current state in the owning module; allowed states are listed in the lifecycle notes. |
| `input` | `binData (subtype 0)` | R; null allowed | — | — | — | Immutable dispatched job/poll input; pipeline attempts serialize JSON bytes as BSON binary. |
| `dispatched_at` | `date` | R | — | — | — | Time the server durably recorded/sent this attempt. |
| `accepted_at` | `date` | R; null allowed | — | — | — | Time the worker acknowledged accepting the attempt. |
| `started_at` | `date` | R; null allowed | — | — | — | Time execution of this run, attempt or step actually began. |
| `finished_at` | `date` | R; null allowed | — | — | — | Terminal execution time; null while unfinished. |
| `progress` | `document<string, int64>` | R; null allowed | — | — | — | Monotonic named progress counters from the latest accepted worker snapshot. |
| `counts` | `document<string, int64>` | R; null allowed | — | — | — | Final named counters reported by the worker; keys depend on the executed step. |
| `error` | [pipeline_model_RunError](#pipeline_model_runerror) | R; null allowed | — | — | — | Structured execution failure or null when no failure was recorded. |
| `snapshot_revision` | `int64` | R | — | — | — | Highest accepted worker snapshot revision; older snapshots cannot overwrite newer state. |
| `cancel_revision` | `int64` | R | — | — | — | Highest cancellation revision recorded for this attempt. |
| `unavailable_since` | `date` | R; null allowed | — | — | — | Start of the current worker-unavailable interval for reconciliation. |

<a id="pipeline_model_configchange"></a>
### `pipeline_model_ConfigChange`

**Source:** [apps/server/internal/pipeline/model/config.go](../apps/server/internal/pipeline/model/config.go).

ConfigChange is one changed parameter of a config revision.

| Field | BSON type / embedded shape | Presence / null | Default | Key | Constraints | Description |
| --- | --- | --- | --- | --- | --- | --- |
| `key` | `string` | R | — | — | — | Dotted configuration field path changed in this audit entry. |
| `before` | `BSON value` | R; null allowed | — | — | — | Prior values changed by this action; an audit snapshot, not a full subject copy. |
| `after` | `BSON value` | R; null allowed | — | — | — | Values written by this action; an audit snapshot, not a full subject copy. |

<a id="pipeline_model_criteria"></a>
### `pipeline_model_Criteria`

**Source:** [apps/server/internal/pipeline/model/run.go](../apps/server/internal/pipeline/model/run.go).

Criteria selects items last seen in `[LastSeenFrom, LastSeenUntil)` for reprocessing.

| Field | BSON type / embedded shape | Presence / null | Default | Key | Constraints | Description |
| --- | --- | --- | --- | --- | --- | --- |
| `sources` | `array<string>` | R; null allowed | — | — | — | Per-platform document counts for the containing population. |
| `last_seen_from` | `date` | R | — | — | — | Inclusive lower bound on content_items.last_seen_at. |
| `last_seen_until` | `date` | R | — | — | — | Upper time boundary on content_items.last_seen_at. |

<a id="pipeline_model_mapcluster"></a>
### `pipeline_model_MapCluster`

**Source:** [apps/server/internal/pipeline/model/cluster_map.go](../apps/server/internal/pipeline/model/cluster_map.go).

MapCluster keeps full-population statistics separate from sampled display counts.

| Field | BSON type / embedded shape | Presence / null | Default | Key | Constraints | Description |
| --- | --- | --- | --- | --- | --- | --- |
| `label` | `int32/int64` | R | — | — | — | Run-local integer cluster label, or a human decision document where explicitly typed. |
| `size` | `int32/int64` | R | — | — | — | Number of documents in the current cluster/topic population, not lifetime accumulated assignments. |
| `sampled_size` | `int32/int64` | R | — | — | — | Number of sampled map points assigned to this cluster. |
| `coarse_labels` | `array<int32/int64>` | R; null allowed | — | — | — | Macro labels represented by the final cluster. |
| `sources` | `document<string, int32/int64>` | R | — | — | — | Per-platform document counts for the containing population. |

<a id="pipeline_model_mappoint"></a>
### `pipeline_model_MapPoint`

**Source:** [apps/server/internal/pipeline/model/cluster_map.go](../apps/server/internal/pipeline/model/cluster_map.go).

MapPoint identifies a sampled document and its cluster.

| Field | BSON type / embedded shape | Presence / null | Default | Key | Constraints | Description |
| --- | --- | --- | --- | --- | --- | --- |
| `positions` | `document<string, `[pipeline_model_MapPosition](#pipeline_model_mapposition)`>` | R | — | — | — | Coordinates keyed by available layout name; each value has x and y. |
| `document_id` | `string` | R | — | REF | Logical reference to `item_documents._id`; no DB FK. | Reference to item_documents._id for the selected preprocessing version. |
| `x` | `double` | R | — | — | — | Horizontal coordinate of the selected 2D projection. |
| `y` | `double` | R | — | — | — | Vertical coordinate of the selected 2D projection. |
| `label` | `int32/int64` | R | — | — | — | Run-local integer cluster label, or a human decision document where explicitly typed. |
| `source` | `string` | R | — | — | — | Origin platform: threads, tiktok, youtube, news, or facebook. |
| `preview` | `string` | R | — | — | — | Bounded analysis-text prefix for the sampled point. |

<a id="pipeline_model_mapposition"></a>
### `pipeline_model_MapPosition`

**Source:** [apps/server/internal/pipeline/model/cluster_map.go](../apps/server/internal/pipeline/model/cluster_map.go).

MapPosition is a display coordinate of the same document under a named projection.

| Field | BSON type / embedded shape | Presence / null | Default | Key | Constraints | Description |
| --- | --- | --- | --- | --- | --- | --- |
| `x` | `double` | R | — | — | — | Horizontal coordinate of the selected 2D projection. |
| `y` | `double` | R | — | — | — | Vertical coordinate of the selected 2D projection. |

<a id="pipeline_model_offset"></a>
### `pipeline_model_Offset`

**Source:** [apps/server/internal/pipeline/model/run.go](../apps/server/internal/pipeline/model/run.go).

Offset is one sealed half-open Kafka range.

| Field | BSON type / embedded shape | Presence / null | Default | Key | Constraints | Description |
| --- | --- | --- | --- | --- | --- | --- |
| `topic` | `string` | R | — | — | — | Kafka topic name, not an analytical topic ID. |
| `partition` | `int64` | R | — | — | — | Nonnegative Kafka partition number. |
| `start_offset` | `int64` | R | — | — | — | Inclusive Kafka cursor at the beginning of a sealed range. |
| `end_offset` | `int64` | R | — | — | — | Exclusive Kafka cursor at the end of a sealed range. |

<a id="pipeline_model_matchingparameters"></a>
### `pipeline_model_MatchingParameters`

**Source:** [apps/server/internal/pipeline/model/run.go](../apps/server/internal/pipeline/model/run.go).

Rules of MATCH_TOPICS (ADR-0056).

| Field | BSON type / embedded shape | Presence / null | Default | Key | Constraints | Description |
| --- | --- | --- | --- | --- | --- | --- |
| `vietnamese_min_share` | `double` | R | 0.3 | — | App: 0..1 | A cluster is dropped as foreign when fewer of its sampled posts contain Vietnamese letters. |
| `language_sample_posts` | `int64` | R | 100 | — | App: 1..1000 | Posts read per cluster for the language check. |
| `candidate_topics` | `int64` | R | 3 | — | App: 1..5 | Existing topics compared with each cluster. |
| `llm_sample_posts` | `int64` | R | 30 | — | App: 5..100 | Posts of a cluster the LLM reads. |
| `llm_min_probability` | `double` | R | 0.7 | — | App: 0.51..1 | Probability needed to call a cluster one story, an advertisement, or the same story as a topic. |
| `min_cluster_share` | `double` | R | 0.7 | — | App: 0.01..1 | Without the LLM: share of the cluster that must already belong to the topic. |
| `min_topic_share` | `double` | R | 0.25 | — | App: 0..1 | Without the LLM: share of the topic's posts in the window the cluster must hold. |
| `regroup_leftovers` | `string` | O | `"on"` | — | App: `off`, `on` | Cluster leftover posts once more and judge the hot clusters. |
| `regroup_min_cluster_size` | `int64` | O | 40 | — | App: 10..1000 | Minimum cluster size of that second pass. |
| `sticky_min_cluster_share` | `double` | O | 0.5 | — | App: 0.01..1 | A cluster about to become a new topic joins an existing one when at least this share of its posts already belongs there. |
| `sticky_min_probability` | `double` | O | 0.4 | — | App: 0.01..1 | Probability of being the same story that is enough in that case. |

<a id="pipeline_model_reviewparameters"></a>
### `pipeline_model_ReviewParameters`

**Source:** [apps/server/internal/pipeline/model/parameters.go](../apps/server/internal/pipeline/model/parameters.go).

Rules of REVIEW_TOPICS and of the name comparison in ANALYZE_TOPICS.

| Field | BSON type / embedded shape | Presence / null | Default | Key | Constraints | Description |
| --- | --- | --- | --- | --- | --- | --- |
| `check_matter` | `string` | R | "on" | — | App: on, off | Ask whether a topic still is about its matter, and take it down when it is not. |
| `merge_duplicates` | `string` | R | "on" | — | App: on, off | Ask whether two topics are one story or one is part of the other, and merge them when they are. |
| `new_topic_runs` | `int64` | R | 4 | — | App: 1..100 | A topic seen in fewer runs is checked as soon as its main cluster is dropped. |
| `dropped_runs` | `int64` | R | 4 | — | App: 1..100 | An older topic is checked after its main cluster was dropped in this many runs in a row. |
| `recheck_runs` | `int64` | R | 1 | — | App: 1..1000 | Every topic is checked once per this many runs; 1 checks it in every run. |
| `llm_sample_posts` | `int64` | R | 30 | — | App: 5..100 | Posts of a topic the LLM reads in a check. |
| `llm_min_probability` | `double` | R | 0.7 | — | App: 0.51..1 | Probability needed to merge two topics. |
| `pair_min_similarity` | `double` | R | 0.7 | — | App: 0.01..1 | Two topics are compared when their posts are this alike. |
| `pair_min_shared` | `double` | R | 0.3 | — | App: 0.01..1 | Two topics are also compared when they held this share of posts in common. |
| `merge_same_names` | `string` | O | "on" | — | App: on, off | Merge topics whose names tell of one story, in the run that names them. |
| `name_min_probability` | `double` | O | 0.7 | — | App: 0.51..1 | Probability needed for that. Identical names merge without a question. |

<a id="pipeline_model_facetparameters"></a>
### `pipeline_model_FacetParameters`

**Source:** [apps/server/internal/pipeline/model/parameters.go](../apps/server/internal/pipeline/model/parameters.go).

Rules for dividing large topics, at the end of ANALYZE_TOPICS.

| Field | BSON type / embedded shape | Presence / null | Default | Key | Constraints | Description |
| --- | --- | --- | --- | --- | --- | --- |
| `enabled` | `string` | R | "on" | — | App: on, off | Divide large topics into facets. |
| `min_topic_posts` | `int64` | R | 200 | — | App: 20..100000 | A topic with fewer posts has no facets. |
| `max_facets` | `int64` | R | 8 | — | App: 2..12 | Most facets of one topic. |
| `max_other_share` | `double` | R | 0.2 | — | App: 0.01..1 | Above this share of posts in no facet, the LLM is asked for more. |
| `posts_per_call` | `int64` | R | 20 | — | App: 1..50 | Posts sorted in one call. |
| `min_facet_posts` | `int64` | R | 10 | — | App: 1..100000 | Posts a facet needs to be summarized and shown, and new posts before the next summary. |

<a id="pipeline_model_writingparameters"></a>
### `pipeline_model_WritingParameters`

**Source:** [apps/server/internal/pipeline/model/parameters.go](../apps/server/internal/pipeline/model/parameters.go).

How much the writing model reasons before it answers.

| Field | BSON type / embedded shape | Presence / null | Default | Key | Constraints | Description |
| --- | --- | --- | --- | --- | --- | --- |
| `topic_effort` | `string` | R | "none" | — | App: none, low, medium | Identity, content and representative posts. A change writes every current topic again. |
| `facet_effort` | `string` | R | "none" | — | App: none, low, medium | Names and summaries of facets. |

<a id="pipeline_model_processingparameters"></a>
### `pipeline_model_ProcessingParameters`

**Source:** [apps/server/internal/pipeline/model/run.go](../apps/server/internal/pipeline/model/run.go).

The parameters a run is given (ADR-0056). Every field except `topic_namespace` is edited on the configuration page; Default is the value the form starts from.

| Field | BSON type / embedded shape | Presence / null | Default | Key | Constraints | Description |
| --- | --- | --- | --- | --- | --- | --- |
| `analysis_mode` | `string` | R | "full" | — | App: full, none | full: the LLM filters clusters, recognises topics and writes them. none: no LLM call at all; topics continue by shared posts and keep a provisional name. |
| `data_sources` | `array<string>` | R | ["threads", "tiktok", "youtube", "news", "facebook"] | — | App: threads, tiktok, youtube, news, facebook | Sources a run analyses. Select at least one. |
| `discovery_scope` | `string` | R | "all" | — | App: all, seed_only | all includes every discovery; seed_only leaves out posts found only through keyword search. |
| `cluster_window_hours` | `int64` | R | 168 | — | App: 48..336 | Posts published within this many hours are analysed; older ones are not stored when crawled. |
| `query_relevance_min` | `double` | R | 0.21 | — | App: -1..1 | Smallest similarity between a search result and its keyword, after removing what all posts share. -1 keeps every result. |
| `keyword_review_mode` | `string` | R | "MANUAL" | — | App: MANUAL, LLM_ASSISTED | MANUAL: admins decide proposals alone. LLM_ASSISTED: the LLM scores each new proposal and admins still decide (ADR-0034). |
| `compose_recipe` | `string` | R | "v3" | — | App: title, title-text, v3, v3-gated-p90, v3-gated-p95, v3-noocr, v3-notx | Which document parts are joined into the embedded text and how long each may be (ADR-0035). A new recipe encodes the window again under its own vectors. |
| `embedding_profile` | `string` | R | "e5-large" | — | App: e5-large | Encoder of the run. A new profile encodes the window again; existing topics are not continued unless rekey-topics moves them. |
| `min_cluster_size` | `int64` | R | 100 | — | App: 2..5000 | Smaller groups of posts become outliers. |
| `min_samples` | `int64` | R | 5 | — | App: 1..500 | HDBSCAN min_samples: higher leaves more posts out. |
| `cluster_selection_method` | `string` | R | "eom" | — | App: eom, leaf | eom keeps large stable clusters; leaf splits them into the smallest ones. |
| `reduction` | `string` | R | "umap" | — | App: umap, pca, none | Space HDBSCAN clusters in: UMAP, PCA to the same number of dimensions, or the centered vectors themselves. |
| `umap_neighbors` | `int64` | R | 10 | — | App: 2..200 | Local neighbourhood size of the projection. |
| `umap_components` | `int64` | R | 5 | — | App: 2..100 | Dimensions after UMAP or PCA. |
| `seed` | `int64` | R | 42 | — | App: 0..2147483647 | Keeps clustering reproducible between runs. |
| `burst_mode` | `string` | R | "off" | — | App: off, on | A second HDBSCAN over outliers and recent posts with a small minimum size (ADR-0036). |
| `burst_alpha` | `double` | R | 0.01 | — | App: 0.001..0.2 | Burst minimum size = this x posts in the burst window, kept between 15 and 40. |
| `burst_window_hours` | `int64` | R | 48 | — | App: 6..168 | Recent posts the burst pass adds to the outliers. |
| `matching` | [pipeline_model_MatchingParameters](#pipeline_model_matchingparameters) | R | — | — | — | Rules of MATCH_TOPICS. |
| `review` | [pipeline_model_ReviewParameters](#pipeline_model_reviewparameters) | R | — | — | — | Rules of REVIEW_TOPICS. |
| `facets` | [pipeline_model_FacetParameters](#pipeline_model_facetparameters) | R | — | — | — | Rules for dividing large topics. |
| `writing` | [pipeline_model_WritingParameters](#pipeline_model_writingparameters) | R | — | — | — | Reasoning effort of the writing model. |
| `trend` | [pipeline_model_TrendParameters](#pipeline_model_trendparameters) | R | — | — | — | Rules of DETECT_TRENDS and UPDATE_TRENDS. |
| `topic_namespace` | `string` | O | — | — | — | Set only on runs of a backtest series. |

<a id="pipeline_model_trendparameters"></a>
### `pipeline_model_TrendParameters`

**Source:** [apps/server/internal/pipeline/model/run.go](../apps/server/internal/pipeline/model/run.go).

Rules of DETECT_TRENDS and UPDATE_TRENDS (ADR-0056).

| Field | BSON type / embedded shape | Presence / null | Default | Key | Constraints | Description |
| --- | --- | --- | --- | --- | --- | --- |
| `open_min_posts` | `int64` | R | 40 | — | App: 1..100000 | Posts in 24 hours a topic needs to open a trend. |
| `open_min_channels` | `int64` | R | 10 | — | App: 1..1000 | Different channels in the same 24 hours. |
| `open_min_sources` | `int64` | R | 3 | — | App: 1..5 | Different platforms in the same 24 hours. |
| `unconfirmed_min_growth` | `double` | R | 1.5 | — | App: 1..100 | Topics the LLM has not confirmed must also grow this many times over their recent daily mean. |
| `growth_baseline_days` | `int64` | R | 3 | — | App: 1..6 | Days before today the growth is compared with. |
| `close_below_posts` | `int64` | R | 20 | — | App: 1..100000 | A run is quiet when the topic has fewer posts than this in 24 hours. |
| `close_after_runs` | `int64` | R | 8 | — | App: 1..100 | Quiet runs in a row that end a trend. |
| `emerging_runs` | `int64` | O | 4 | — | App: 1..100 | Runs a new trend stays EMERGING. |
| `direction_min_change` | `double` | R | 0.1 | — | App: 0..0.99 | Change against the 24 hours before that switches the label; a smaller one keeps it. |
| `outage_after_hours` | `int64` | R | 12 | — | App: 1..168 | A source without a successful crawl for this long counts as down. |
| `outage_max_volume_ratio` | `double` | R | 0.3 | — | App: 0..0.99 | A source also counts as down when its 24-hour volume is below this share of its usual volume. |
| `outage_baseline_days` | `int64` | R | 6 | — | App: 1..6 | Days before today that define the usual volume. |
| `outage_ignore_after_days` | `int64` | R | 7 | — | App: 1..90 | A source silent for longer is no longer waited for. |
| `outage_posts_discount` | `int64` | R | 5 | — | App: 0..1000 | Posts taken off the opening threshold per source that is down. |
| `outage_min_open_posts` | `int64` | R | 30 | — | App: 1..100000 | The opening threshold never goes below this during an outage. |

<a id="pipeline_model_resetpartition"></a>
### `pipeline_model_ResetPartition`

**Source:** [apps/server/internal/pipeline/model/offset_reset.go](../apps/server/internal/pipeline/model/offset_reset.go).

ResetPartition is one partition of an offset reset: where reading continued before it and where it starts after.

| Field | BSON type / embedded shape | Presence / null | Default | Key | Constraints | Description |
| --- | --- | --- | --- | --- | --- | --- |
| `topic` | `string` | R | — | — | — | Kafka topic name, not an analytical topic ID. |
| `partition` | `int64` | R | — | — | — | Nonnegative Kafka partition number. |
| `low` | `int64` | R | — | — | — | Kafka partition low watermark observed at reset. |
| `high` | `int64` | R | — | — | — | Kafka partition high watermark observed at reset. |
| `before` | `int64` | R | — | — | — | Prior values changed by this action; an audit snapshot, not a full subject copy. |
| `after` | `int64` | R | — | — | — | Values written by this action; an audit snapshot, not a full subject copy. |

<a id="pipeline_model_runerror"></a>
### `pipeline_model_RunError`

**Source:** [apps/server/internal/pipeline/model/run.go](../apps/server/internal/pipeline/model/run.go).

RunError summarizes why a step or run failed.

| Field | BSON type / embedded shape | Presence / null | Default | Key | Constraints | Description |
| --- | --- | --- | --- | --- | --- | --- |
| `code` | `string` | R | — | — | — | Stable application error code; consumers must not parse free-form messages. |
| `message` | `string` | R | — | — | — | Diagnostic or user-submitted text, according to the containing document. |

<a id="pipeline_model_sealed"></a>
### `pipeline_model_Sealed`

**Source:** [apps/server/internal/pipeline/model/run.go](../apps/server/internal/pipeline/model/run.go).

Sealed is the frozen input produced by SEAL_INPUT; retries reuse it unchanged.

| Field | BSON type / embedded shape | Presence / null | Default | Key | Constraints | Description |
| --- | --- | --- | --- | --- | --- | --- |
| `offsets` | `array<`[pipeline_model_Offset](#pipeline_model_offset)`>` | R; null allowed | — | — | — | Sealed Kafka topic/partition half-open ranges. |
| `criteria` | [pipeline_model_Criteria](#pipeline_model_criteria) | R; null allowed | — | — | — | Source/last-seen boundaries used for database selection. |
| `evaluated_at` | `date` | R; null allowed | — | — | — | Sealed evaluation time T of the run, not the wall-clock time a worker completed. |

<a id="pipeline_model_step"></a>
### `pipeline_model_Step`

**Source:** [apps/server/internal/pipeline/model/run.go](../apps/server/internal/pipeline/model/run.go).

Step is the state and attempt history of one pipeline step.

| Field | BSON type / embedded shape | Presence / null | Default | Key | Constraints | Description |
| --- | --- | --- | --- | --- | --- | --- |
| `name` | `string` | R | — | — | — | Human-readable name of the subject at this write; see collection-specific identity rules. |
| `stage` | `string` | R | — | — | — | Coarse orchestration stage grouping this processing step. |
| `status` | `string` | R | — | — | App: PENDING, QUEUED, RUNNING, CANCEL_REQUESTED, COMPLETED, FAILED, CANCELLED, UNKNOWN | Current state in the owning module; allowed states are listed in the lifecycle notes. |
| `attempts` | `array<`[pipeline_model_Attempt](#pipeline_model_attempt)`>` | R; null allowed | — | — | — | Ordered dispatch/retry attempts of this step. |

<a id="proposal_model_linkedkeyword"></a>
### `proposal_model_LinkedKeyword`

**Source:** [apps/server/internal/proposal/model/proposal.go](../apps/server/internal/proposal/model/proposal.go).

LinkedKeyword records the scraper keyword an approval created or found for one source.

| Field | BSON type / embedded shape | Presence / null | Default | Key | Constraints | Description |
| --- | --- | --- | --- | --- | --- | --- |
| `source` | `string` | R | — | — | — | Origin platform: threads, tiktok, youtube, news, or facebook. |
| `keyword_id` | `string` | R | — | REF | Logical reference to `scraper_keywords._id`; no DB FK. | Reference to scraper_keywords._id for the approved source/query. |
| `created` | `bool` | R | — | — | — | Created is false when the source already had a keyword with the same query. |
| `reactivated` | `bool` | O | — | — | — | Reactivated is true when an existing inactive or archived keyword was turned back on. |

<a id="rawcontent"></a>
### `RawContent`

**Source:** [packages/contracts/src/trend_contracts/contracts.py](../packages/contracts/src/trend_contracts/contracts.py).

| Field | BSON type / embedded shape | Presence / null | Default | Key | Constraints | Description |
| --- | --- | --- | --- | --- | --- | --- |
| `title` | `string` | R; null allowed | — | — | — | Observed source title, independent of body text. |
| `text` | `string` | R; null allowed | — | — | — | Original observed body/caption; null means unobserved. |
| `tags` | `array<string>` | R; null allowed | — | — | — | Source tags/hashtags in their observed representation. |
| `language` | `string` | R; null allowed | — | — | — | Reported or detected source language. |
| `thumbnail_url` | `string` | R; null allowed | — | — | — | Original thumbnail URL; not a guarantee the bytes were archived. |
| `duration_seconds` | `int32/int64` | R; null allowed | — | — | — | Observed video duration in whole seconds. |
| `media` | `array<`[MediaReference](#mediareference)`>` | R; null allowed | — | — | — | Image references; null means unobserved, an empty array means observed with no images. Missing on accepted raw-v1 events. |
| `media_completeness` | `string` | R | — | — | App: UNKNOWN, PARTIAL, COMPLETE | Image-list completeness; required on raw-v2, absent on accepted raw-v1. |
| `transcript` | [Transcript](#transcript) | O | — | — | — | Existing-subtitle collection attempt, when enabled/supported. |
| `comments` | [CommentSample](#commentsample) | O | — | — | — | Top-comment collection attempt, when enabled/supported. |

<a id="rssmetadata"></a>
### `RSSMetadata`

**Source:** [apps/scraper/news/src/news_scraper/parser.py](../apps/scraper/news/src/news_scraper/parser.py).

| Field | BSON type / embedded shape | Presence / null | Default | Key | Constraints | Description |
| --- | --- | --- | --- | --- | --- | --- |
| `feed_urls` | `array<string>` | R | — | — | — | Feeds that independently reported this publisher item. |
| `observations` | `array<`[RSSOccurrence](#rssoccurrence)`>` | R | — | — | — | Raw fields for each deduplicated RSS occurrence. |

<a id="rssoccurrence"></a>
### `RSSOccurrence`

**Source:** [apps/scraper/news/src/news_scraper/parser.py](../apps/scraper/news/src/news_scraper/parser.py).

| Field | BSON type / embedded shape | Presence / null | Default | Key | Constraints | Description |
| --- | --- | --- | --- | --- | --- | --- |
| `feed_url` | `string` | R | — | — | — | Feed URL that contained this occurrence. |
| `feed_title` | `string` | R; null allowed | — | — | — | Feed-level title. |
| `feed_language` | `string` | R; null allowed | — | — | — | Feed-level language metadata. |
| `title_raw` | `string` | R; null allowed | — | — | — | Unnormalized source title. |
| `guid` | `string` | R; null allowed | — | — | — | Raw RSS GUID. |
| `link_raw` | `string` | R; null allowed | — | — | — | Raw RSS link before canonicalization. |
| `description_raw` | `string` | R; null allowed | — | — | — | Original feed description. |
| `pub_date_raw` | `string` | R; null allowed | — | — | — | Original RSS/Atom publication timestamp. |
| `byline` | `string` | R; null allowed | — | — | — | Author/byline as reported by the feed. |
| `published_at_source` | `string` | R; null allowed | — | — | — | Parser-selected provenance for the publication timestamp. |

<a id="scraper_model_keywordorigin"></a>
### `scraper_model_KeywordOrigin`

**Source:** [apps/server/internal/scraper/model/keyword.go](../apps/server/internal/scraper/model/keyword.go).

KeywordOrigin preserves provenance; TopicID is nil for user-created keywords.

TopicName is the topic's name when the keyword was approved (plan v0.9 section 3.8): topics are renamed by
later analyses, while the keyword keeps the context it was approved in. Keywords approved before v0.9 have
no stored name; listing fills it from the topic's current name.

| Field | BSON type / embedded shape | Presence / null | Default | Key | Constraints | Description |
| --- | --- | --- | --- | --- | --- | --- |
| `type` | `string` | R | — | — | — | Origin kind USER/TOPIC, or backup step type in the backup step schema. |
| `topic_id` | `string` | R; null allowed | — | REF | Logical reference to `topics._id`; no DB FK. | Application reference to topics._id; MongoDB does not enforce a foreign key. |
| `topic_name` | `string` | O | — | — | — | Topic name captured when creating the proposal or keyword; not automatically refreshed with every rename. |

<a id="scraper_model_pollinput"></a>
### `scraper_model_PollInput`

**Source:** [apps/server/internal/scraper/model/run.go](../apps/server/internal/scraper/model/run.go).

PollInput freezes the control payload for identical retries after config changes.

| Field | BSON type / embedded shape | Presence / null | Default | Key | Constraints | Description |
| --- | --- | --- | --- | --- | --- | --- |
| `targets` | `array<`[scraper_model_PollTarget](#scraper_model_polltarget)`>` | R; null allowed | — | — | — | Immutable seed/query targets dispatched with this poll. |
| `options` | [scraper_model_RuntimeOverrides](#scraper_model_runtimeoverrides) | R; null allowed | — | — | — | Runtime option overrides dispatched with this poll. |

<a id="scraper_model_polltarget"></a>
### `scraper_model_PollTarget`

**Source:** [apps/server/internal/scraper/model/run.go](../apps/server/internal/scraper/model/run.go).

PollTarget holds a complete backend-owned seed or keyword definition.

| Field | BSON type / embedded shape | Presence / null | Default | Key | Constraints | Description |
| --- | --- | --- | --- | --- | --- | --- |
| `kind` | `string` | R | — | — | — | Run/cache/log discriminant defined by the containing collection. |
| `target_key` | `string` | O | — | — | — | Canonical source-specific seed identity; stable within its source. |
| `display_name` | `string` | O | — | — | — | Seed/channel label for operators; it is not a topic analysis name. |
| `channel_config` | [scraper_model_SeedChannelConfig](#scraper_model_seedchannelconfig) | O | — | — | — | Source-specific seed options captured for reproducible collection. |
| `query` | `string` | O | — | — | — | Normalized search phrase used for discovery, matching, or keyword review. |

<a id="scraper_model_runcounts"></a>
### `scraper_model_RunCounts`

**Source:** [apps/server/internal/scraper/model/run.go](../apps/server/internal/scraper/model/run.go).

RunCounts exposes aggregate counters without retaining scraped content.

| Field | BSON type / embedded shape | Presence / null | Default | Key | Constraints | Description |
| --- | --- | --- | --- | --- | --- | --- |
| `targets_requested` | `int64` | R | — | — | — | Number of poll targets requested. |
| `targets_failed` | `int64` | R | — | — | — | Number of targets that failed in this poll. |
| `items_published` | `int64` | R | — | — | — | Number of raw source events published by the poll. |
| `media_discovered` | `int64` | R; null allowed | — | — | — | Count of observed image references. |
| `media_stored` | `int64` | R; null allowed | — | — | — | Count of successfully archived image references. |
| `media_failed` | `int64` | R; null allowed | — | — | — | Count of image archival failures. |
| `media_bytes_stored` | `int64` | R; null allowed | — | — | — | Sum of archived image bytes. |
| `items_media_incomplete` | `int64` | R; null allowed | — | — | — | Number of items whose observed image archive was incomplete. |

<a id="scraper_model_runerror"></a>
### `scraper_model_RunError`

**Source:** [apps/server/internal/scraper/model/run.go](../apps/server/internal/scraper/model/run.go).

RunError is a bounded safe summary for a terminal run.

| Field | BSON type / embedded shape | Presence / null | Default | Key | Constraints | Description |
| --- | --- | --- | --- | --- | --- | --- |
| `code` | `string` | R | — | — | — | Stable application error code; consumers must not parse free-form messages. |
| `message` | `string` | R | — | — | — | Diagnostic or user-submitted text, according to the containing document. |

<a id="scraper_model_runtimeoverrides"></a>
### `scraper_model_RuntimeOverrides`

**Source:** [apps/server/internal/scraper/model/config.go](../apps/server/internal/scraper/model/config.go).

RuntimeOverrides contains optional source-specific runtime settings.
Nil fields use the scraper's environment defaults and are omitted from BSON.

| Field | BSON type / embedded shape | Presence / null | Default | Key | Constraints | Description |
| --- | --- | --- | --- | --- | --- | --- |
| `seed_item_limit` | `int32/int64` | O | — | — | — | Maximum items requested per seed target. |
| `download_images` | `bool` | O | — | — | — | Whether image archival is requested during scraping. |
| `fetch_transcript` | `bool` | O | — | — | — | Whether existing subtitle tracks are requested. |
| `fetch_comments` | `bool` | O | — | — | — | Whether anonymized comment samples are requested. |
| `comments_per_target` | `int32/int64` | O | — | — | — | Source-specific per-target comment sample budget. |
| `comments_per_post` | `int32/int64` | O | — | — | — | Source-specific per-post comment sample budget. |
| `keyword_item_limit` | `int32/int64` | O | — | — | — | Maximum results requested per search query. |
| `seed_timeout_seconds` | `double` | O | — | — | — | Whole seed-target execution timeout in seconds. |
| `keyword_timeout_seconds` | `double` | O | — | — | — | Whole query-target execution timeout in seconds. |
| `poll_timeout_seconds` | `double` | O | — | — | — | Whole poll execution timeout in seconds. |
| `request_timeout_seconds` | `double` | O | — | — | — | Individual network-request timeout in seconds. |
| `target_delay_seconds` | `double` | O | — | — | — | Fixed delay between source targets in seconds, where supported. |
| `target_delay_min_seconds` | `double` | O | — | — | — | Minimum randomized inter-target delay in seconds. |
| `target_delay_max_seconds` | `double` | O | — | — | — | Maximum randomized inter-target delay in seconds. |
| `captcha_reload_rounds` | `int32/int64` | O | — | — | — | TikTok page reloads after every captcha attempt failed, 0 to 10. |
| `worker_count` | `int32/int64` | O | — | — | — | Source worker concurrency override. |
| `item_limit_per_feed` | `int32/int64` | O | — | — | — | Maximum articles consumed from one RSS feed. |

<a id="scraper_model_schedule"></a>
### `scraper_model_Schedule`

**Source:** [apps/server/internal/scraper/model/config.go](../apps/server/internal/scraper/model/config.go).

Schedule defines the local daily anchor and interval for automatic polling.

| Field | BSON type / embedded shape | Presence / null | Default | Key | Constraints | Description |
| --- | --- | --- | --- | --- | --- | --- |
| `is_enabled` | `bool` | R | — | — | — | Whether the scraper or schedule is enabled. |
| `timezone` | `string` | R | — | — | — | IANA timezone used for local scheduling or retention boundaries. |
| `anchor_time` | `string` | R | — | — | — | Local HH:MM anchor for a repeating daily schedule. |
| `interval_minutes` | `int32/int64` | R | — | — | — | Minutes between anchored schedule slots; validated by the owning schedule API. |
| `target_scope` | `string` | O | — | — | — | TargetScope selects the target groups each scheduled run polls; empty (configs saved before v0.8) means ALL. |

<a id="scraper_model_seedchannelconfig"></a>
### `scraper_model_SeedChannelConfig`

**Source:** [apps/server/internal/scraper/model/seed_channel.go](../apps/server/internal/scraper/model/seed_channel.go).

SeedChannelConfig holds the source-specific YouTube or News settings.
Service validation allows only the fields belonging to the source.

| Field | BSON type / embedded shape | Presence / null | Default | Key | Constraints | Description |
| --- | --- | --- | --- | --- | --- | --- |
| `group` | `string` | O | — | — | — | Optional source collection group, not a MongoDB collection. |
| `publisher_id` | `string` | O | — | — | — | Canonical publisher identity grouping this News seed's feeds. |
| `rss_index_url` | `string` | O | — | — | — | Publisher RSS index page used to discover feeds. |
| `feed_urls` | `array<string>` | O | — | — | — | Explicit RSS/Atom feed URLs for this publisher seed. |
| `default_timezone` | `string` | O | — | — | — | Timezone assumed for source timestamps that omit one. |
| `feed_path_prefixes` | `array<string>` | O | — | — | — | Allowed feed URL path prefixes when discovering a publisher's feeds. |

<a id="sourcespecific"></a>
### `SourceSpecific`

**Source:** [packages/contracts/src/trend_contracts/contracts.py](../packages/contracts/src/trend_contracts/contracts.py).

| Field | BSON type / embedded shape | Presence / null | Default | Key | Constraints | Description |
| --- | --- | --- | --- | --- | --- | --- |
| `threads` | [ThreadsMetadata](#threadsmetadata) | O | — | — | — | Threads-only public-web provenance. |
| `tiktok` | [TikTokMetadata](#tiktokmetadata) | O | — | — | — | TikTok surface/ranking provenance. |
| `youtube` | [YouTubeMetadata](#youtubemetadata) | O | — | — | — | YouTube API provenance. |
| `rss` | [RSSMetadata](#rssmetadata) | O | — | — | — | Publisher RSS occurrences collapsed into one item event. |
| `facebook` | [FacebookMetadata](#facebookmetadata) | O | — | — | — | Public page/group/search provenance. |
| `<additional key>` | `BSON value` | O | — | — | — | Explicitly open extension map in RawPostEvent; no closed cross-source schema is imposed. |

<a id="textpart"></a>
### `TextPart`

**Source:** [apps/processor/src/trend_processor/preprocessing/compose.py](../apps/processor/src/trend_processor/preprocessing/compose.py).

| Field | BSON type / embedded shape | Presence / null | Default | Key | Constraints | Description |
| --- | --- | --- | --- | --- | --- | --- |
| `part` | `string` | R | — | — | — | Included composition component: title, text, transcript, tags, or ocr. |
| `observation_id` | `string` | R | — | REF | Logical reference to `item_observations._id`; no DB FK. | Observation supplying this particular component; a borrowed transcript can differ. |
| `chars` | `int32/int64` | R | — | — | — | Characters retained from this component. |
| `truncated` | `bool` | R | — | — | — | Whether the composition rule truncated this component. |

<a id="threadsmetadata"></a>
### `ThreadsMetadata`

**Source:** [apps/scraper/threads/src/threads_scraper/parser.py](../apps/scraper/threads/src/threads_scraper/parser.py).

| Field | BSON type / embedded shape | Presence / null | Default | Key | Constraints | Description |
| --- | --- | --- | --- | --- | --- | --- |
| `published_at_raw` | `string` | O; null allowed | — | — | — | Raw timestamp text read from the source card. |
| `web_status` | `string` | O | — | — | — | Card completeness/status selected by the parser. |
| `collection_method` | `string` | O | — | — | — | Actual collection path used for the card. |

<a id="tiktokmetadata"></a>
### `TikTokMetadata`

**Source:** [apps/scraper/tiktok/src/tiktok_scraper/parser.py](../apps/scraper/tiktok/src/tiktok_scraper/parser.py).

| Field | BSON type / embedded shape | Presence / null | Default | Key | Constraints | Description |
| --- | --- | --- | --- | --- | --- | --- |
| `discovery_surface` | `string` | R | — | — | — | profile_web or the specific search surface. |
| `result_rank` | `int32/int64` | R; null allowed | — | — | — | Rank in the discovered profile/search result. |
| `item_surface` | `string` | R | — | — | — | API/list surface from which the full item was read. |

<a id="topchannel"></a>
### `TopChannel`

**Source:** [apps/processor/src/trend_processor/processing/dynamics.py](../apps/processor/src/trend_processor/processing/dynamics.py).

| Field | BSON type / embedded shape | Presence / null | Default | Key | Constraints | Description |
| --- | --- | --- | --- | --- | --- | --- |
| `channel` | `string` | R | — | — | — | Canonical source:author key. |
| `posts` | `int32/int64` | R | — | — | — | Posts attributed to this channel. |

<a id="topicfacet"></a>
### `TopicFacet`

**Source:** [apps/processor/src/trend_processor/steps/facets.py](../apps/processor/src/trend_processor/steps/facets.py).

One element of `topics.facets`. `id`, `name` and `description` never change after the facet is created; the code counts everything else.

| Field | BSON type / embedded shape | Presence / null | Default | Key | Constraints | Description |
| --- | --- | --- | --- | --- | --- | --- |
| `id` | `string` | R | — | — | Referenced by `topic_assignments.facet_id`. | Facet ID. |
| `name` | `string` | R | — | — | App: up to 60 characters. | Display name. |
| `description` | `string` | R | — | — | App: up to 300 characters. | Which posts belong here; read when posts are sorted. |
| `summary` | `string` | R; null allowed | — | — | App: up to 400 characters. | Its most discussed story; empty until the facet has enough posts. |
| `summarized_size` | `int32/int64` | R | 0 | — | — | Posts of the facet when the summary was written. |
| `created_by_run_id` | `string` | R | — | REF | Logical reference to `pipeline_runs._id`; no DB FK. | Run that created it. |
| `size` | `int32/int64` | R | — | — | — | Posts of the facet. |
| `share` | `double` | R | — | — | — | Its share of the sorted posts that are about the topic. |
| `new_24h` | `int32/int64` | R | — | — | — | Posts of the last 24 hours. |
| `representative_document_ids` | `array<string>` | R | — | — | — | Posts shown for the facet. |
| `last_seen_at` | `date` | R; null allowed | — | — | — | Time of its newest post. |

<a id="topicfacetsstate"></a>
### `TopicFacetsState`

**Source:** [apps/processor/src/trend_processor/steps/facets.py](../apps/processor/src/trend_processor/steps/facets.py).

| Field | BSON type / embedded shape | Presence / null | Default | Key | Constraints | Description |
| --- | --- | --- | --- | --- | --- | --- |
| `kind` | `string` | O | — | — | App: EVENT, INCIDENT, UNSETTLED, UNANSWERED | What the model called the topic. Only an EVENT is divided. |
| `planned_size` | `int32/int64` | O | — | — | — | Posts when facets were last asked for. A topic without facets is asked about again at twice that size. |
| `extended_size` | `int32/int64` | O | — | — | — | Posts in no facet when more facets were last asked for. |
| `off_topic_size` | `int32/int64` | R | — | — | — | Posts that are not about the topic. |
| `unsorted_size` | `int32/int64` | R | — | — | — | Posts not sorted yet. |
| `run_id` | `string` | R | — | REF | Logical reference to `pipeline_runs._id`; no DB FK. | Run that wrote the facets last. |
| `before` | `document` | R | — | — | — | The facet fields before that run, used when it is run again. |

<a id="topicanalysis"></a>
### `TopicAnalysis`

Current text and labels of a topic.

| Field | BSON type / embedded shape | Presence / null | Default | Key | Constraints | Description |
| --- | --- | --- | --- | --- | --- | --- |
| `summary` | `string` | R | — | — | — | Vietnamese summary. |
| `development` | `string` | R | — | — | — | How the story moved so far. |
| `entities` | `array<string>` | R | — | — | — | People, places and organizations. |
| `search_queries` | `array<string>` | R | — | — | — | Phrases proposed as crawl keywords. |
| `selected_posts` | `array<document>` | R | — | — | — | Representative posts, up to three per platform and grouped by platform, picked by their own LLM call from the 10 most popular posts of each platform; a failed call keeps the previous ones. |
| `marketing` | `document` | R | — | — | App: stance RIDE, CAUTIOUS, AVOID | Stance, rationale and actions. |
| `social_management` | `document` | R | — | — | App: stance MONITOR, WATCH, INTERVENE | Stance, rationale and 5 actions, like `marketing`. |
| `sentiment` | `string` | R; null allowed | — | — | App: POSITIVE, NEUTRAL, NEGATIVE | Label of the review call. |
| `risk` | `string` | R; null allowed | — | — | App: LOW, MEDIUM, HIGH | Label of the review call. |
| `risk_reason` | `string` | O | — | — | — | One sentence on what could turn into a media risk, from the writer; missing on text written before `topic-writer-v4`. |
| `review_status` | `string` | R | — | — | — | PENDING, OK, REFUSED or FAILED; a failed review is asked again in the next run. |
| `identity_key` | `string` | R | — | — | — | Fingerprint of the writer. |
| `review_identity_key` | `string` | R | — | — | — | Fingerprint of the reviewer. |
| `model` | `string` | R | — | — | — | Model of the writer. |
| `reasoning_effort` | `string` | R | — | — | — | Its effort. |
| `prompt_version` | `string` | R | — | — | — | Its prompt version. |
| `analyzed_run_id` | `string` | R | — | REF | Logical reference to `pipeline_runs._id`; no DB FK. | Run that wrote it. |
| `analyzed_at` | `date` | R | — | — | — | Evaluation time of that run. |
| `usage` | [Usage](#usage) | R | — | — | — | Tokens of both calls. |

<a id="transcript"></a>
### `Transcript`

**Source:** [packages/contracts/src/trend_contracts/contracts.py](../packages/contracts/src/trend_contracts/contracts.py).

| Field | BSON type / embedded shape | Presence / null | Default | Key | Constraints | Description |
| --- | --- | --- | --- | --- | --- | --- |
| `status` | `string` | R | — | — | App: SUCCESS, NO_TRACKS_OBSERVED, LANGUAGE_UNAVAILABLE, FAILED, SKIPPED | SUCCESS, NO_TRACKS_OBSERVED, LANGUAGE_UNAVAILABLE, FAILED, or SKIPPED. |
| `language` | `string` | R; null allowed | — | — | — | Reported subtitle language. |
| `is_generated` | `bool` | R; null allowed | — | — | — | Whether the source reported automatically generated captions. |
| `provenance` | `string` | R; null allowed | — | — | — | Source of the existing subtitle track. |
| `observed_at` | `string (ISO-8601 UTC)` | R | — | — | — | Time the measurement or observation represents. |
| `text` | `string` | R; null allowed | — | — | — | Collected existing subtitle text; no invented ASR transcript. |
| `error_code` | `string` | R; null allowed | — | — | — | Subtitle retrieval failure or skip code. |
| `segments` | `array<`[TranscriptSegment](#transcriptsegment)`>` | O | — | — | App: at most 10,000; empty unless SUCCESS. | Accepted legacy raw-v2 cues; current producers emit text-only transcripts. |

<a id="transcriptsegment"></a>
### `TranscriptSegment`

**Source:** [packages/contracts/src/trend_contracts/validation.py](../packages/contracts/src/trend_contracts/validation.py).

| Field | BSON type / embedded shape | Presence / null | Default | Key | Constraints | Description |
| --- | --- | --- | --- | --- | --- | --- |
| `text` | `string` | R | — | — | — | Nonempty cue text in accepted legacy transcripts. |
| `start` | `double/int32/int64` | R; null allowed | — | — | — | Nonnegative finite start offset in seconds. |
| `duration` | `double/int32/int64` | R; null allowed | — | — | — | Nonnegative finite cue duration in seconds. |

<a id="trenddynamics"></a>
### `TrendDynamics`

**Source:** [apps/processor/src/trend_processor/processing/dynamics.py](../apps/processor/src/trend_processor/processing/dynamics.py).

| Field | BSON type / embedded shape | Presence / null | Default | Key | Constraints | Description |
| --- | --- | --- | --- | --- | --- | --- |
| `evaluated_at` | `date` | R | — | — | — | Sealed evaluation time T of the run, not the wall-clock time a worker completed. |
| `window_hours` | `int32/int64` | R | — | — | — | Bucket size in hours. |
| `first_post_at` | `date` | R; null allowed | — | — | — | Earliest publication among the supplied members. |
| `first_source` | `string` | R; null allowed | — | — | — | Platform of the earliest supplied member. |
| `posts` | `int32/int64` | R | — | — | — | Number of supplied topic members represented by this snapshot. |
| `channels` | `int32/int64` | R | — | — | — | Distinct known channels over this snapshot. |
| `windows` | `array<`[DynamicsWindow](#dynamicswindow)`>` | R | — | — | — | Activity buckets in chronological order. |
| `outside_seed_share` | `double` | R; null allowed | — | — | — | Fraction of known channels outside seed channels. |
| `source_shares` | `document<string, double>` | R | — | — | — | Platform fractions of posts. |
| `top_channels` | `array<`[TopChannel](#topchannel)`>` | R | — | — | — | Highest-volume channels. |
| `top_channels_share` | `double` | R; null allowed | — | — | — | Share of posts from these top channels. |
| `engagement_change` | `double` | R; null allowed | — | — | — | Currently always null; reserved by the existing writer. |

<a id="usage"></a>
### `Usage`

**Source:** [apps/processor/src/trend_processor/processing/llm_common.py](../apps/processor/src/trend_processor/processing/llm_common.py).

| Field | BSON type / embedded shape | Presence / null | Default | Key | Constraints | Description |
| --- | --- | --- | --- | --- | --- | --- |
| `input_tokens` | `int32/int64` | R | — | — | — | Total input tokens reported for the producing model calls. |
| `cached_tokens` | `int32/int64` | R | — | — | — | Provider-reported cached input tokens, included in input token totals. |
| `output_tokens` | `int32/int64` | R | — | — | — | Total output tokens reported for the producing model calls. |
| `reasoning_tokens` | `int32/int64` | R | — | — | — | Provider-reported reasoning tokens, included in output token accounting. |

<a id="youtubemetadata"></a>
### `YouTubeMetadata`

**Source:** [apps/scraper/youtube/src/youtube_scraper/parser.py](../apps/scraper/youtube/src/youtube_scraper/parser.py).

| Field | BSON type / embedded shape | Presence / null | Default | Key | Constraints | Description |
| --- | --- | --- | --- | --- | --- | --- |
| `api` | `string` | R | — | — | — | youtube_data_api_v3. |
| `live_broadcast_content` | `string` | R; null allowed | — | — | — | Raw liveBroadcastContent metadata returned by YouTube. |

<a id="implemented-indexes"></a>
## Implemented indexes

Every collection has MongoDB's unique `_id_` index. The following are all additional indexes declared by the checked-in owners. Key order and direction are significant. “Partial” limits the rows participating in uniqueness. TTL indexes schedule asynchronous deletion, not synchronous rejection at expiry.

| Collection | Index name | Ordered keys | Options / predicate | Purpose | Definition |
| --- | --- | --- | --- | --- | --- |
| [item_observations](#item_observations) | `kafka_coordinates` | `kafka.topic:1, kafka.partition:1, kafka.offset:1` | Non-unique | Replay provenance lookup; broker coordinates can repeat after broker rebuild. | [source](../apps/processor/src/trend_processor/storage/mongo.py) |
| [item_observations](#item_observations) | `item_history` | `content_item_id:1, collected_at:1` | Non-unique | Rebuild an item summary/document from accepted history. | [source](../apps/processor/src/trend_processor/storage/mongo.py) |
| [item_observations](#item_observations) | `channel_id_newest` | `source:1, author.external_id:1, collected_at:-1, content_item_id:1, _id:1` | Non-unique | Find the newest posts of a channel for its signature hashtags from the index alone. | [source](../apps/processor/src/trend_processor/storage/mongo.py) |
| [item_observations](#item_observations) | `channel_username_newest` | `source:1, author.username:1, collected_at:-1, content_item_id:1, _id:1` | Non-unique | The same for channels known only by handle. | [source](../apps/processor/src/trend_processor/storage/mongo.py) |
| [item_observations](#item_observations) | `keyword_crawls` | `source:1, discovery.query:1, collected_at:1` | Non-unique | Count query crawl outcomes for keyword expiry/renewal. | [source](../apps/processor/src/trend_processor/storage/mongo.py) |
| [content_items](#content_items) | `uq_source_external_id` | `source:1, external_id:1` | Unique | Enforce stable source item identity. | [source](../apps/processor/src/trend_processor/storage/mongo.py) |
| [content_items](#content_items) | `last_seen_window` | `last_seen_at:1, source:1` | Non-unique | Select item history by last-seen time and source. | [source](../apps/processor/src/trend_processor/storage/mongo.py) |
| [item_documents](#item_documents) | `uq_item_version` | `content_item_id:1, preprocessing_version:1` | Unique | Enforce one document per item/preprocessing version. | [source](../apps/processor/src/trend_processor/storage/mongo.py) |
| [item_documents](#item_documents) | `version_window` | `preprocessing_version:1, published_at:1` | Non-unique | Select one preprocessing version over a publication interval. | [source](../apps/processor/src/trend_processor/storage/mongo.py) |
| [item_documents](#item_documents) | `collected_desc` | `collected_at:-1, _id:1` | Non-unique | Backend document-list pagination order. | [source](../apps/processor/src/trend_processor/storage/mongo.py) |
| [item_comments](#item_comments) | `source_observed_desc` | `source:1, observed_at:-1` | Non-unique | Read recent source comment samples. | [source](../apps/processor/src/trend_processor/storage/mongo.py) |
| [item_comments](#item_comments) | `status_observed_desc` | `status:1, observed_at:-1` | Non-unique | Inspect recent samples by collection outcome. | [source](../apps/processor/src/trend_processor/storage/mongo.py) |
| [run_cluster_maps](#run_cluster_maps) | `run` | `run_id:1` | Unique | Enforce one display artifact per run. | [source](../apps/processor/src/trend_processor/storage/processing.py) |
| [topics](#topics) | `identity_recent` | `identity_key:1, last_seen_at:1` | Non-unique | Load recent compatible matching candidates. | [source](../apps/processor/src/trend_processor/storage/processing.py) |
| [topic_assignments](#topic_assignments) | `run` | `run_id:1` | Non-unique | Rows a run wrote, for running it again. | [source](../apps/processor/src/trend_processor/storage/processing.py) |
| [topic_assignments](#topic_assignments) | `topic_published` | `topic_id:1, published_at:1` | Non-unique | Posts of a topic by day. | [source](../apps/processor/src/trend_processor/storage/processing.py) |
| [topic_assignments](#topic_assignments) | `cluster_topic_run` | `cluster_topic_id:1, cluster_run_id:1` | Non-unique | Posts a topic held through a cluster, for shared-post matching. | [source](../apps/processor/src/trend_processor/storage/processing.py) |
| [topic_assignments](#topic_assignments) | `item_namespace` | `content_item_id:1, namespace:1` | Non-unique | Current topic of a post. | [source](../apps/processor/src/trend_processor/storage/processing.py) |
| [trends](#trends) | `namespace_status` | `namespace:1, status:1` | Non-unique | Open trends of a namespace. | [source](../apps/processor/src/trend_processor/storage/processing.py) |
| [run_documents](#run_documents) | `run_topic` | `run_id:1, topic_id:1` | Non-unique | Posts of a topic in one run. | [source](../apps/processor/src/trend_processor/storage/processing.py) |
| [topic_observations](#topic_observations) | `topic_time` | `topic_id:1, observed_at:1` | Non-unique | Read chronological topic evaluations. | [source](../apps/processor/src/trend_processor/storage/processing.py) |
| [topic_observations](#topic_observations) | `run` | `run_id:1` | Non-unique | Read or replace topic evaluations for one run. | [source](../apps/processor/src/trend_processor/storage/processing.py) |
| [topic_analyses](#topic_analyses) | `topic_time` | `topic_id:1, evaluated_at:1` | Non-unique | Read topic analysis history/container decisions. | [source](../apps/processor/src/trend_processor/storage/processing.py) |
| [topic_analyses](#topic_analyses) | `run` | `run_id:1` | Non-unique | Read topic analyses generated by a run. | [source](../apps/processor/src/trend_processor/storage/processing.py) |
| [topic_checks](#topic_checks) | `run` | `run_id:1` | Non-unique | Checks of one run. | [source](../apps/processor/src/trend_processor/storage/processing.py) |
| [topic_checks](#topic_checks) | `topic_time` | `topic_id:1, evaluated_at:1` | Non-unique | Check history of a topic. | [source](../apps/processor/src/trend_processor/storage/processing.py) |
| [topic_checks](#topic_checks) | `other_topic` | `other_topic_id:1` | Non-unique | The same history from the other side of a pair. | [source](../apps/processor/src/trend_processor/storage/processing.py) |
| [topic_checks](#topic_checks) | `namespace_outcome` | `namespace:1, kind:1, outcome:1` | Non-unique | Pairs already judged different. | [source](../apps/processor/src/trend_processor/storage/processing.py) |
| [trends](#trends) | `topic_status` | `topic_id:1, status:1` | Non-unique | Find an open/closed episode of one topic. | [source](../apps/processor/src/trend_processor/storage/processing.py) |
| [trends](#trends) | `status_updated` | `status:1, updated_at:1` | Non-unique | Find episodes by lifecycle status and age. | [source](../apps/processor/src/trend_processor/storage/processing.py) |
| [run_documents](#run_documents) | `run_excluded` | `run_id:1, excluded_reason:1` | Non-unique | Load eligible/excluded documents within a run. | [source](../apps/processor/src/trend_processor/storage/processing.py) |
| [run_clusters](#run_clusters) | `run_label` | `run_id:1, label:1` | Non-unique; _id provides deterministic pair identity | Load cluster metadata in run/label order. | [source](../apps/processor/src/trend_processor/storage/processing.py) |
| [keyword_proposals](#keyword_proposals) | `query_unique` | `query:1` | Unique | Prevent the same query being proposed twice across all statuses/namespaces. | [source](../apps/processor/src/trend_processor/storage/processing.py) |
| [keyword_proposals](#keyword_proposals) | `status_created` | `status:1, created_at:1` | Non-unique | Pending proposal lists and expiry sweep. | [source](../apps/processor/src/trend_processor/storage/processing.py) |
| [scraper_runs](#scraper_runs) | `uq_run_command` | `command_id:1` | Unique | Idempotent scraper command creation. | [source](../apps/server/internal/scraper/mongo/indexes.go) |
| [scraper_runs](#scraper_runs) | `uq_run_poll` | `scraper_poll_id:1` | Unique; partial scraper_poll_id type string | Bind a worker poll to at most one run. | [source](../apps/server/internal/scraper/mongo/indexes.go) |
| [scraper_runs](#scraper_runs) | `uq_active_run_source` | `source:1` | Unique; partial status in [QUEUED, RUNNING, PAUSE_REQUESTED, PAUSED, RESUME_REQUESTED, CANCEL_REQUESTED] | At most one active run per source. | [source](../apps/server/internal/scraper/mongo/indexes.go) |
| [scraper_runs](#scraper_runs) | `ix_run_source_requested` | `source:1, requested_at:-1, _id:1` | Non-unique | Paginated source run history. | [source](../apps/server/internal/scraper/mongo/indexes.go) |
| [scraper_runs](#scraper_runs) | `uq_run_scheduled_slot` | `source:1, scheduled_for:1` | Unique; partial scheduled_for type date | One scheduled command per source/slot. | [source](../apps/server/internal/scraper/mongo/indexes.go) |
| [scraper_seed_channels](#scraper_seed_channels) | `uq_seed_source_target` | `source:1, target_key:1` | Unique | Prevent duplicate source seed identities. | [source](../apps/server/internal/scraper/mongo/indexes.go) |
| [scraper_keywords](#scraper_keywords) | `uq_keyword_source_query` | `source:1, query:1` | Unique | Prevent duplicate crawler query per source. | [source](../apps/server/internal/scraper/mongo/indexes.go) |
| [pipeline_runs](#pipeline_runs) | `uq_pipeline_command` | `command_id:1` | Unique | Idempotent pipeline command creation. | [source](../apps/server/internal/pipeline/mongo/runs.go) |
| [pipeline_runs](#pipeline_runs) | `uq_active_pipeline` | `lock:1` | Unique; partial status in [QUEUED, RUNNING, PAUSE_REQUESTED, PAUSED, RESUME_REQUESTED, CANCEL_REQUESTED] | One active pipeline command under lock=pipeline. | [source](../apps/server/internal/pipeline/mongo/runs.go) |
| [pipeline_runs](#pipeline_runs) | `ix_pipeline_requested` | `requested_at:-1, _id:1` | Non-unique | Paginated pipeline history. | [source](../apps/server/internal/pipeline/mongo/runs.go) |
| [pipeline_runs](#pipeline_runs) | `ix_pipeline_kind_status` | `kind:1, status:1, finished_at:-1` | Non-unique | Find completed INGEST barrier and runs by kind/status. | [source](../apps/server/internal/pipeline/mongo/runs.go) |
| [pipeline_runs](#pipeline_runs) | `uq_pipeline_scheduled_slot` | `kind:1, scheduled_for:1` | Unique; partial scheduled_for type date | One scheduled pipeline command per kind/slot. | [source](../apps/server/internal/pipeline/mongo/runs.go) |
| [processing_config_history](#processing_config_history) | `revision_desc` | `revision:-1` | Unique | Unique ordered configuration revisions. | [source](../apps/server/internal/pipeline/mongo/config.go) |
| [backtest_series](#backtest_series) | `uq_backtest_name` | `name:1` | Unique | Keep namespace/series names globally unique. | [source](../apps/server/internal/pipeline/mongo/backtests.go) |
| [backtest_series](#backtest_series) | `backtest_status_created` | `status:1, created_at:1` | Non-unique | Reconcile oldest active series. | [source](../apps/server/internal/pipeline/mongo/backtests.go) |
| [kafka_offset_resets](#kafka_offset_resets) | `requested_at_desc` | `requested_at:-1` | Non-unique | Recent explicit offset-reset history. | [source](../apps/server/internal/pipeline/mongo/offset_resets.go) |
| [auth_sessions](#auth_sessions) | `ttl_expires_at` | `expires_at:1` | TTL expireAfterSeconds=0 | Delete expired sessions asynchronously. | [source](../apps/server/internal/auth/store.go) |
| [auth_sessions](#auth_sessions) | `email` | `email:1` | Non-unique | Revoke all sessions of one user. | [source](../apps/server/internal/auth/store.go) |
| [auth_login_states](#auth_login_states) | `ttl_expires_at` | `expires_at:1` | TTL expireAfterSeconds=0 | Delete expired pending login flows asynchronously. | [source](../apps/server/internal/auth/store.go) |
| [backup_runs](#backup_runs) | `one_active` | `lock:1` | Unique; partial lock exists | One active backup/restore job. | [source](../apps/server/internal/backup/store.go) |
| [backup_runs](#backup_runs) | `one_per_slot` | `scheduled_for:1` | Unique; partial scheduled_for exists | One backup command per scheduled slot. | [source](../apps/server/internal/backup/store.go) |
| [backup_runs](#backup_runs) | `newest_first` | `created_at:-1` | Non-unique | Recent backup run history. | [source](../apps/server/internal/backup/store.go) |
| [storage_stats](#storage_stats) | `at` | `at:1` | Non-unique | Storage chart measurements over time. | [source](../apps/server/internal/backup/store.go) |
| [run_logs](#run_logs) | `run_order` | `run_id:1, _id:1` | Non-unique | Ordered log pagination within a run. | [source](../apps/server/internal/runlogs/runlogs.go) |
| [run_logs](#run_logs) | `ttl_at` | `at:1` | TTL expireAfterSeconds=1209600 (14 days) | Bound log retention independently of run history. | [source](../apps/server/internal/runlogs/runlogs.go) |
| [manual_actions](#manual_actions) | `manual_action_subject_at` | `subject_id:1, at:-1` | Non-unique | Recent manual action history for a subject. | [source](../apps/server/internal/analytics/repository.go) |
| [topic_observations](#topic_observations) | `publication_topic_observed_at` | `topic_id:1, observed_at:-1` | Non-unique | Latest topic evaluation used by public publication rules. | [source](../apps/server/internal/publication/store.go) |
| [topics](#topics) | `api_topics_namespace_recent` | `namespace:1, last_seen_at:-1, _id:1` | Non-unique; collation {locale: vi, strength: 2} | Namespace-filtered topic list and pagination. | [source](../apps/server/internal/analytics/repository.go) |
| [trends](#trends) | `api_trends_topic_open` | `topic_id:1, namespace:1, status:1, updated_at:-1, _id:1` | Non-unique; collation {locale: vi, strength: 2} | Latest eligible trend per topic in API lists. | [source](../apps/server/internal/analytics/repository.go) |
| [topic_observations](#topic_observations) | `api_topic_latest` | `topic_id:1, observed_at:-1, _id:-1` | Non-unique; collation {locale: vi, strength: 2} | Deterministic latest topic evaluation. | [source](../apps/server/internal/analytics/repository.go) |

**Only `_id_` declared:** `analytics_resets`, `auth_users`, `backup_settings`, `composed_texts`, `document_embeddings`, `keyword_policy`, `llm_analysis_cache`, `media_ocr`, `notification_settings`, `pipeline_schedule`, `processing_config`, `public_feedback`, `public_site_config`, `public_traffic`, `query_embeddings`, `scraper_configs`. No additional full-text, geospatial, vector-search or TTL indexes are declared for these collections.

## 6. Identity, topic names and historical meaning

### 6.1 Item, document, cluster, topic and trend are different identities

`content_items` identifies a source post. `item_observations` records repeated collection events for that post. `item_documents` is one cleaned preprocessing version, whose text can still be rebuilt under the same version ID. `run_clusters` is valid only within its run. `run_documents.topic_id` says which topic a post had in one run; `topic_assignments` holds only the current topic of each post.

`topics` is one story for its whole life. `subject`, `matter`, the anchor posts, `name` and `domain` are written once. A cluster about another story makes a new topic instead of changing an old one.

`trends` is one hot period of a topic. A topic has at most one open trend; after a trend ends, the next hot period is a new row. No unique index enforces this: DETECT_TRENDS only opens a trend on a topic without an open one, and one run executes at a time.

### 6.2 Names

| Stored field | Writer | Can change? |
| --- | --- | --- |
| `topics.name` | MATCH_TOPICS stores the text of a central post; ANALYZE_TOPICS replaces it once with the written name | No, once `subject` is set |
| `topics.domain` | ANALYZE_TOPICS, once | No |
| `topics.name_override`, `topics.domain_override` | Operator | Yes; they win over the stored value |
| `topics.analysis` | ANALYZE_TOPICS | Yes, when enough posts of the topic changed |

Trends have no name of their own. The API and the public site read name, summary and domain from the topic.

### 6.3 Histories are selected records, not full event sourcing

`topic_observations` has one row per topic and run that has numbers, and always one while a trend is open. `topic_analyses` has a row only for runs that wrote text. Same-run retries replace their own row.

Live analytical records have null/missing namespace; backtests use the series namespace. Keyword proposal identity and `query_unique` are global across namespaces. A namespace is an application filter, not a database partition or authorization boundary.

## 7. Writes, concurrency and recovery

- Single-document writes are atomic. Backend revisions and control/snapshot revisions reject stale updates; active-run partial unique indexes prevent conflicting dispatches. Sealed inputs and run parameter snapshots are reused by retries.
- INGEST seals half-open Kafka ranges `[start_offset, end_offset)`. The completed INGEST run is the persisted barrier; a failed run does not advance it. Kafka and MongoDB do not participate in one distributed transaction.
- Observation `_id = event_id` deduplicates a replay. A newly collected event for the same source item remains another observation. Kafka coordinates are provenance, not a globally unique observation identity: bootstrap explicitly removes the old `uq_kafka_coordinates` unique index and creates non-unique `kafka_coordinates`.
- Derived writes use deterministic IDs and run-scoped replacement/upserts. A worker can fail between collection writes, so a run is not an all-or-nothing transaction across items, memberships, topics, trends and histories.
- Manual subject updates and `manual_actions` insertion are separate writes. The repository writes the subject first; an audit insert failure is returned but cannot roll the prior subject mutation back on a standalone MongoDB deployment. Dismissal additionally updates the topic's temporary trend block.
- Approval/proposal/keyword writes and notification cursors are application workflows; their revisions and idempotent identities are not cross-collection foreign keys. The original source writers remain the authority on retry boundaries.

## 8. Retention, compatibility and verification

Auth session/state expiry uses absolute TTL indexes; deletion is asynchronous, so authorization also checks expiry. `run_logs` expires 14 days after `at`. The server deletes `run_documents`, `run_clusters` and `run_cluster_maps` of live runs 7 days after they finished, except pinned runs and backtest runs. Other collections have no automatic deletion. Keyword/proposal expiry and archive deletion are explicit policy sweeps; analytical selection windows do not delete raw observations.

Backups retain Mongo archives by configured days/weeks. Media cleanup additionally requires its enable switch, age threshold, remote-copy checks and protected-reference checks. Neither analytical `max_item_age_hours` nor Kafka retention is a MongoDB deletion policy. See the [backup runbook](backup-runbook.md). Auth flow values, session digests, recipient destinations and feedback IP hashes are operationally sensitive; schema documentation is not authorization to expose their stored values.

Older documents can omit newer optional fields. Topics and trends of the pipeline before ADR-0056 are converted once with `MIGRATE_TOPIC_MODEL=apply` and marked `archived_model`; `trend_observations` and `trend_analyses` are no longer read or written and can be dropped after a backup. The historical names `processing_runs` and `processor_configs` are not the current orchestration collections.

This reference was checked against BSON-tagged Go persistence types, Python write payloads, raw-event validation and the index builders linked above. Checks cover collection inventory, nested-field references, source links, history-selected keys, duplicate fields and Markdown structure. Runtime schema/index changes still require the owning Docker unit/integration checks against disposable infrastructure; this source review does not prove production data quality or migration success.
