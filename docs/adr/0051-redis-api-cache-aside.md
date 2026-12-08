# ADR-0051: Redis cache-aside for backend API reads

> Status: Accepted<br>
> Date: 2026-12-08<br>
> Governing SAD section: [API read caching](../03-architecture.md#35-api-read-caching)

## Context

The analytics snapshot performs detail and evidence reads even for list navigation. Production clients cancel after 15 seconds. Pagination and list/detail separation are required independently of caching. The user explicitly selected Redis, cache-aside, invalidate-on-write and finite fallback TTLs for backend API and frontend only; worker, scraper, OCR, embedding and LLM caches remain outside this change.

## Decision Drivers

- Reuse expensive API reads across browsers and allow shared invalidation.
- Keep MongoDB authoritative; a successful database write must not be reported as absent because Redis failed.
- Bound cache memory, loader concurrency, staleness and failure latency.

## Considered Options

### Process-local caching

Simple, without a network dependency, but each backend instance has an independent copy and cache lifetime follows application restarts. Existing publication and document-summary RAM caches do not share invalidation.

### Shared Redis cache-aside

Shares reconstructible results and generation tokens, accepting another service, serialization and a non-atomic DB/cache write boundary. Selected explicitly by the user.

## Decision

**Chosen option:** service-owned Redis cache-aside with invalidation after committed writes and finite TTLs.

> In the context of API reads shared by browsers, facing repeated expensive queries and inconsistent local caches, we decided for Redis cache-aside, to reduce repeated database work and coordinate invalidation, accepting bounded staleness and Redis operational cost, because shared reconstructible data needs a common lifecycle without changing database or worker ownership.

Services depend on the cache manager and persistence interfaces. Controllers retain auth, validation and response envelopes; repositories query MongoDB. Misses lazily fill Redis. A shared opaque generation fences stale fills after invalidation. Versioned entries expire naturally. Production connects to the existing Coolify Redis resource over the infra network, using database 2 and the thesis:api:v1 key namespace. Its authentication, persistence and global memory policy remain owned by that resource; the application does not reconfigure or flush it. Local development alone runs a disposable Redis with a 128 MiB maxmemory/allkeys-lru policy. Invalidation initially changes one API-wide generation: deliberately coarse and correct for cross-domain dependencies, with the cost of unrelated misses.

React Query owns browser caching; mutations cancel obsolete reads, patch known results and invalidate dependent queries. Existing SSE change notices trigger revalidation, and reconnect triggers resync. Redis expiry is not a claim that browser data has just been observed at its HTTP receipt time.

No write-behind, refresh-ahead, stale-while-revalidate, additional Go memory tier or distributed loader locks in the initial single-backend topology. Miss coalescing is process-local and DB loaders have a global concurrency bound.

## Consequences

- Positive: cached data can be rebuilt, list and detail keys remain independent, and generation changes cover related public/admin views.
- Negative: a Redis outage falls back to bounded DB work; invalidation failure can leave other processes stale until TTL. The current single-process instance also bypasses cached reads for the maximum policy TTL after an invalidation failure.
- Negative: sharing the production Redis instance couples availability and memory pressure with its other clients. Logical database selection avoids key collisions, not resource contention or security boundaries.
- Negative: coarse invalidation and per-query pagination keys can reduce hit rate. Memory limits and measured endpoint policies are required.
- Neutral: existing public-view and document-summary API caches use the shared manager when configured; internal processing caches retain their current behavior.

## Validation and Re-evaluation

- Validate with disposable Redis/MongoDB tests for pagination, hit/miss/expiry, concurrent misses, caller cancellation, invalidation races, outages and frontend list/detail requests. Record cold/warm timings and payloads in the implementation plan (local reference: `docs/plans/v0.9.12-plan.md`).
- Revisit loader coordination when multiple backend instances are deployed, freshness when a business action cannot accept bounded staleness, or invalidation scope when measurements show unrelated writes erase useful hits.
