# ADR-0001: Polyglot monorepo with isolated services

> Status: Accepted · Date: 2026-10-13 (concise revision) · Governing SAD: [Sections 3–4](../03-architecture.md)

## Context

Four source collectors have different schedules and failure modes. A previous shared producer let one broken scraper affect the others. The project also needs Go for I/O and serving, Python for AI processing, and TypeScript for the dashboard, maintained by one engineer.

## Decision Drivers

Independent source failure and deployment, clear runtime ownership, shared contract versioning, and manageable local operations.

## Considered Options

| Option | Advantage | Cost |
| :--- | :--- | :--- |
| Polyglot monorepo with separate services | Isolates workers and keeps contracts together. | Several containers and runtimes. |
| Single producer/consumer process | Simplest startup. | Shared failure domain and mixed schedules. |
| Separate repositories | Strong code separation. | Contract synchronization and release overhead. |

## Decision

Use one repository with these boundaries:

- Put four independent Go modules under `apps/scraper/{threads,tiktok,youtube,news}`; each owns its entry point, internal packages, dependencies, and Dockerfile. Keep `apps/processor`, `apps/server`, `apps/dashboard`, and `deploy` separate. Move the current `apps/ingestion` Dockerfile stubs into the corresponding modules during implementation.
- Run Threads, TikTok, YouTube, and RSS scrapers in four separate containers with independent restart lifecycles.
- Carry source events to the Processor through Kafka. The API owns public HTTP; the dashboard calls only the API.

This provides source isolation and aligned contracts at the cost of coordinating multiple containers.

## Consequences

- Each scraper can build, restart, or release separately; source-specific dependencies and failures stay local.
- The Processor and API retain clear data ownership.
- Compose startup, health checks, and integration tests are necessary.
- This decision does not imply multi-host microservices or infrastructure high availability.

## Validation and Re-evaluation

Stop one worker and verify its siblings, Kafka, and API continue; verify shared event contracts in Docker. Revisit the repository split only if independent teams or release schedules make shared versioning a burden.
