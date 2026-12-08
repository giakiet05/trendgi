# Project Constitution: Vietnamese Social Media Trend Detection and Analysis System

> Status: Approved  
> Ratified: 2026-10-08  
> Updated: 2026-10-13  
> Custodian: Quách Gia Kiệt

## 1. Project Profile

| Concern | Decision |
| :--- | :--- |
| Purpose | Build a self-hosted system that collects selected public Vietnamese social content and detects, analyzes, and presents trends. |
| Type | Graduation thesis; deployable ingestion workers, processor, API, and dashboard. |
| Runtime and architecture | Go, Python, and TypeScript in the approved monorepo; exact components and versions live in [SAD](03-architecture.md) and [ADRs](adr). |
| Environment | Docker Compose is the authoritative integration and service runtime. |
| Dependencies | Go modules, Python project metadata, and the dashboard package manifest; install only reviewed packages. |
| Verification | Run relevant project test, build, and lint commands inside Docker once the corresponding service exists; record actual commands and results with each work package. |
| Governance | [Pipeline](00-pipeline.md); Quách Gia Kiệt approves design changes. |

## 2. Engineering Principles

### Article 1: Simplicity and Dependencies

- Choose the simplest implementation that meets the approved requirements. Use existing dependencies and standard libraries first.
- Before installing a package, document its benefit, standard-library alternative, maintenance and security cost, and obtain the approval required by workspace rules.
- Introduce patterns or abstractions when they solve a real boundary, duplication, or testability problem. Consequential decisions belong in an ADR; routine details do not.

### Article 2: Testing and Evidence

- Add unit tests for new logic and meaningful integration tests for behavior crossing components or persistence boundaries. Cover failure paths and concurrency where relevant.
- Run applicable tests, build, lint, and Go race checks in Docker. Record observed results; do not mark an implementation task complete from design approval alone.
- Apply the work package's acceptance criteria and tasks (local reference: `docs/plans/06-tasks.md`) completion rules. Record justified verification exceptions explicitly.

### Article 3: Errors and Observability

- Handle, wrap, translate, or propagate errors with context. Never silently discard an error or expose secrets in logs or client responses.
- Public API failures follow the `success: false` envelope and stable codes in the [API contract](04-api.md).
- Services emit structured, contextual logs to the runtime log stream. Correlate requests and pipeline runs when identifiers exist; keep secrets and sensitive payloads out of logs.
- Add metrics and tracing only for a defined operational or diagnostic need.

### Article 4: Contracts and Boundaries

- Follow the approved [BRD](01-brd.md), [SRS](02-srs.md), [SAD](03-architecture.md), [API](04-api.md), [database design](05-database.md), and governing ADRs. Resolve material conflicts before implementation.
- Keep transport contracts, business rules, persistence models, and external integrations separated where mixing them would leak fields or complicate tests.
- Record consequential or hard-to-reverse design changes in `docs/adr/`; keep detailed component paths and technology choices in the SAD and ADRs.

### Article 5: Configuration and Security

- Externalize deployment-varying settings and secrets. Parse configuration into typed values at startup, validate required values, and fail with a safe, actionable error.
- Keep sanitized `.env.example` files current. Ignore real environment files; never commit, print, or read actual secrets without explicit authorization for the exact file.
- Validate untrusted input at system boundaries and give each service only the data and permissions it needs. Keep server secrets out of the browser bundle.

### Article 6: Code and Change Discipline

- Use English for source identifiers, technical comments, logs, and commits; localize user-facing text where the product requires it. Academic submissions follow the applicable Vietnamese university format.
- Document public APIs with language-standard comments and explain non-obvious reasoning. Keep edits scoped and preserve unrelated behavior.
- Use project-compatible, supported language features. Commit with a one-line Conventional Commit when asked to commit; keep emoji out of source and commits.

## 3. Twelve-Factor App Profile

These rules apply to the deployable services. The dashboard is a built static client, so server process rules apply to its serving container, not browser code.

| Factor | Project rule | Applies |
| :--- | :--- | :---: |
| Codebase | Build all service images from this version-controlled monorepo. | Yes |
| Dependencies | Declare each service's dependencies in its manifest; install them into its image. | Yes |
| Config | Supply deployment-varying settings and secrets at runtime; validate them at startup. | Yes |
| Backing services | Configure Kafka, MongoDB, and external providers as replaceable endpoints. | Yes |
| Build, release, run | Build images, provide release configuration, then run containers as separate steps. | Yes |
| Processes | Keep service processes replaceable; persist durable state in Kafka or MongoDB, not local process memory. | Yes |
| Port binding | Bind the API and internal control endpoint to configured ports; worker processes need no inbound port. | Yes |
| Concurrency | Scale or isolate work with the process types and batch boundaries documented in the SAD. | Yes |
| Disposability | Handle shutdown signals, release connections, and resume safely from durable offsets or persisted state. | Yes |
| Dev/prod parity | Use the same images and dependency versions across Docker test and deployment environments where practical. | Yes |
| Logs | Write structured events to stdout/stderr; let Docker or the host route and retain them. | Yes |
| Admin processes | Run schema/index bootstrap and maintenance as idempotent one-off processes using release configuration. | Yes |

## 4. Project-Specific Rules

| Rule | Reason | Verification |
| :--- | :--- | :--- |
| Source ingestion publishes through Kafka; the processor owns durable post, trend, run, and metric writes, while the API owns configuration writes. | Isolates source failures and keeps data ownership explicit. | Compare service code and integration tests with SAD and database design. |
| A pipeline batch must be replayable without duplicate durable effects. | Kafka delivery and worker restarts can repeat work. | Test the batch identity, transaction, offset barrier, and replay rules in the database design. |
| BYOK provider credentials stay outside persisted trend data and the browser bundle. | Protects user keys while allowing self-hosted operation. | Inspect configuration flow, API validation, logs, and built client assets. |

## 5. Exceptions and Amendments

An explicit user decision can amend these rules for a concrete case. Record changes that affect future work in the pipeline and update downstream artifacts that actually depend on them.

| ID | Date | Change | Reason | Approved by |
| :--- | :--- | :--- | :--- | :--- |
| CONST-001 | 2026-10-08 | Initial engineering baseline. | Establish project-wide governance. | Quách Gia Kiệt |
| AMD-001 | 2026-10-10 | Canonical numbered BRD/SRS and database-owned physical schema. | Keep requirements and data ownership unambiguous. | Quách Gia Kiệt |
| AMD-002 | 2026-10-13 | Condense principles, move detailed architecture to SAD/ADRs, align API errors with the approved envelope, and state service-specific Twelve-Factor rules. | Match the concise documentation suite and current contracts. | Quách Gia Kiệt |
