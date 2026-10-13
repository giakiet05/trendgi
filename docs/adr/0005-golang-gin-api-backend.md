# ADR-0005: Go and Gin for the serving API

> Status: Accepted · Date: 2026-10-13 (concise revision) · Governing SAD: [Sections 2 and 3](../03-architecture.md)

## Context

A read-heavy public API serves trend and operational data and forwards authenticated job controls to the private Processor. The project already uses Go, and the engineer has production experience with Gin.

## Decision Drivers

Maintainable handlers, typed service logic, low resource use, and the SRS 100-concurrent/P99 <100 ms acceptance target. The separate 200-RPS P95 <50 ms/P99 <100 ms profile is a stress target.

## Considered Options

| Option | Advantage | Cost |
| :--- | :--- | :--- |
| Go with Gin | Familiar binding, validation, middleware. | Framework-specific handler context. |
| Go standard `net/http` or Chi | Small dependency surface. | More request binding/validation work for this team. |
| Python FastAPI or Node framework | Shared ecosystem or rapid routing. | Another serving runtime and memory profile to operate. |

## Decision

Use Go with Gin for `apps/server`. Restrict `*gin.Context` to router/handler code; service logic receives ordinary Go values and depends on repository/Processor-client interfaces. This favors team familiarity and explicit boundaries at the cost of a framework dependency.

## Consequences

- The API reads Processor-owned collections, writes only `system_configs`, and uses authenticated private HTTP for job control.
- Middleware handles authentication, rate limits, correlation, and sanitized structured logs.
- Memory and latency targets remain unverified until container load testing; no throughput figure is inferred from framework choice.

## Validation and Re-evaluation

Test handlers and services separately, then benchmark filtered queries in Docker at both SRS load profiles. Revisit Gin if it obstructs separation or dependency maintenance.
