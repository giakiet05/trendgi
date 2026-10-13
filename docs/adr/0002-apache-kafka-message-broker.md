# ADR-0002: Kafka as the ingestion buffer

> Status: Accepted · Date: 2026-10-13 (concise revision) · Governing SAD: [Sections 2.2, 5, and 7.3](../03-architecture.md)

## Context

Sources publish at uneven rates while AI runs bounded 15–30 minute batches. Direct calls or database writes would couple source availability to Processor work and weaken replay after a failure.

## Decision Drivers

Durable seven-day buffer, source isolation, bounded consumer backpressure, manual offset control, and replay of a sealed batch.

## Considered Options

| Option | Advantage | Cost |
| :--- | :--- | :--- |
| Kafka in KRaft mode | Retained log, partitions, and offset replay. | JVM, disk, and broker operations. |
| RabbitMQ | Simple routed delivery. | Acknowledged queue messages are not a natural seven-day replay log. |
| Redis Streams | Small operational surface if Redis already exists. | Memory/persistence management for the retention window. |

## Decision

Use single-node Kafka KRaft:

- Keep `raw-threads`, `raw-tiktok`, `raw-youtube`, `raw-news`, and `source-health` private, with seven-day raw-event retention.
- Require broker acknowledgment from producers.
- Commit raw-topic offsets only after the sealed MongoDB batch transaction succeeds. Commit health offsets after an idempotent observation write.

This buys independent cadences and replay at the cost of a stateful broker.

## Consequences

- A Processor outage grows consumer lag while the broker volume remains healthy.
- Source workers need bounded retry/backoff.
- The thesis broker is a single failure domain: seven-day retention is not a disk-loss or zero-loss guarantee.
- The deployment monitors lag and storage, reserves broker disk, and does not silently skip failed records.

## Validation and Re-evaluation

In Docker, test Processor outage, redelivery after database rollback, duplicate-free replay, and broker storage limits. Revisit Kafka if measured workload and replay requirements change enough to justify a simpler transport.
