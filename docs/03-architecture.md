# System architecture

> Implementation reference: v0.9.13, reviewed on 2026-12-08. This revision documents existing code; it introduces no new architecture decision. Runtime health, capacity and model quality require separate verification.

## 1. Architecture drivers and boundaries

The system collects Vietnamese online content, discovers semantic topics and evaluates temporal attention before presenting a topic as a trend. Collection, processing and serving have separate execution lifecycles. Kafka carries raw source events; MongoDB stores control state, accepted observations and analytical results.

The core is a polyglot monorepo: five Python scraper services, one Python Processor, a modular Go Backend, a React admin web and an Astro public web. Source-specific failures and optional AI services must not be confused with zero activity.

## 2. Technology and responsibilities

| Component | Implemented responsibility | Constraint |
| --- | --- | --- |
| Python scrapers | Threads, TikTok, YouTube, News and Facebook collection; private poll API; acknowledged Kafka publication | Browser sessions, source access and quotas can interrupt collection |
| Kafka | Five raw topics plus source-health events | Retention bounds replay; it is not permanent storage |
| Python Processor | Spark ingestion/document building; embedding, relevance, clustering, matching, analysis and lifecycle steps | A worker accepts one active job; provider and cluster resources vary by deployment |
| Go/Gin Backend | Admin/public APIs, auth, schedules, run tracking, configuration, analytics, publication and backup control | Durable control state is in MongoDB; private HTTP acceptance is not job completion |
| MongoDB | Control state, observations, documents, topics, trends and operational history | Collection/index definitions are owned by their implementation modules |
| S3-compatible storage | Archived media and references used by OCR | Media availability and DB metadata have distinct lifecycles |
| React/Vite admin web | Collection, pipeline and analytical operations; SSE change notifications | Authenticated permissions are enforced by the Backend |
| Astro user web | Server-rendered Trend Gi public pages from the publication API | Only eligible published content is exposed |
| Backup worker | MongoDB/media backup and restore with Google Drive through rclone | Separate credentials, storage and explicit restore controls |
| Optional Redis | Reconstructible cache of selected API reads | Failures fall back to MongoDB; Redis is not analytical truth |

The compose processing defaults select `valley_carve`, shared-item topic matching, source-share capping and lifecycle v2. HDBSCAN and legacy lifecycle settings remain available for configured runs and replay. A schema fallback is not necessarily the active deployment default: use the run's stored parameter snapshot.

## 3. System views

### 3.1 Context

```mermaid
flowchart LR
    Operator[Operator] --> Admin[Admin web]
    Reader[Public reader] --> Public[Public web]
    Sources[Threads / TikTok / YouTube / News / Facebook] --> System[Trend detection system]
    Admin --> System
    Public --> System
    System --> AI[Configured embedding / OCR / LLM providers]
    System --> Drive[Google Drive backup storage]
```

### 3.2 Containers and dependency direction

```mermaid
flowchart LR
    Admin[React admin web] -->|REST| API[Go Backend]
    API -->|SSE notices| Admin
    Public[Astro public web] -->|Publication reads / feedback / traffic| API
    API -->|Private HTTP jobs and polls| Processor[Python Processor]
    API -->|Private HTTP| Scrapers[Five Python scrapers]
    API --> Backup[Backup worker]
    Scrapers --> Kafka[(Kafka)]
    Kafka --> Processor
    Scrapers --> Media[(S3 / MinIO)]
    Processor --> Media
    API --> DB[(MongoDB)]
    Processor --> DB
    API --> Cache[(Optional Redis)]
    Backup --> DB
    Backup --> Media
    Backup --> Drive[Google Drive]
```

The Backend alone owns scraper/pipeline command records and schedules. Scrapers never write MongoDB. The Processor executes one attempt of one step and writes its output collections; it does not schedule the next step. The Backend reconciles worker snapshots and advances durable run state. The web applications never connect directly to Kafka, MongoDB or private workers.

### 3.4 Project structure and code map

| Path | Responsibility |
| --- | --- |
| `apps/server/cmd/server`, `cmd/bootstrap`, `cmd/backup` | Backend process, index bootstrap and backup worker entrypoints |
| `apps/server/internal/app` | Composition root and resource lifetime |
| `apps/server/internal/scraper` | Source configuration, targets, polls, schedules and progress reconciliation |
| `apps/server/internal/pipeline` | Pipeline definitions, parameter snapshots, attempts, backtests and schedule |
| `apps/server/internal/analytics`, `internal/publication` | Internal analytical reads and curated public publication |
| `apps/server/internal/auth`, `internal/events`, `internal/apicache` | Access control, SSE and optional cache |
| `apps/server/internal/backup`, `internal/backupworker` | Backup control and execution |
| `apps/processor/src/trend_processor/worker` | In-memory job manager, private API and validation |
| `apps/processor/src/trend_processor/steps` | Step orchestration and persistence boundaries |
| `apps/processor/src/trend_processor/preprocessing`, `processing` | Document rules and analytical algorithms |
| `apps/processor/src/trend_processor/storage` | MongoDB/Kafka adapters and indexes |
| `apps/scraper/shared`, `apps/scraper/{source}` | Shared publication/control and source-specific adapters |
| `apps/admin-web`, `apps/user-web` | Separate admin SPA and public SSR site |
| `packages/contracts`, `packages/modal-apps` | Shared event/model catalogs and GPU deploy scripts |
| `deploy`, `experiments`, `docs` | Deployment, research/evaluation and documentation |

Handler/service/storage boundaries stay inside each component. The Go Backend is a modular monolith, not a separate service for every domain module. Detailed collection behavior stays in [scraping](scraping.md) and [sources](sources.md); the full step sequence is in [the pipeline guide](pipeline-walkthrough.md).

### 3.5 API read caching

[ADR-0051](adr/0051-redis-api-cache-aside.md) defines Redis cache-aside for selected API reads. Post-commit changes invalidate affected entries and notify clients; TTL bounds stale cached data. Cache unavailability must not become authoritative missing analytical data. It is separate from embedding and LLM result caches inside the Processor.

## 4. Persistence ownership

Backend modules own source configuration, schedules, `pipeline_runs`, auth, publication settings, keyword proposals, backup state and operational history. Processor modules own accepted raw observations, item summaries, versioned documents, embeddings, selected run documents, clusters, topic assignments, analytical entities and observations.

The original twelve-collection model is historical, not an exhaustive inventory of the current schema. See [database design](05-database.md) for the implementation inventory and links to index builders. Media bytes are stored separately from MongoDB references.

## 5. Critical interaction flows

### 5.1 Scraping to persisted trend

A scheduled/manual scrape publishes raw observations to Kafka. A Backend-owned INGEST run seals retained offsets and evaluation time, stores valid observations, optionally extracts OCR and builds documents. Processing freezes an eligible population, embeds and filters it, clusters documents, matches stable topics, performs configured LLM analysis, evaluates trends and analyzes trend episodes. The public site reads only the publication API; it does not expose the whole internal analytics dataset.

### 5.2 Job and failure flow

The Backend persists an attempt before `POST /internal/jobs`. An identical resend uses the same job identity; a retry after failure is a new attempt over sealed input. Pause is a Backend step-boundary operation; worker cancel is cooperative. A lost worker job is recorded as unknown, not successful. Replayed writes need their existing deterministic identities and guards; Spark task retries alone do not provide cross-service exactly-once execution.

## 6. Deployment and verification

[Compose](../deploy/compose.yaml) describes app services and versioned processing settings. [The build overlay](../deploy/compose.override.yaml) describes image builds; [the local overlay](../deploy/compose.dev.yaml) adds infrastructure and tools. Use [the deployment guide](../deploy/README.md) for exact profiles and setup. Deployment environment values and live MongoDB configuration are not inspected by this documentation review.

Spark ingestion supports local and cluster execution. The implemented distributed `valley_carve` path is selected by worker engine settings, Spark master and workload size; it is not evidence that every step runs distributed or that a particular deployment is faster. See [ADR-0050](adr/0050-spark-distributed-valley-carve-clustering.md).

Latency, batch-time, memory and quality numbers in the SRS are targets unless a named experiment or verification record reports a measurement. A readiness response or successful build does not prove an end-to-end crawl or analytical result.

## 7. Reliability, security and recovery

### 7.3 Offset barrier

This is a bounded batch pipeline, not a continuously running Structured Streaming consumer. Kafka offsets are sealed and recorded in `pipeline_runs`; the Backend advances ingestion from completed runs. No consumer-group commit is the source of pipeline progress. Retention can expire unread offsets; backlog reporting distinguishes retained pending events from expired events. MongoDB writes and Kafka publication do not share a distributed transaction.

### 7.4 Protection and observability

Admin routes use OIDC/session or configured token access. Read/write permission rules are implemented in [auth middleware](../apps/server/internal/auth/middleware.go); selected analytical reads are public by policy. Session writes check origin. The separate `/api/public/v1` API serves publication reads and bounded feedback/traffic submissions; it does not expose admin mutations. Private worker APIs are deployment-internal boundaries.

Structured logs, run counters, attempts and source-health observations support diagnosis. Do not publish browser profiles, provider keys or backup credentials. Existing observability is documented here; no additional metrics/tracing stack is introduced.

### 7.7 Failure boundary

A source outage does not erase stored results. Missing enrichment, insufficient baseline coverage and unobserved metrics stay explicit. Single-host operation does not supply broker/database/host failover. Backup and restore are separate from Kafka retention and from analytical eligibility windows.

### 7.9 Security boundary

The public web uses publication-specific reads. Admin access, worker networks, S3 credentials and backup access have separate scopes. Development authentication modes are explicit configuration, not a production authorization guarantee.

## 8. Operations

See [backup and restore](backup-runbook.md), [data processing rules](trend-processing.md), and [deployment](../deploy/README.md). Start only the services needed for an operation. Restore drills use isolated infrastructure; a docs cleanup does not run a restore, migration, crawl or deployment.

## 9. Architecture decisions

The [ADR directory](adr/README.md) records accepted, superseded and historical decisions without renumbering them. In particular, ADR-0007 replaces the Go scraper assumption; ADR-0011 establishes Backend orchestration; ADR-0042/0048/0050 cover graph clustering; ADR-0046 separates public publication; ADR-0051 adds reconstructible API caching. Earlier ADR text describes its decision date, not necessarily the latest running configuration.
