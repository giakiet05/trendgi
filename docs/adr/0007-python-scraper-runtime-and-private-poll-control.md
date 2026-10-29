# ADR-0007: Python scraper runtime and private poll control

> Status: Implemented for scraper runtime; backend integration planned · Date: 2026-10-27 · Governing SAD: [Sections 2, 3, 4, and 5](../03-architecture.md)
> Revises the scraper-runtime portion of [ADR-0001](0001-monorepo-architecture-and-component-decoupling.md); the monorepo and four independent service boundaries remain.

## Context

ADR-0001 selected four Go scraper modules. The implemented collectors instead use Python because browser automation, source parsing, and the shared event contract are already built and tested there. The Go backend has not yet been implemented. It needs a command boundary that keeps long source collection out of synchronous requests.

## Decision

Keep four independently deployable Python scraper services under `apps/scraper/`. Each exposes the shared private FastAPI contract: `POST /internal/polls` accepts an idempotent UUIDv7 `command_id` and optional configured target names; `GET /internal/polls/{poll_id}` returns the current snapshot. A bounded background worker executes the poll and publishes raw events and a confirmed outcome to Kafka. `202 Accepted` records receipt, not collection success.

The planned Go backend owns schedules, durable command history, and dashboard-facing status. It calls scraper APIs over the private network and reconciles missing in-memory poll snapshots as unknown after scraper restart. Scrapers do not receive schedule, list, cancellation, or public dashboard responsibilities in the current contract.

## Consequences

- The implemented runtime differs from ADR-0001's Go module choice; source isolation and Kafka boundaries remain.
- Browser and API scraper memory must be measured separately; the earlier 30 MiB Go-worker target is not evidence for Python workers.
- Poll state and idempotency are held in scraper memory with bounded retention. Backend persistence and recovery policy must account for `404 POLL_NOT_FOUND`.
- Private network placement exists in Compose; service-to-service authentication is not yet implemented.

## Validation and Re-evaluation

The repository contains four FastAPI apps using `scraper_shared.api`, source-specific services, and separate Compose services. Backend command dispatch, durable status, and authentication remain unverified until implemented. Reconsider the boundary if real poll durations, memory use, or restart recovery make the current private HTTP contract unsuitable.
