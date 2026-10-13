# ADR-0006: React and Vite static dashboard

> Status: Accepted · Date: 2026-10-13 (concise revision) · Governing SAD: [Sections 2, 3, and 4](../03-architecture.md)

## Context

Researchers need an interactive private trend dashboard and pipeline console. Public search indexing is out of scope; the thesis host should avoid an unnecessary production Node server.

## Decision Drivers

Interactive charts, typed API access, a maintainable component model, quick development, and static deployment.

## Considered Options

| Option | Advantage | Cost |
| :--- | :--- | :--- |
| React/TypeScript with Vite | Static assets, familiar component ecosystem. | Initial client download and API fetch. |
| Next.js SSR | Server-rendered first response. | Node server and routing/cache complexity without an SEO requirement. |
| Streamlit/Dash | Fast chart prototype. | Less control over the desired analytical UI. |

## Decision

Build `apps/dashboard` as a React/TypeScript SPA with Vite and serve the compiled assets from a lightweight static server. It calls only the Go API. This minimizes production runtime machinery while accepting client-side loading work.

## Consequences

- Use typed API contracts, loading/error states, caching where needed, and route-level splitting when bundle measurements justify it.
- The dashboard never receives secrets or connects directly to Kafka, MongoDB, or the Processor.
- The ≤1.5-second interaction target and server memory target need measurement; static hosting alone does not guarantee them.

## Validation and Re-evaluation

Measure initial bundle/interaction time and memory on the thesis deployment, and exercise API outage states. Revisit SSR only if a concrete public indexing or measured first-load requirement emerges.
