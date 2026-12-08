# System Architecture Document (SAD)

> Vietnamese Social Media Trend Detection and Analysis System  
> Status: In review · 2026-11-01
> Inputs: [BRD](01-brd.md), [SRS](02-srs.md), [API](04-api.md), [database design](05-database.md), and [constitution](constitution.md)

This document records the system shape, ownership, critical failure rules, and deployment assumptions. API payloads, collection fields, indexes, and implementation tasks live in their linked contracts. The numbered sections retain the references used by the database design and task checklist.

## 1. Architecture Drivers & Constraints

| Driver | Design response | Verification target |
| :--- | :--- | :--- |
| Source isolation | Four separately restartable Python scraper services publish through Kafka; a source outage does not stop its peers or historical queries. | Stop one scraper while the other three remain available. |
| Durable, repeatable processing | Seven-day Kafka retention; bounded batches; MongoDB commit precedes manual offset commit. | Crash and replay a sealed batch without duplicate posts or timeline points. |
| Vietnamese trend quality | Semantic clustering identifies topics; temporal evidence, collection coverage, and independent spread determine whether a topic becomes a trend. The embedding and clustering stack requires evaluation. | Evaluate topic and trend decisions against collected Vietnamese data. |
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
| Ingestion | Four Python/FastAPI scraper services with one bounded poll worker each, a shared event contract, and acknowledged Kafka publishing. | Browser runtimes and source-specific dependencies need separate memory measurements. | [ADR-0007](adr/0007-python-scraper-runtime-and-private-poll-control.md) |
| Serving | Implemented Go/Gin scraper control, source summaries, manual dispatch, and run history. | Scheduling, authentication, and analytical APIs remain pending; performance targets need load tests. | [ADR-0005](adr/0005-golang-gin-api-backend.md) |
| Event buffer | Kafka in single-node KRaft mode separates source schedules from batch processing and retains replayable records for seven days. | Broker memory, disk, and offset operations. | [ADR-0002](adr/0002-apache-kafka-message-broker.md) |
| AI processor | Planned Python pipeline; ViSoBERT, UMAP, and HDBSCAN remain an evaluation baseline for semantic topics. Trend confirmation follows comparable observations, not clustering alone. | Processor is not implemented; model quality and resource cost need empirical validation. | [ADR-0003](adr/0003-visobert-and-hdbscan-for-topic-clustering.md) |
| Trend synthesis | A local or BYOK LLM processes bounded cluster exemplars and returns validated structured results; heuristic fallback handles provider failure. | Cost, timeout, and schema validation. | SRS and API contracts |
| Persistence | MongoDB uses 12 aggregate-oriented collections; bounded values are embedded and unbounded histories remain separate. A single-node replica set supports cross-collection transactions. | BSON/index overhead, application-managed references, and single-host failure risk. | [ADR-0008](adr/0008-mongodb-aggregate-persistence-model.md) |
| Dashboard | React/TypeScript built by Vite and served as static assets. | Initial client bundle and API dependency. | [ADR-0006](adr/0006-react-vite-web-dashboard.md) |

Technology versions are pinned after dependency review. The named products express approved architecture choices; performance and memory figures must be benchmarked on the selected runtime.

### 2.2 Kafka event boundary

Event boundaries:

- Workers publish normalized events to `raw-threads`, `raw-tiktok`, `raw-youtube`, and `raw-news`.
- They publish confirmed poll outcomes, including failures and empty polls, to private `source-health`.
- `source-health` remains an operational stream outside the approved twelve-collection MongoDB model.
- Before the first observation, the API reports `UNKNOWN` and omits `last_success_at`. An absence of posts is not a health signal.
- The SRS and database design own event fields and retention details.

Image archival uses an S3-compatible object store: MinIO with a separate persistent volume and localhost-only Console locally, and AWS S3 through endpoint/region/bucket/addressing configuration and the SDK credential chain. Social scrapers share a bounded image archive module; raw v2 events carry ordered references and per-image outcomes, never image bytes. Legacy v1 events remain readable. Backend stores live and terminal archival counters without receiving image binaries. [ADR-0010](adr/0010-minio-local-image-storage.md) supersedes ADR-0009's local SeaweedFS choice while retaining its S3/media boundary; existing bucket/key references are preserved during migration.

### 2.7 Trend synthesis boundary

Trend synthesis follows these boundaries:

- Send representative posts and cluster aggregates to the configured LLM, not every raw post.
- Validate the structured response and persist canonical `topic`, `summary`, `content_type`, uppercase `risk_level`, and audience-specific `recommendations` through the database contract.
- Use the documented heuristic fallback after provider failure. Credentials never enter Kafka, MongoDB, or logs.

### 2.8 Persistence boundary

Persistent ownership by collection:

- Backend owns `scraper_configs`, `scraper_seed_channels`, `scraper_keywords`, `scraper_runs`, and editable `processor_configs`.
- Backend creates `processing_runs`; Processor records execution status, offsets, step attempts, counts, warnings, and errors.
- Processor owns `content_items`, `item_observations`, `topics`, `topic_observations`, `trends`, and `trend_observations`.

The [database design](05-database.md) owns fields, validators, indexes, and retention.

## 3. Architecture Style & Boundary Rules

### 3.1 Style

One polyglot repository contains four implemented Python scraper services, the Go scraper-control backend, and a React/Vite dashboard. The batch Processor remains planned. Dashboard analytical views and Processor controls use explicitly labelled synthetic data until their backend contracts are implemented:

- Kafka is the only source-to-Processor transport; workers do not write MongoDB.
- The backend owns scraper schedules and long-lived poll records. It sends idempotent `POST /internal/polls` commands, inspects `GET /internal/polls/{poll_id}`, and treats a lost in-memory scraper poll as unknown until reconciled. The scraper's `202` response confirms receipt only. See [scraper architecture](scraper-architecture.md).
- The planned Processor integration uses private HTTP; its execution and authentication contracts are not implemented yet.
- The dashboard calls only the public Go API for live data. Its separate demo provider stores synthetic records in browser local storage; an API failure never activates that provider automatically.
- User/Admin are two workspaces in one internal application. Login and authorization remain pending. Scraper configuration, targets, manual runs, history, and source summaries are live; scheduling is not implemented.

The independent service split follows [ADR-0001](adr/0001-monorepo-architecture-and-component-decoupling.md); [ADR-0007](adr/0007-python-scraper-runtime-and-private-poll-control.md) records the implemented Python runtime and private poll boundary.

### 3.2 Dependency direction

- Each Python scraper: source adapter → polling service → shared acknowledged Kafka publisher. FastAPI routes and the bounded worker are shared through `scraper_shared`; source-specific parsing stays inside its scraper.
- Python Processor: Kafka/control adapters → batch services → repository and LLM/model ports. Business stages do not depend on FastAPI request objects.
- Go API: Gin router/handler → framework-independent service → scraper HTTP client or MongoDB repository. `*gin.Context` stays in handlers. Processor integration and permissions are planned.
- Dashboard: feature components → typed API client. It has no direct broker, database, or Processor access.

### 3.4 Project structure

The four scraper services, shared contracts, Go control server, and dashboard are implemented. Processor runtime is not implemented. The dashboard has one React/TypeScript build, feature modules, a typed live scraper client, isolated demo providers, and route-level chunks; its Docker runtime is a non-root Nginx static server with a same-origin API proxy.

```text
thesis/
├── apps/
│   ├── scraper/
│   │   ├── shared/src/scraper_shared/   # Kafka batches, image/S3 adapters, validation, logging, private poll API
│   │   ├── threads/src/threads_scraper/ # Browser collector, service, FastAPI app
│   │   ├── tiktok/src/tiktok_scraper/   # Browser response collector, FastAPI app
│   │   ├── youtube/src/youtube_scraper/ # API collector, service, FastAPI app
│   │   └── news/src/news_scraper/       # RSS collector, service, FastAPI app
│   ├── server/                          # Go scraper-control API and run tracker
│   ├── processor/                       # Python pipeline planned; Dockerfile scaffold
│   └── dashboard/                       # React/Vite User/Admin SPA; analytical demo
├── packages/contracts/src/trend_contracts/ # Shared raw event types
├── deploy/docker-compose.yml           # Infrastructure, scrapers, dashboard profile
└── docs/                               # Requirements, contracts, architecture, ADRs
```

Each scraper has an `api/app.py` entry point, source-specific collection modules, a Dockerfile, and tests. The Go backend owns control configuration, manual dispatch, persistent run tracking, and public scraper HTTP. The planned Processor owns accepted item history, processing execution state, Topic output, and Trend output. The [API contract](04-api.md) currently governs scraper management; analytical and Processor endpoints remain deferred. Dashboard delivery boundaries and run commands are documented in `apps/dashboard/README.md`.


### 3.5 API read caching

[ADR-0051](adr/0051-redis-api-cache-aside.md) selects private Redis cache-aside for backend API results, coordinated with React Query in the browser. Services own cache policy and post-commit invalidation; controllers retain request/auth boundaries and repositories retain MongoDB access. Lists query only page-visible summaries; detail loads by ID. Finite TTLs, generation-fenced fills, process-local miss coalescing and bounded DB fallback cover the initial single-backend deployment. The API stores reconstructible data in database 2 of the existing Coolify Redis resource over the shared infra network, under thesis:api:v1 keys; it does not own that resource's persistence or global eviction policy. The production app stack starts no Redis service. Only compose.dev.yaml provides a disposable local cache. Processor/scraper/LLM/OCR/embedding caches are unchanged.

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
    ST -->|Image bytes via S3| O[(S3 image archive / local MinIO)]
    SK -->|Image bytes via S3| O
    SY -->|Image bytes via S3| O
    K --> P[Python Processor + private control API]
    P -->|Owned writes| M[(MongoDB)]
    P -->|Optional synthesis| L[LLM]
    U[Analyst / operator] --> D[React static dashboard]
    D -->|HTTPS| A[Go Gin API]
    A -->|Private poll commands and status| ST
    A -->|Private poll commands and status| SK
    A -->|Private poll commands and status| SY
    A -->|Private poll commands and status| SN
    A -->|Queries and config writes| M
    A -->|Cache-aside API data| R[(Existing Coolify Redis)]
    A -->|Authenticated private job commands| P
```

Each scraper has its own container and restart lifecycle. A scraper crash or rate limit does not stop the other three containers; Kafka buffers their acknowledged events for the Processor. Kafka and MongoDB are shared stateful dependencies, so their failure can affect all scrapers. The Processor control endpoint is private; only the API and dashboard are exposed through the chosen ingress.

### 4.4 Component and data ownership

| Collection | Sole writer | Readers | Boundary |
| :--- | :--- | :--- | :--- |
| Scraper control collections | Backend | Backend; Dashboard through Backend API | Scraper configuration, targets, keywords, and aggregate run history. |
| `processor_configs` | Backend | Backend, Processor | Versioned and validated Processor configuration. |
| `processing_runs` | Backend creates requests; Processor writes execution fields | Backend, Processor | Sealed offsets, step attempts, lifecycle, and recovery state. |
| Content and item observation collections | Processor | Backend | Stable source identity and repeated accepted observations. |
| Topic and Trend collections | Processor | Backend | Current analytical entities and append-only observations. |

The API does not write Processor-owned collections. The Processor does not expose its private control endpoint publicly. These rules prevent ambiguous writes without introducing separate databases.

## 5. Critical Data & Interaction Flows

### 5.1 Scraping to persisted trend

1. Each scraper container polls only its configured public source with source-specific rate limits, normalizes the result, publishes to its `raw-*` topic with broker acknowledgment, and reports a poll outcome to `source-health`.
2. In the planned Processor, a bounded Kafka offset manifest identifies replayable input. Text cleaning and semantic clustering produce topics; the embedding/clustering baseline in ADR-0003 requires evaluation.
3. The planned Processor evaluates topics across comparable observations with coverage and independent-source evidence. It may confirm a trend, keep an insufficient-data result, or update an active trend. A renewed surge after an ended trend receives a new trend ID linked to the same topic. It persists the resulting evidence and analysis before committing offsets.
4. Only after the durable database acknowledgment does the Processor commit Kafka offsets. The API then serves read models to the dashboard.

Topic evaluation states are `INSUFFICIENT_DATA`, `LOW_POTENTIAL`, `STABLE_TOPIC`, and `POTENTIAL_TOPIC`; trend states are `CANDIDATE`, `RISING`, `PEAKED`, `FALLING`, `ENDED`, `DISMISSED`, and `ARCHIVED`. The experimental score and evidence rules are in [trend.md](trend.md); thresholds remain uncalibrated. Processor persistence and the public trend contract require a later implementation pass.

### 5.2 Job and failure flow

Job and failure flow:

1. The dashboard sends an authenticated request to the Go API.
2. The API checks authorization and forwards job control over private authenticated HTTP to the Processor.
3. The Processor claims the requested `processing_runs` record and reports progress. The API reads it for polling or streaming per [API Section 5](04-api.md).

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
- Media binaries remain outside MongoDB. The [database design](05-database.md) owns retention details.

### 6.5 Host envelope

| Component | Initial limit/budget |
| :--- | :--- |
| Four Python scrapers | Measure each container during representative polls; the old Go-worker memory target does not apply. |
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
- The Processor commits sealed offsets only after MongoDB durably writes the records required by the completed step, including accepted item observations, Topic or Trend outputs, and the corresponding `processing_runs` state.
- Source post upserts use `(source, external_id)`. A crash before offset commit replays the same manifest and converges on the same records.
- The [MongoDB references and integrity rules](05-database.md#33-references-and-integrity) specify the transaction and replay boundaries.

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

- Only the dashboard, selected API ingress, and explicitly localhost-bound development/admin tools publish host ports. Local MinIO S3 and Console bind to `127.0.0.1:9000` and `127.0.0.1:9001`.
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

The implemented `dashboard` Compose profile starts index bootstrap, the scraper-control server, and non-root Nginx serving the SPA with a same-origin API proxy. From the repository root, run `docker compose --env-file deploy/.env -f deploy/docker-compose.yml --profile dashboard up --build -d` after supplying valid server MongoDB credentials and provisioning source configs. Scraper services are started separately. Standalone demo mode needs no backend; commands and verification evidence are in `apps/dashboard/README.md`. Processor deployment remains planned. Preserve volumes on shutdown.

## 9. ADR Index & Complexity Decisions

| ADR | Accepted choice | Reason to retain complexity |
| :--- | :--- | :--- |
| [ADR-0001](adr/0001-monorepo-architecture-and-component-decoupling.md) | Polyglot monorepo with isolated services; its Go scraper-runtime clause is revised by ADR-0007 | One repository keeps contracts aligned while workers fail independently. |
| [ADR-0002](adr/0002-apache-kafka-message-broker.md) | Kafka KRaft | Durable seven-day replay and independent source/batch cadence. |
| [ADR-0003](adr/0003-visobert-and-hdbscan-for-topic-clustering.md) | ViSoBERT + UMAP + HDBSCAN | Vietnamese social text, unknown cluster count, and explicit noise handling; benchmark quality. |
| [ADR-0004](adr/0004-mongodb-persistence-engine.md) | Original five-collection MongoDB model | Superseded by ADR-0008. |
| [ADR-0005](adr/0005-golang-gin-api-backend.md) | Go + Gin | Familiar request binding at the public boundary; validate latency. |
| [ADR-0006](adr/0006-react-vite-web-dashboard.md) | React + Vite SPA | Static deployment for an internal analytical console without SEO. |
| [ADR-0007](adr/0007-python-scraper-runtime-and-private-poll-control.md) | Implemented Python scraper runtime; planned Go backend poll control | Records the runtime and command boundary that replaced ADR-0001's Go scraper assumption. |
| [ADR-0008](adr/0008-mongodb-aggregate-persistence-model.md) | MongoDB aggregate model with 12 collections | Aligns physical storage with the approved 17-entity logical model. |
| [ADR-0009](adr/0009-s3-image-archive.md) | Original S3 image archive with local SeaweedFS | Superseded by ADR-0010; S3/media boundaries retained. |
| [ADR-0010](adr/0010-minio-local-image-storage.md) | Local MinIO image archive and Console | Accepted; operator preference, preserved bucket/key references, separate persistent volume, and unchanged S3 adapter. |
| [ADR-0051](adr/0051-redis-api-cache-aside.md) | Accepted: Redis API cache-aside, post-commit invalidation and TTL | Shared API read results, bounded staleness and unchanged internal worker caches. |

Other packages and abstractions require a concrete implementation need and dependency review under the [constitution](constitution.md). This index is the architecture's complexity record; each ADR holds the considered alternatives, consequences, and re-evaluation trigger.


### Điều khiển execution scraper — 2026-11-09

Backend lưu ý định pause/resume/cancel trên run bằng CAS rồi giao qua private HTTP; shared runtime thực hiện cooperative control trên thread sở hữu collector/browser. Run pause giữ lượt source và RAM, ngân sách timeout loại thời gian đã pause. Resume chỉ hỗ trợ khi process scraper còn sống; backend restart retry được lệnh, scraper restart làm run mất execution trở thành UNKNOWN. Không thêm service, dependency hoặc thay đổi raw event schema. Xem [scraper-run-control.md](scraper-run-control.md) về state machine, index migration và giới hạn acknowledgment.
