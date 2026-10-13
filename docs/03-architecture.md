# System Architecture Document (SAD)

> Vietnamese Social Media Trend Detection and Analysis System  
> Status: In review · 2026-10-13  
> Inputs: [BRD](01-brd.md), [SRS](02-srs.md), [API](04-api.md), [database design](05-database.md), and [constitution](constitution.md)

This document records the system shape, ownership, critical failure rules, and deployment assumptions. API payloads, collection fields, indexes, and implementation tasks live in their linked contracts. The numbered sections retain the references used by the database design and task checklist.

## 1. Architecture Drivers & Constraints

| Driver | Design response | Verification target |
| :--- | :--- | :--- |
| Source isolation | Four separately restartable Go workers publish through Kafka; a source outage does not stop its peers or historical queries. | Kill one worker while the other three and API remain available. |
| Durable, repeatable processing | Seven-day Kafka retention; bounded batches; MongoDB commit precedes manual offset commit. | Crash and replay a sealed batch without duplicate posts or timeline points. |
| Vietnamese trend quality | ViSoBERT embeddings, UMAP reduction, HDBSCAN noise handling, and LLM synthesis of cluster exemplars. | Evaluate against labeled Vietnamese data; do not assume quality from model choice. |
| Responsiveness | Separate read-oriented Go API and static dashboard from batch processing. | SRS: 100 concurrent filtered GETs, P99 <100 ms and CPU <40%; stress: 200 RPS, P95 <50 ms/P99 <100 ms. |
| Bounded local operation | Single Linux host, Docker Compose, private backend network, optional local LLM. | Measure 1,000–3,000-record batch <60 s, 5,000 records ≤180 s, and peak resource use. |
| Self-hosted control | Local core pipeline; BYOK or local LLM; secrets injected at deployment. | Run core ingestion and clustering without a mandatory cloud subscription. |

Design assumptions and limits:

- Workload: 2,000–5,000 posts/day, a 500 posts/minute ingestion peak, and a 15–30 minute processing cadence.
- Host budget: 8–16 vCPU and 32 GiB RAM.
- These are design targets, not measured results. The single-host deployment provides no broker, database, or host failover.
- The 99.5% monthly API availability and under-five-minute process restart targets need runtime validation.

## 2. Technology Stack & Rationale

| Role | Choice and reason | Cost or constraint | Decision |
| :--- | :--- | :--- | :--- |
| Ingestion and serving | Go for concurrent source I/O and a small serving process; Gin confines HTTP binding to handlers. | Source parsers need explicit schema handling; API targets need load tests. | [ADR-0001](adr/0001-monorepo-architecture-and-component-decoupling.md), [ADR-0005](adr/0005-golang-gin-api-backend.md) |
| Event buffer | Kafka in single-node KRaft mode separates source schedules from batch processing and retains replayable records for seven days. | Broker memory, disk, and offset operations. | [ADR-0002](adr/0002-apache-kafka-message-broker.md) |
| AI processor | Python with PySpark for cleaning; ViSoBERT 768d → UMAP 5d → HDBSCAN for unknown topic counts and noise label `-1`. | JVM/model memory and empirical tuning. | [ADR-0003](adr/0003-visobert-and-hdbscan-for-topic-clustering.md) |
| Trend synthesis | A local or BYOK LLM processes bounded cluster exemplars and returns validated structured results; heuristic fallback handles provider failure. | Cost, timeout, and schema validation. | SRS and API contracts |
| Persistence | MongoDB handles heterogeneous source metadata and bounded trend histories; a single-node replica set supports batch transactions. | BSON/index overhead and single-host failure risk. | [ADR-0004](adr/0004-mongodb-persistence-engine.md) |
| Dashboard | React/TypeScript built by Vite and served as static assets. | Initial client bundle and API dependency. | [ADR-0006](adr/0006-react-vite-web-dashboard.md) |

Technology versions are pinned after dependency review. The named products express approved architecture choices; performance and memory figures must be benchmarked on the selected runtime.

### 2.2 Kafka event boundary

Event boundaries:

- Workers publish normalized events to `raw-threads`, `raw-tiktok`, `raw-youtube`, and `raw-news`.
- They publish confirmed poll outcomes, including failures and empty polls, to private `source-health`.
- A dedicated Processor consumer idempotently writes each health observation to `system_metrics` by UUIDv7 event ID, then commits that topic's offset.
- Before the first observation, the API reports `UNKNOWN` and omits `last_success_at`. An absence of posts is not a health signal.
- The SRS and database design own event fields and retention details.

### 2.7 Trend synthesis boundary

Trend synthesis follows these boundaries:

- Send representative posts and cluster aggregates to the configured LLM, not every raw post.
- Validate the structured response and persist canonical `topic`, `summary`, `content_type`, uppercase `risk_level`, and audience-specific `recommendations` through the database contract.
- Use the documented heuristic fallback after provider failure. Credentials never enter Kafka, MongoDB, or logs.

### 2.8 Persistence boundary

Persistent ownership by collection:

- `raw_posts`: normalized source records and optional stable `trend_id`.
- `trend_clusters`: stable trends and bounded history.
- `pipeline_runs`: authoritative jobs and the sealed `input_offsets` Kafka manifest.
- `system_configs`: sanitized settings.
- `system_metrics`: source and batch observations.

The [database design](05-database.md) owns fields, validators, indexes, and retention.

## 3. Architecture Style & Boundary Rules

### 3.1 Style

One polyglot repository contains four independent Go scraper modules, each deployed as its own container, one batch Processor, a public Go API, and a static dashboard:

- Kafka is the only source-to-Processor transport; workers do not write MongoDB.
- The API uses private authenticated HTTP to trigger and inspect Processor jobs.
- The dashboard calls the public API only.

This split follows [ADR-0001](adr/0001-monorepo-architecture-and-component-decoupling.md).

### 3.2 Dependency direction

- Each Go scraper module: its source adapter → its polling service → its acknowledged Kafka publisher. Source-specific parsing and dependencies stay inside that module; Kafka event contracts stay aligned with the SRS.
- Python Processor: Kafka/control adapters → batch services → repository and LLM/model ports. Business stages do not depend on FastAPI request objects.
- Go API: Gin router/handler → framework-independent service → MongoDB repository or private Processor client. `*gin.Context` stays in handlers; read and admin paths use separate permissions.
- Dashboard: feature components → typed API client. It has no direct broker, database, or Processor access.

Use interfaces at external boundaries and a composition root for wiring. Avoid extra layers where they add no behavior. The [API contract](04-api.md) owns HTTP semantics, including errors and job state; this document owns service boundaries.

### 3.4 Project structure

The repository currently has Compose, Dockerfiles, and environment templates; most source files below are the approved target described by [tasks](06-tasks.md), not a claim that they already exist. Existing Dockerfile stubs are still under `apps/ingestion/{threads,tiktok,youtube,news}/`; move each into its own module under `apps/scraper/` during implementation.

```text
thesis/
├── apps/
│   ├── scraper/                   # Four independent Go modules and containers
│   │   ├── threads/
│   │   │   ├── go.mod              # Threads module dependencies
│   │   │   ├── Dockerfile          # Threads image
│   │   │   ├── cmd/worker/main.go  # Threads entry point
│   │   │   └── internal/
│   │   │       ├── config/         # Threads settings and targets
│   │   │       ├── model/          # Threads post and health types
│   │   │       ├── dto/            # Kafka event envelope
│   │   │       ├── adapter/        # Threads client and parsing
│   │   │       ├── service/        # Threads polling and limits
│   │   │       ├── repository/     # Acknowledged Kafka publishing
│   │   │       └── logger/         # Structured logs
│   │   ├── tiktok/
│   │   │   ├── go.mod              # TikTok module dependencies
│   │   │   ├── Dockerfile          # TikTok image
│   │   │   ├── cmd/worker/main.go  # TikTok entry point
│   │   │   └── internal/
│   │   │       ├── config/         # TikTok settings and targets
│   │   │       ├── model/          # TikTok post and health types
│   │   │       ├── dto/            # Kafka event envelope
│   │   │       ├── adapter/        # TikTok client and parsing
│   │   │       ├── service/        # TikTok polling and limits
│   │   │       ├── repository/     # Acknowledged Kafka publishing
│   │   │       └── logger/         # Structured logs
│   │   ├── youtube/
│   │   │   ├── go.mod              # YouTube module dependencies
│   │   │   ├── Dockerfile          # YouTube image
│   │   │   ├── cmd/worker/main.go  # YouTube entry point
│   │   │   └── internal/
│   │   │       ├── config/         # YouTube settings and targets
│   │   │       ├── model/          # YouTube post and health types
│   │   │       ├── dto/            # Kafka event envelope
│   │   │       ├── adapter/        # YouTube client and parsing
│   │   │       ├── service/        # YouTube polling and limits
│   │   │       ├── repository/     # Acknowledged Kafka publishing
│   │   │       └── logger/         # Structured logs
│   │   └── news/
│   │       ├── go.mod              # RSS module dependencies
│   │       ├── Dockerfile          # RSS image
│   │       ├── cmd/worker/main.go  # RSS entry point
│   │       └── internal/
│   │           ├── config/         # RSS settings and feeds
│   │           ├── model/          # RSS post and health types
│   │           ├── dto/            # Kafka event envelope
│   │           ├── adapter/        # RSS client and parsing
│   │           ├── service/        # RSS polling and limits
│   │           ├── repository/     # Acknowledged Kafka publishing
│   │           └── logger/         # Structured logs
│   ├── processor/
│   │   ├── src/
│   │   │   ├── model/              # Trends and sealed batch manifest
│   │   │   ├── dto/                # Kafka, LLM, private IPC payloads
│   │   │   ├── repository/         # Processor-owned MongoDB writes
│   │   │   ├── service/            # Clean, embed, cluster, match, synthesize
│   │   │   ├── api/                # Private authenticated job control
│   │   │   └── logger/             # Structured logs
│   │   └── tests/
│   ├── server/
│   │   ├── cmd/server/main.go      # API composition root
│   │   └── internal/
│   │       ├── config/             # Validated settings
│   │       ├── model/              # Domain data
│   │       ├── dto/                # Public request/response types
│   │       ├── repository/         # Read models and config writes
│   │       ├── infra/              # Private Processor client
│   │       ├── service/            # Query and control workflows
│   │       ├── handler/            # Gin binding and HTTP errors
│   │       ├── router/             # Route registration
│   │       ├── middleware/         # Auth, limits, correlation
│   │       └── logger/             # Structured request logs
│   └── dashboard/src/
│       ├── types/                  # API contracts
│       ├── api/                    # Typed HTTP client
│       ├── features/               # Trends, charts, job control
│       └── observability/          # Sanitized client logging
├── deploy/
│   ├── docker-compose.yml          # Single-host topology
│   ├── kafka/                      # Idempotent topic bootstrap
│   ├── migrations/                 # MongoDB validators and indexes
│   ├── seeds/                      # Validated external config seed
│   ├── perf/                       # Workload evidence
│   └── runbooks/                   # Backup and replay procedures
└── docs/                           # Requirements and design contracts
```

## 4. Structural Views (C4)

### 4.1 System context

```mermaid
flowchart LR
    Analyst[Researcher / analyst] -->|Uses| System[Trend analysis system]
    Admin[Operator] -->|Configures and monitors| System
    Sources[Public Threads / TikTok / YouTube / RSS sources] -->|Public content| System
    System -->|Optional structured synthesis| LLM[Local or BYOK LLM provider]
```

The system targets selected public sources rather than an Internet-wide crawl. External providers and source sites may throttle or change independently.

### 4.2 Containers

```mermaid
flowchart LR
    Threads[Public Threads] --> ST[Threads scraper container]
    TikTok[Public TikTok] --> SK[TikTok scraper container]
    YouTube[Public YouTube] --> SY[YouTube scraper container]
    RSS[Public RSS] --> SN[RSS scraper container]
    ST -->|raw-threads and source-health| K[(Kafka)]
    SK -->|raw-tiktok and source-health| K
    SY -->|raw-youtube and source-health| K
    SN -->|raw-news and source-health| K
    K --> P[Python Processor + private control API]
    P -->|Owned writes| M[(MongoDB)]
    P -->|Optional synthesis| L[LLM]
    U[Analyst / operator] --> D[React static dashboard]
    D -->|HTTPS| A[Go Gin API]
    A -->|Queries and config writes| M
    A -->|Authenticated private job commands| P
```

Each scraper has its own container and restart lifecycle. A scraper crash or rate limit does not stop the other three containers; Kafka buffers their acknowledged events for the Processor. Kafka and MongoDB are shared stateful dependencies, so their failure can affect all scrapers. The Processor control endpoint is private; only the API and dashboard are exposed through the chosen ingress.

### 4.4 Component and data ownership

| Collection | Sole writer | Readers | Boundary |
| :--- | :--- | :--- | :--- |
| `raw_posts` | Processor | API | Idempotent source identity; optional stable trend reference. |
| `trend_clusters` | Processor | API | Stable trend ID and bounded history. |
| `pipeline_runs` | Processor | API | Sealed offsets, job lifecycle, and compare-and-set recovery. |
| `system_metrics` | Processor | API | Idempotent health and batch observations. |
| `system_configs` | API | Processor | Validated administrative configuration. |

The API does not write Processor-owned collections. The Processor does not expose its private control endpoint publicly. These rules prevent ambiguous writes without introducing separate databases.

## 5. Critical Data & Interaction Flows

### 5.1 Scraping to persisted trend

1. Each scraper container polls only its configured public source with source-specific rate limits, normalizes the result, publishes to its `raw-*` topic with broker acknowledgment, and reports a poll outcome to `source-health`.
2. Every 15–30 minutes, the Processor seals a bounded Kafka offset manifest and derives a deterministic `batch_id`. PySpark cleans and deduplicates posts; ViSoBERT embeds text; UMAP projects to five dimensions; HDBSCAN finds clusters and labels noise `-1`.
3. The Processor matches clusters to trends from the previous 48 hours, calculates scores/lifecycle, synthesizes structured analysis or a fallback, and writes posts, trends, history, batch metrics, and completed run in one MongoDB transaction.
4. Only after the durable database acknowledgment does the Processor commit Kafka offsets. The API then serves read models to the dashboard.

Lifecycle states are `EMERGING`, `SPIKING`, `PEAKED`, `DECAYING`, and `ARCHIVED`.

- SRS Section 9.1 still tracks the unresolved Emerging threshold versus default cluster size; this document does not choose a new rule.
- Exact scoring, identity, fields, and response shapes remain in SRS, API, and database design.

### 5.2 Job and failure flow

Job and failure flow:

1. The dashboard sends an authenticated request to the Go API.
2. The API checks authorization and forwards job control over private authenticated HTTP to the Processor.
3. The Processor creates the authoritative `pipeline_runs` record and reports progress. The API reads it for polling or streaming per [API Section 5](04-api.md).

Failure behavior:

- If MongoDB is unavailable, reads return the documented `503` and uncommitted batches remain replayable.
- If an LLM fails, validated fallback analysis allows the batch to complete.
- A source failure affects only its worker and observed health state.

## 6. Capacity, Deployment & Verification

### 6.1 Workload and sizing

At 5,000 posts/day and a 30-minute interval, the average window contains about 104 posts. The 1,000–3,000 and 5,000-record batches are deliberate benchmarks. A batch has record, time, and memory limits; excess input remains on Kafka for a later batch.

### 6.3 Kafka capacity

Kafka sizing and limits:

- Seven days at 2,000–5,000 posts/day and 2.5–8 KiB/message yields roughly 53–420 MiB of retained payload after a 1.5 overhead factor.
- Reserve at least 1 GiB of broker disk initially. Replace the estimate with observed message and segment sizes.
- The single broker has no disk-loss guarantee; alert before lag exceeds the replay window.
- `raw-*` and `source-health` remain private.

### 6.4 MongoDB capacity

MongoDB sizing and limits:

- At 5,000 posts/day for 365 days, raw posts can reach 1.825 million before deduplication.
- A 2–5 KiB logical post plus structured trend growth reaches about 10.5 GiB at the high end before indexes, journal, and free space.
- Reserve at least 20 GiB provisionally. Measure BSON/index size, TTL lag, and query plans before deployment.
- Media binaries remain outside MongoDB. [DB Section 6.3](05-database.md) owns retention details.

### 6.5 Host envelope

| Component | Initial limit/budget |
| :--- | :--- |
| Four Go workers | 64 MiB each; target <30 MiB steady RSS |
| Kafka | 1 GiB memory |
| MongoDB | 2–4 GiB memory |
| Processor, PySpark, model | 8–16 GiB memory |
| Go API | 256 MiB limit; validate the SRS latency targets |
| Dashboard server | 128 MiB limit |
| Optional local LLM | Up to 6 GiB RAM or GPU allocation |

Leave at least 25% host memory headroom. CPU-only inference remains supported with a smaller batch. These are starting allocations, not measured footprints.

### 6.6 Scale triggers

Investigate these scale triggers:

- Two consecutive 5,000-record batches over 180 seconds.
- Processor memory over 80% of its limit.
- Lag over two batch windows for three cycles.
- API P99 over 100 ms for ten minutes at 200 RPS.
- Storage over 85%; 95% is an emergency threshold.

Tune batches, indexes, and host resources first. More worker partitions or multi-host broker/database replication require a measured need and a new decision.

### 6.7 Validation plan

Validate in Docker:

- One-worker failure isolation, source-health idempotence, broker outage/backlog, sealed-batch replay, database rollback, and API/Processor isolation.
- 1,000–3,000 and 5,000-item batches, plus the 100-concurrent and 200-RPS API profiles.
- Record input, host, model mode, elapsed time, peak RSS, consumer lag, BSON/index sizes, and query plans.

No target above is treated as achieved until measured.

## 7. Reliability, Security & Recovery

### 7.3 Offset and transaction barrier

Processing is at least once:

- Producer success requires broker acknowledgment; the Processor disables automatic offset commits.
- The Processor commits a sealed batch's offsets only after one MongoDB transaction durably writes posts, trends, bounded `(trend_id, batch_id)` history points, batch metrics, and `COMPLETED` run state.
- Source post upserts use `(source, external_id)`. A crash before offset commit replays the same manifest and converges on the same records.
- [DB Section 4](05-database.md) specifies the exact write concern and schema.

Permanent failure recovery:

1. After transaction abort, the Processor records sanitized `FAILED` metadata in a separate compare-and-set.
2. The operator pauses the consumer, preserves the manifest and offsets, checks backup/current offsets, and repairs the fault.
3. A deployment-only audited compare-and-set reopens the *same* run and `batch_id`. A manifest or offset mismatch stops recovery.

There is no public retry endpoint or approved dead-letter/skip policy. Offsets stay uncommitted until a successful replay.

### 7.4 Protection and observability

Protection and observability:

- Workers use independent token buckets, bounded concurrency, and backoff after `429`, timeouts, or transient errors.
- The API applies its own authentication, request limits, and input validation.
- Structured logs include source, request/job/batch ID, and Kafka partition/offset where relevant; redact credentials and sensitive payloads.
- Monitor source outcomes, publish failures, lag, batch stages, MongoDB transaction errors, API latency, disk pressure, and container restarts.
- Metrics/traces are optional instrumentation choices; operational signals are still required for validation.

### 7.7 Failure boundary

Failure boundary:

- Compose restart policies and readiness checks recover process crashes while the host and volumes remain intact; they do not create high availability.
- Kafka log loss, MongoDB volume loss, or host failure requires external recovery.
- Back up MongoDB outside its primary volume and validate restore into an isolated instance. Kafka's seven-day buffer is not a database backup.
- Report RPO/RTO only from measured backup and restore drills.

### 7.9 Security boundary

Security boundary:

- Only the dashboard and selected API ingress publish host ports.
- Kafka `9092`, MongoDB `27017`, Processor control `8000`, and optional local LLM `11434` stay on the private Docker network.
- The API authenticates the Processor control channel.
- Deployment secrets are injected at runtime and excluded from committed files, client bundles, event bodies, database records, and logs.
- Untrusted source content is normalized before analysis or display.

## 8. Deployment & Operations

The thesis deployment is one Linux host running Docker Compose:

1. Start Kafka and the single-node MongoDB replica set; create topics and indexes idempotently.
2. After readiness checks, start Processor, API, dashboard, and four independent source workers.
3. Keep broker logs and database data on persistent volumes; the model cache is rebuildable.
4. On normal shutdown, preserve volumes and leave in-flight uncommitted offsets for replay.

Check the actual Compose implementation against this target before claiming deployment readiness.

Operational rules:

- Use separate development, benchmark, and thesis configurations only where fixtures, persistence, or external providers differ.
- Isolate benchmark volumes and record image/configuration revisions.
- Roll out stateless services first; stop the Processor at a batch boundary.
- Change the broker/database only with a tested backup and restore plan. A single-host recreate may cause a brief outage.

The planned operator commands, run from `deploy/` after implementation, are `docker compose up -d --build`, `docker compose ps`, `docker compose logs --tail=200`, and `docker compose down` without `--volumes`. This document edit does not start any service.

## 9. ADR Index & Complexity Decisions

| ADR | Accepted choice | Reason to retain complexity |
| :--- | :--- | :--- |
| [ADR-0001](adr/0001-monorepo-architecture-and-component-decoupling.md) | Polyglot monorepo with isolated services | One repository keeps contracts aligned while workers fail independently. |
| [ADR-0002](adr/0002-apache-kafka-message-broker.md) | Kafka KRaft | Durable seven-day replay and independent source/batch cadence. |
| [ADR-0003](adr/0003-visobert-and-hdbscan-for-topic-clustering.md) | ViSoBERT + UMAP + HDBSCAN | Vietnamese social text, unknown cluster count, and explicit noise handling; benchmark quality. |
| [ADR-0004](adr/0004-mongodb-persistence-engine.md) | MongoDB | Heterogeneous source metadata and transactional batch persistence. |
| [ADR-0005](adr/0005-golang-gin-api-backend.md) | Go + Gin | Familiar request binding at the public boundary; validate latency. |
| [ADR-0006](adr/0006-react-vite-web-dashboard.md) | React + Vite SPA | Static deployment for an internal analytical console without SEO. |

Other packages and abstractions require a concrete implementation need and dependency review under the [constitution](constitution.md). This index is the architecture's complexity record; each ADR holds the considered alternatives, consequences, and re-evaluation trigger.
