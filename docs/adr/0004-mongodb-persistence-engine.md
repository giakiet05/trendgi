# ADR-0004: MongoDB for posts and trends

> Status: Accepted · Date: 2026-10-13 (concise revision) · Governing SAD: [Sections 2.8, 4.4, 6.4, and 7.3](../03-architecture.md)

## Context

Four sources have different metadata. Trends have stable identities and bounded histories; batches must persist posts, trends, metrics, and completed run state together before Kafka offsets advance. The API mainly reads filtered, sorted trends.

## Decision Drivers

Heterogeneous documents, indexed read paths, idempotent upserts, transactional batch completion, and a manageable single-host deployment.

## Considered Options

| Option | Advantage | Cost |
| :--- | :--- | :--- |
| MongoDB | Natural document mapping and aggregation. | BSON/index footprint; replica-set transaction setup. |
| PostgreSQL with JSONB | Strong relational integrity and transactions. | More mapping and query work for variable source metadata. |
| Elasticsearch | Search and analytics. | Extra JVM footprint and poor fit as primary transactional store. |

## Decision

Use MongoDB as the processed-data source of truth:

- The Processor alone writes `raw_posts`, `trend_clusters`, `pipeline_runs`, and `system_metrics`.
- The API alone writes `system_configs`.
- A single-node replica set supports the sealed batch transaction.
- [Database design](../05-database.md) defines exact schemas, keys, indexes, TTLs, and write concern.

This accommodates source variation while accepting storage and operational overhead.

## Consequences

- Use versioned validators/migrations and measure query plans rather than assuming index performance.
- Upsert posts by source identity, history by `(trend_id, batch_id)`, and health observations by event ID.
- Reserve at least 20 GiB provisionally and validate BSON/index size.
- A single database volume remains a host-level failure point; backup and restore are required.

## Validation and Re-evaluation

Test transaction rollback, same-batch replay, unique keys, TTL behavior, and filtered query latency in Docker. Revisit the store if representative workloads cannot meet retention or query targets within the declared host budget.
