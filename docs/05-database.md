# Persistence model

> Reviewed against v0.9.13 on 2026-12-08. This is the current implementation inventory, replacing the original twelve-collection proposal. No migration, index change or live database inspection is performed by this documentation update.

## 1. Database ownership

MongoDB stores control state, accepted observations and derived analytical state. Scrapers publish Kafka events and never access MongoDB. The Go Backend owns durable runs/configuration; the Python Processor owns step output. S3-compatible storage holds media bytes. Optional Redis contains reconstructible API cache entries, not authoritative records.

Collection fields and indexes evolve with the owning module. The source references below are the implementation definitions; this document does not duplicate every BSON field or pretend that the old logical proposal is the physical schema of a current deployment.

## 2. Logical model

```mermaid
erDiagram
    CONTENT_ITEM ||--o{ ITEM_OBSERVATION : observed
    CONTENT_ITEM ||--o{ ITEM_DOCUMENT : versioned
    ITEM_DOCUMENT ||--o{ DOCUMENT_EMBEDDING : encoded
    PIPELINE_RUN ||--o{ RUN_DOCUMENT : selects
    PIPELINE_RUN ||--o{ RUN_CLUSTER : produces
    TOPIC ||--o{ TOPIC_ASSIGNMENT : continued_by
    TOPIC ||--o{ TOPIC_OBSERVATION : evaluated
    TOPIC ||--o{ TOPIC_ANALYSIS : described
    TOPIC ||--o{ TREND : contains_episode
    TREND ||--o{ TREND_OBSERVATION : followed
    TREND ||--o{ TREND_ANALYSIS : described
```

These are application relationships, not MongoDB foreign keys. A cluster is run-scoped; a topic is continued identity; a trend is an episode. Split/join lineage and absorbed topics make the real matching history richer than a single diagram edge.

## 3. Current collection groups

| Group | Collections | Main writer / definition |
| --- | --- | --- |
| Scraper control | `scraper_configs`, `scraper_seed_channels`, `scraper_keywords`, `scraper_runs` | [Backend scraper repositories](../apps/server/internal/scraper/mongo) |
| Pipeline control | `pipeline_runs`, `processing_config`, `processing_config_history`, `pipeline_schedule`, `backtest_series` | [Backend pipeline repositories](../apps/server/internal/pipeline/mongo) |
| Development reset history | `analytics_resets`, `kafka_offset_resets` | Backend pipeline development/admin tools; execution restrictions are in the service layer |
| Accepted source data | `content_items`, `item_observations`, `item_comments`, `item_documents` | [Processor storage/index builder](../apps/processor/src/trend_processor/storage/mongo.py) |
| Enrichment and composition | `media_ocr`, `document_embeddings`, `query_embeddings`, `composed_texts`, `llm_analysis_cache` | [Processor storage](../apps/processor/src/trend_processor/storage) |
| Per-run analytical artifacts | `run_documents`, `run_clusters`, `run_cluster_maps`, `topic_assignments` | [Processing storage](../apps/processor/src/trend_processor/storage/processing.py) |
| Topics and trends | `topics`, `topic_observations`, `topic_analyses`, `trends`, `trend_observations`, `trend_analyses` | Processor steps; Backend handles supported manual edits |
| Keyword discovery | `keyword_proposals`, `keyword_policy` and scraper keywords | Processor proposal generation plus [Backend proposal module](../apps/server/internal/proposal) |
| Human decisions / publication | `manual_actions`, `public_site_config`, supported edits on analytical entities | [Publication store](../apps/server/internal/publication/store.go) and analytics services |
| Authentication | `auth_users`, `auth_sessions`, `auth_login_states` | [Auth store](../apps/server/internal/auth/store.go) |
| Backup and operations | `backup_settings`, `backup_runs`, `notification_settings`, `run_logs` | Backend backup/notification/log modules; worker log adapters |

`processing_runs` and `processor_configs` in the original design are historical names. Current orchestration uses `pipeline_runs` and `processing_config`; the current worker does not execute the old collection contract. This document is an inventory, not a declaration that every optional feature already has data in a particular installation.

## 4. Stable identities and indexes

- Items have stable `(source, external_id)` identity and deterministic IDs. Observations retain source-event identity and Kafka topic/partition/offset provenance.
- Unique Kafka coordinates protect repeated ingestion. A fresh source observation of the same item remains a distinct observation.
- Documents are unique per item/preprocessing version. Embeddings also depend on encoder/text identity; changing text must not reuse an incompatible vector.
- Pipeline runs persist immutable input and parameter snapshots with step attempts and revisions. Active-run locks are protected by partial unique indexes.
- Topic/trend observations and analyses preserve run identity. Historical views must not silently substitute a current title or manual edit for missing old metadata.
- Source/target uniqueness, revision checks and lifecycle states live in the owning Backend repositories and services.

Use the index builders from the deployed code version. Bootstrap may reject incompatible old indexes rather than silently replacing them. A docs cleanup does not authorize dropping indexes or deleting duplicate records.

## 5. Persistence and recovery rules

The Backend persists command intent before private dispatch and reconciles snapshots into durable run state. The worker's in-memory job state is not the pipeline history. An identical resend and a new retry attempt are distinct operations.

Accepted observations remain available when analytical selection excludes an item. Junk flags, source capping, query relevance and analytical age windows do not delete raw records. Rebuilding derived documents from stored observations is separate from replaying Kafka.

The pipeline tracks sealed half-open ranges rather than a consumer-group commit. A failed INGEST does not advance the completed-run offset barrier. Cross-service writes are not one distributed transaction; deterministic IDs, idempotent writes and existing run guards provide recovery at their defined boundaries.

## 6. Retention, media and secrets

Local raw-topic retention defaults to 14 days in [the Kafka initializer](../deploy/compose.dev.yaml); a remote broker can differ. Database retention, auth/log TTL indexes and media cleanup have their own rules. Analytical `max_item_age` is not a deletion policy.

Media metadata stores object references and collection/enrichment outcomes. Backup cleanup can remove eligible local objects only under its own verified-copy/protection rules; MongoDB raw history is a separate concern. See [backup and restore](backup-runbook.md).

Auth/session and backup credentials have explicit operational storage. They are not raw source events or browser-visible configuration. Ignore rules do not remove older Git history.

## 7. API read indexes and reconstructible cache

The v0.9.12 list APIs use database filtering, sorting and pagination. Corresponding Backend repository indexes support those access patterns. Redis cache-aside and invalidation are described by [ADR-0051](adr/0051-redis-api-cache-aside.md); cached responses can be discarded and rebuilt from MongoDB.

## 8. Verification

Run the owning module's Docker unit/integration checks against disposable infrastructure when changing a schema or index. Source review verifies definitions, not migration success or live data consistency. Quality evaluation uses [the ground-truth tooling](../experiments/ground-truth/README.md); execution flow is in [the pipeline guide](pipeline-walkthrough.md).
