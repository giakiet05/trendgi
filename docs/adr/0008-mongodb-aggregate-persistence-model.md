# ADR-0008: MongoDB aggregate persistence model

> Status: Accepted<br>
> Date: 2026-10-28<br>
> Governing SAD sections: [Sections 2.8, 4.4, and 7.3](../03-architecture.md)<br>
> Supersedes: [ADR-0004](0004-mongodb-persistence-engine.md)

## Context

The earlier five-collection MongoDB model no longer represents the implemented scraper control plane or the agreed item, Processor, Topic, and Trend histories. The current logical model contains 17 entities, including repeated observations and source-specific bounded values. The project needs one self-hosted persistence engine that fits heterogeneous documents without placing unbounded histories inside parent documents.

## Decision Drivers

- Bounded source-specific values are normally read and written with their parent.
- Item, Topic, and Trend observations grow independently and must remain queryable over time.
- Scraper and Processor runs require idempotent identities, indexed status queries, and replay metadata.
- The single-host deployment must remain manageable for a solo thesis project.

## Considered Options

### Option 1: MongoDB with bounded embedded aggregates

- Advantages:
  - Naturally embeds metrics, discovery, run offsets, attempts, analysis, and bounded evidence.
  - Keeps source-specific data without nullable relational columns or subtype tables.
  - Preserves separate collections for unbounded histories.
- Disadvantages:
  - References are application-managed rather than foreign-key enforced.
  - Cross-collection atomic writes require a replica set and explicit transactions.

### Option 2: PostgreSQL with relational tables and JSONB

- Advantages:
  - Enforced foreign keys and mature relational transactions.
  - Strong fit for membership and run relationships.
- Disadvantages:
  - Requires more mapping for source-specific observations and bounded nested values.
  - Adds schema complexity that is not justified by the current MVP query paths.

## Decision

**Chosen option:** MongoDB with 12 physical collections, bounded embedded objects, separate unbounded observation collections, and manual references between aggregate roots.

> In the context of a multi-source trend pipeline with heterogeneous events and repeated observations, facing a choice between relational enforcement and a simpler aggregate-oriented model, we decided for MongoDB with bounded embedding and separate history collections, to achieve direct event mapping and manageable MVP persistence, accepting application-managed references and explicit multi-document transactions, because the dominant writes and reads follow document aggregates while histories remain independently queryable.

The authoritative collection schemas, indexes, ownership, and embedded mappings are defined in the [database design](../05-database.md). Root identities use lowercase UUIDv7 strings except the source-keyed scraper configuration.

## Consequences

| Type | Consequence | Treatment, if needed |
| :--- | :--- | :--- |
| Positive | Seventeen logical entities map to twelve collections without unbounded parent arrays. | Keep bounded values embedded and histories separate. |
| Positive | Kafka events map directly to item-observation documents while retaining source-specific data. | Validate documents against the shared contract. |
| Negative | MongoDB does not enforce reference existence or cascades. | Validate references in the owning service and define explicit deletion behavior. |
| Negative | Atomic writes across collections require transactions and replica-set deployment. | Test rollback and replay before implementation sign-off. |
| Neutral | ADR-0004 remains historical evidence of the original engine choice and obsolete five-collection model. | The SAD and database design now reference ADR-0008 as governing. |

## Validation and Re-evaluation

- **Validation:** Create the declared validators and indexes in Docker; test duplicate Kafka replay, reference validation, multi-document rollback, run retry, and representative item/Topic/Trend queries.
- **Revisit when:** Representative workloads exceed the accepted storage or query envelope, required relationships cannot be maintained reliably by the owning services, or cross-collection transaction cost becomes a measured bottleneck.

## Related Links

- [Database design](../05-database.md)
- [Kafka-to-database decision](../trend-processing.md)
- [Raw event contract](../trend-data.md)
