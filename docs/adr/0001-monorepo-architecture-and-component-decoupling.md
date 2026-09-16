# ADR-0001: Monorepo Architecture and Component Decoupling

## Status

Accepted

## Context

The thesis project develops an automated system to ingest, process, detect, and analyze online trends across multiple Vietnamese social media platforms (Facebook, Threads, TikTok, YouTube, News). 

In the initial proof-of-concept repository (`legacy/social-trend-detector`), all platform scrapers were colocated and executed inside a single monolithic producer process. This design introduced several architectural limitations:
- **Single Point of Failure (SPOF)**: Rate-limiting, layout updates, or unhandled exceptions on one platform scraper blocked or halted the entire ingestion process.
- **Cadence Mismatches**: Different platforms operate on distinct scraping frequencies (e.g., RSS news feeds every 15 minutes, TikTok every 30 minutes, YouTube every 2 hours). Orchestrating disparate schedules in a single process increased logic complexity.
- **Polyglot Inefficiency**: Scraping I/O, AI processing (PySpark/HDBSCAN), API serving, and dashboard visualization require distinct language ecosystems and runtimes.

We need an architectural layout that provides modularity, clean component boundaries, fault isolation, and independent deployment while remaining practical to maintain for a single engineer.

## Decision Drivers

* **Fault Isolation**: Failure or blockage of any individual scraper must not cascade to other scrapers or to the core processing pipeline.
* **Polyglot Alignment**: Leverage Golang for I/O concurrency and API latency; Python for distributed processing and AI models; TypeScript for modern UI presentation.
* **Independent Configuration**: Each sub-application must manage its own environment configuration (`.env`) and container definitions without cross-service pollution.
* **Simplicity and Maintainability (KISS)**: Avoid over-engineering across multiple git repositories while avoiding a monolithic single-process anti-pattern.
* **Commercialization Readiness**: Support both self-hosted community usage and seamless transition into a cloud-hosted Micro-SaaS.

## Considered Options

### Option 1: Polyglot Monorepo with Decoupled Services (`apps/`) and Asynchronous Message Bus (Kafka)
- Organize all components under `apps/` with clear responsibility domains:
  - `apps/ingestion/`: Independent workers for each platform pushing raw JSON messages to dedicated Kafka topics.
  - `apps/processor/`: PySpark, SentenceTransformers embedding, HDBSCAN clustering, and LLM analysis batch pipeline.
  - `apps/server/`: High-performance Go RESTful API querying structured trend data from MongoDB.
  - `apps/dashboard/`: Next.js / TypeScript dashboard frontend.
- Infrastructure and local orchestration managed in `deploy/`.
- **Pros**: Clear boundaries, isolated failure domains, independent environment configs, unified code management and versioning.
- **Cons**: Requires local Docker Compose coordination across multiple service definitions.

### Option 2: Monolithic Producer-Consumer Architecture (Legacy)
- Single orchestrator running all scrapers sequentially or in threads within a single Python codebase.
- **Pros**: Minimal repository layout complexity initially.
- **Cons**: High blast radius upon scraper failures, language lock-in, poor resource utilization for network I/O.

### Option 3: Multi-Repository Architecture
- Separate Git repositories for each scraper, the AI pipeline, backend, and dashboard.
- **Pros**: Hard isolation between codebases.
- **Cons**: High administrative overhead, difficult synchronization of shared schemas, excessive tooling requirements for a single developer.

## Decision Outcome

Chosen **Option 1: Polyglot Monorepo with Decoupled Services (`apps/`)**.

### Consequences

#### Positive
- Individual scrapers can fail, restart, or update without interrupting other ingestion workers or downstream processing.
- Each application encapsulates its own dependencies, Dockerfiles, and `.env.example` configurations.
- Clear data flow: `Ingestion Workers -> Kafka -> Processor (AI Pipeline) -> MongoDB -> Go Server -> Next.js Dashboard`.
- Shared data models and Kafka transport contracts are versioned alongside the services consuming them.

#### Negative / Mitigation
- Multiple Docker containers must be coordinated locally.
  - *Mitigation*: Provide centralized Compose profiles in `deploy/` for infrastructure (`deploy/docker-compose.yml`) alongside service-specific compose overrides.
