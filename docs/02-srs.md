# Software Requirements: Vietnamese Online Trend Detection and Analysis System

> Status: Consolidated implementation-aligned draft; quality targets require separate evidence
> Updated: 2026-12-08
> Source: docs/01-brd.md
> Document ID: SRS-TREND-001

## 1. Scope and System Boundary

The system collects selected public Vietnamese content from Threads, TikTok, YouTube, Facebook and RSS. Configured Backend schedules or manual runs ingest and evaluate content; no fixed cadence is guaranteed by this document. Users search and filter results, inspect supporting items, and review summaries and risks. Operators configure sources and AI service keys.

The system does not access private content or act on social platforms for users. It cannot guarantee the availability of public sources or external AI services. When a dependency fails, available components must still serve stored data and show when information is missing.

## 2. External Interfaces

| Interface | Data or interaction | Required behavior |
| :--- | :--- | :--- |
| Public sources | Text, links, timestamps, engagement metrics | Poll only configured targets; isolate errors and respect rate limits per source. |
| Operator-selected AI service | Representative cluster content and analysis results | Validate results, apply the implemented retry policy, and keep failure/unavailable analysis explicit. |
| Web interface and API | Lists, details, filters, processing status | Return paginated data, report invalid input, and avoid exposing internal dependency errors. |
| Event stream and data store | Collected items, processing results, history | Acknowledge processing only after durable storage; replay must not duplicate records. |

### 2.3. Source Health Observations and Event Contract

Source health follows these rules:

- Scrapers emit observed terminal poll outcomes, including empty/failed polls where the source completes that path. Cancellation does not fabricate a DOWN health observation.
- A private `source-health` event contains schema version `1`, a UUIDv7 ID, source, UTC observation time, and `HEALTHY`, `DEGRADED`, or `DOWN` status. It includes `last_success_at` only after a confirmed successful poll.
- Processor ingestion stores accepted raw content observations with stable identities and Kafka coordinates. The operational source-health stream is separate from the five raw content inputs.
- With no observation, the API reports `UNKNOWN` and does not invent a success time.
- Content records use source-specific `raw-*` streams. The API, architecture, and data design define field-level and transport details.

## 3. Domain and State Rules

### 3.1. Entities and Data Constraints

- A source item has a stable source identity and preserves observed fields, including nullable publication time and engagement counters. `null` means unavailable or unobserved; `0` means observed zero. Collection time cannot replace missing publication time. Analytical topic/episode membership is derived separately from raw identity. Noise and unassigned items remain traceable.
- A topic groups semantically related items; it is not automatically a trend. Topic and trend observations retain temporal evidence, source coverage, and reasons for their assessments. A trend profile keeps one stable ID across its observation windows, a canonical topic, a nullable experimental ranking score, and lifecycle state. Its intelligence contains:
  - Validated narrative/classification fields supported by the configured analyzer.
  - Evidence and analysis provenance, including unavailable/disabled analysis.
  - Topic and episode story kept separate; no invented sentiment or risk measurement.
- Replaying the same processed input must not add a second observation. Current field/index definitions and run/attempt identity belong to the implemented models referenced by the API and persistence guides.

### 3.2. Trend Lifecycle

Trend lifecycle rules:

- Topic evaluations are `INSUFFICIENT_DATA`, `LOW_POTENTIAL`, `STABLE_TOPIC`, or `POTENTIAL_TOPIC`. Trend states are `CANDIDATE`, `RISING`, `STABLE`, `FALLING`, `ENDED`, `DISMISSED`, and `ARCHIVED` under BU-R-02.
- Cluster membership is evidence of a topic, not proof of a trend. Confirmation and transitions require comparable time windows, independent spread, and adequate coverage.
- An ended trend remains queryable. Lifecycle v2 can revive a recent episode as another wave; a distinct story or expired revival horizon can require another episode.
- Risk follows BU-R-03; trend merging follows BU-R-04.

## 4. Use Cases

### UC-01: Collect from multiple sources

- Source: US-01. Actor: scheduled collector.
- The backend schedules each source and submits an idempotent private poll command to its scraper. The scraper reads configured targets, normalizes observed content, and sends acknowledged records to the event stream.
- The backend inspects the poll snapshot for the final result; command acceptance alone does not prove collection succeeded. Poll status is retained only in scraper memory and can become unknown after restart.
- Rate limits or errors affect the source according to its adapter error/control policy. If the event stream is unavailable, unacknowledged data must not be reported as successfully sent.

### UC-02: Cluster and rank content

- Source: US-01, US-02. Actor: periodic processor.
- The Processor builds versioned documents, selects and embeds eligible input, clusters and matches topics, then evaluates temporal detection and episode lifecycle. Missing baseline or analysis evidence remains explicit.
- Empty input must not fabricate a post or trend. A small/empty analytical selection has explicit counts and outcomes. Recovery can replay retained input under the run's sealed identity; Kafka expiry remains a separate limit.

### UC-03: Analyze content and risk

- Source: US-03. Actor: configured analysis provider and Processor.
- Analyze bounded representative evidence using the supported schema; preserve the topic/episode story distinction and analysis provenance.
- Disabled analysis, schema/provider failures and missing evidence remain explicit. Provider selection is configured; automatic cloud-to-local failover is not guaranteed.

### UC-04: Continue event history

- Source: US-04. Actor: lifecycle processor.
- The implemented Processor matches run clusters to topics and evaluates episodes with temporal/story evidence. It records observations and can revive a recent ended episode under lifecycle v2. See [trend model](trend.md).
- Failed persistence leaves input replayable. Replaying a batch does not duplicate items or history.

### UC-05: Query and filter trends

- Source: US-01, US-02, US-03, US-04. Actor: web user.
- The user reads a score-ranked, paginated list; filters by source, state, risk, or time; and opens details and supporting items.
- Invalid parameters are rejected. If storage is unavailable, the system reports an interruption without disclosing internal error details.

## 5. Functional Requirements

Existing FR IDs remain stable because the API, architecture, and implementation checklist reference them. Each row specifies an observable result; design documents specify its implementation.

| ID | Source UC | Requirement | Verification |
| :--- | :--- | :--- | :--- |
| FR-UBI-001 | UC-01–05 | When recording an operational event, the system emits JSON logs with UTC time, level, service, message, and relevant error context. | Inspect successful and failed flows. |
| FR-UBI-002 | UC-01–05 | On startup, the system reads keys and service addresses from environment configuration without embedding secrets in source code. | Inspect configuration and scan the repository. |
| FR-UBI-003 | UC-01–05 | When storing or returning timestamps, the system uses ISO 8601 UTC. | Check timestamps across component boundaries. |
| FR-EVT-001 | UC-01 | On schedule, the backend submits an idempotent command to each configured scraper, follows its poll to a terminal state, and distinguishes accepted, completed, failed, and unknown outcomes. Scrapers publish normalized records with broker acknowledgment. | Exercise command replay, terminal polling, scraper restart, and publication failure. |
| FR-EVT-002 | UC-02 | Build versioned analysis text from preserved observations and embed selected documents using the run's encoder profile; vector dimension follows that profile. | Check text provenance, flags, profile identity and vector reuse. |
| FR-EVT-003 | UC-02 | Cluster selected documents with the configured HDBSCAN or valley_carve strategy and retain explicit outliers and run-local lineage. | Test each strategy and its validated parameter block. |
| FR-EVT-004 | UC-02 | Detect unusual/sustained attention using temporal evidence and configured gates; keep diagnostic scores separate from the opening decision. | Check decision, counts, gates, unavailable baseline and reasons. |
| FR-EVT-005 | UC-03 | When analysis is enabled, validate provider classifications/narrative against the supported schema and retain evidence/provenance. | Test disabled, successful, malformed and failed provider paths. |
| FR-EVT-006 | UC-04 | Continue topic identity and episode story across runs; lifecycle v2 can revive a recent ended trend as another wave. | Test continuation, split/join, drift and revival boundaries. |
| FR-EVT-007 | UC-02, UC-04 | Replay sealed input with stable item/observation identities; distinguish identical job resend from a new retry attempt. | Check repeated input, counters, output identities and persisted attempts. |
| FR-STA-001 | UC-05 | When a trend is `RISING` under §3.2, the interface highlights it and supports filtering by that state; a topic with insufficient data is not presented as confirmed. | Check badge and filter with qualifying and insufficient data. |
| FR-STA-002 | UC-02 | When comparable observations show sustained decline with adequate coverage, the system may move a trend toward `FALLING` or `ENDED`; missing input does not prove decline. | Test consecutive observations, missing coverage, and state stability. |
| FR-STA-003 | UC-01 | If one source times out or is blocked, the other sources continue polling and emitting data. | Fail one source and verify the others. |
| FR-ERR-001 | UC-03 | Handle provider failure with the implemented bounded retry/validation policy and explicit unavailable/failed output; never fabricate a successful analysis. | Mock malformed output, timeouts and provider errors. |
| FR-ERR-002 | UC-01 | Classify source throttling/blocking according to its adapter and retain acknowledged partial progress. | Check source error codes, terminal state and publication counters. |
| FR-ERR-003 | UC-05 | If pagination or filter parameters are invalid, the API returns HTTP 400 with the project error envelope. | Check `error.code=INVALID_QUERY_PARAMETER` and field details. |
| FR-OPT-001 | UC-03 | Historical option: automatic cloud-to-local LLM failover is not an implemented guarantee. Provider selection is explicit configuration. | A future failover feature needs its own contract and verification. |
| FR-OPT-002 | UC-05 | Conditional reads are endpoint-specific; do not assume a global ETag/304 contract from the earlier proposal. | Verify behavior in the owning handler before client use. |

Source health in §2.3 and trend queries in UC-05 follow the approved API contract; this SRS does not define a separate response format.

## 6. Quality Requirements

The thresholds below are acceptance targets inherited from the previous SRS, not measured results. Measurements must record the host profile, dataset, and test load.

| ID | Attribute and scenario | Target | Verification | Source |
| :--- | :--- | :--- | :--- | :--- |
| NFR-01 | Filtered trend queries with 100 concurrent requests on one host. | P99 below 100 ms; CPU below 40%. | Load test on representative data. | UC-05 |
| NFR-02 | Separate stress test at 200 API read requests per second. | P95 below 50 ms; P99 below 100 ms. | Run separately from NFR-01. | UC-05 |
| NFR-03 | A batch of 1,000–3,000 items. | Complete processing in under 60 seconds. | Measure the full flow, including AI. | UC-02, UC-03 |
| NFR-04 | A batch of up to 5,000 items on a declared host profile. | Complete processing within 180 seconds. | Measure representative data. | UC-02, UC-03 |
| NFR-05 | The processor restarts after receiving data; infrastructure disk loss is excluded. | No loss of acknowledged, unfinished records; replay creates no duplicates. | Crash and recover the process. | UC-01, UC-02, UC-04 |
| NFR-06 | One public source blocks access or changes format. | Other sources and historical queries remain available. | Inject one source failure. | UC-01, UC-05 |
| NFR-07 | Each Python scraper runs as a long-lived browser or HTTP worker. | Record steady-state and peak resident memory on the declared host; a numerical limit remains to be set from measurements. | Measure each scraper separately during representative polls. | UC-01 |
| NFR-08 | Startup and operation with service keys. | No secrets in source, logs, or committed files. | Scan the repository and test logs. | BR-06 |
| NFR-09 | AI analysis on an evaluation dataset. | All emitted results pass schema validation; every factual claim in the evaluated sample is supported by source content. | Validate schema automatically and review samples. | UC-03 |
| NFR-10 | A user filters the trend list. | Updated results appear within one second, as required by the BRD. | Measure the interface with representative data. | US-01, UC-05 |

## 7. Data Limits and Retention

Local raw Kafka retention defaults to 14 days, independently from analytical age limits and MongoDB/media policies. Valid raw observations remain stored even when excluded from analysis. Versioned documents, embeddings and per-run artifacts support reproducible evaluation. See [data rules](trend-processing.md) and [persistence](05-database.md).

Historical workload estimates and performance targets are planning assumptions, not measured capacity. A parameter snapshot is not a frozen corpus or software environment.

## 8. Verification

Each FR has a verification condition in §5 and each NFR has a check or measurement in §6. Tests should use mock sources for failures, empty batches, replay, and time boundaries. Performance measurements must record the host and dataset. Document approval is not runtime verification.

## 9. Direct Traceability

Each use case in §4 names its source US; each FR in §5 names its source UC; each NFR in §6 names its source. Existing IDs stay stable so the API, architecture, data design, and checklist can reference them directly without a duplicate matrix.

### 9.1. Remaining verification

The Processor and its control API are implemented. Remaining work is to validate quality, capacity and recovery on declared workloads, not to assume that the original pre-implementation checklist describes today's feature state.

## 10. Algorithm references

[Trend detection and lifecycle](trend.md) documents the implemented seasonal detector, sustained-event gate and v2 lifecycle. [Pipeline](pipeline-walkthrough.md) and [architecture](03-architecture.md) document execution and ownership. Older fixed score weights, vector dimensions and pre-Processor matching proposals do not govern current runtime behavior.
