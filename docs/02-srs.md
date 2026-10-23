# Software Requirements: Vietnamese Online Trend Detection and Analysis System

> Status: In Review
> Updated: 2026-10-13
> Source: docs/01-brd.md
> Document ID: SRS-TREND-001

## 1. Scope and System Boundary

The system collects selected public Vietnamese content from Threads, TikTok, YouTube, and RSS. Every 15–30 minutes, it detects, ranks, and tracks trends. Users search and filter results, inspect supporting items, and review summaries and risks. Operators configure sources and AI service keys.

The system does not access private content or act on social platforms for users. It cannot guarantee the availability of public sources or external AI services. When a dependency fails, available components must still serve stored data and show when information is missing.

## 2. External Interfaces

| Interface | Data or interaction | Required behavior |
| :--- | :--- | :--- |
| Public sources | Text, links, timestamps, engagement metrics | Poll only configured targets; isolate errors and respect rate limits per source. |
| Operator-selected AI service | Representative cluster content and analysis results | Validate results, retry within a limit, and use a fallback when the service fails. |
| Web interface and API | Lists, details, filters, processing status | Return paginated data, report invalid input, and avoid exposing internal dependency errors. |
| Event stream and data store | Collected items, processing results, history | Acknowledge processing only after durable storage; replay must not duplicate records. |

### 2.3. Source Health Observations and Event Contract

Source health follows these rules:

- Each worker emits an observation after a real poll, including empty and failed polls.
- A private `source-health` event contains schema version `1`, a UUIDv7 ID, source, UTC observation time, and `HEALTHY`, `DEGRADED`, or `DOWN` status. It includes `last_success_at` only after a confirmed successful poll.
- The processor stores observations by event ID and acknowledges consumption only after persistence.
- With no observation, the API reports `UNKNOWN` and does not invent a success time.
- Content records use source-specific `raw-*` streams. The API, architecture, and data design define field-level and transport details.

## 3. Domain and State Rules

### 3.1. Entities and Data Constraints

- A source item has a stable identity, source, link, text, publication and collection times, and engagement metrics. It has a trend_id reference only when assigned to a stable trend. Noise items are still recorded without a trend reference.
- A trend profile keeps one stable ID across processing windows, a canonical topic, ranking score, and lifecycle state. Its intelligence contains:
  - 1–3 summary points, `sentiment_distribution`, free-string `content_type`, and `risk_level`.
  - Separate recommendations for marketing and social management.
  - Optional sentiment confidence, omitted when unavailable.
- Each history point has a processing time and a batch_id determined from the sealed input. Replaying the same batch_id must not add a second history point. Detailed formats, field limits, and storage relationships belong in the API and data design.

### 3.2. Trend Lifecycle

Trend lifecycle rules:

- States are Emerging, Spiking, Peaked, Decaying, and Archived under BU-R-02.
- A cluster qualifies only under BU-R-01. Its configurable minimum size is at least 3 and defaults to 15.
- A trend with no update for more than 72 hours becomes Archived, remains queryable, and does not re-enter active lifecycle processing.
- Risk follows BU-R-03; trend merging follows BU-R-04.

## 4. Use Cases

### UC-01: Collect from multiple sources

- Source: US-01. Actor: scheduled collector.
- The collector reads configured targets, normalizes new content, and sends acknowledged records to the event stream.
- Rate limits or errors pause only the affected source. If the event stream is unavailable, unacknowledged data must not be reported as successfully sent.

### UC-02: Cluster and rank content

- Source: US-01, US-02. Actor: periodic processor.
- The processor cleans text, creates semantic representations, separates clusters from noise, and calculates scores and states for qualifying clusters.
- An empty poll does not create a fictitious batch. A nonempty batch with too few valid items completes without a trend. Failure before persistence leaves input available for replay.

### UC-03: Analyze content and risk

- Source: US-03. Actor: intelligence processor.
- From 3–5 representative items, the system obtains a title, up to three summary points, sentiment distribution, risk level, and recommendations.
- If the AI service fails or returns invalid output, the system retries within a limit and produces a valid fallback. The interface must not present inferred data as a confirmed conclusion.

### UC-04: Continue event history

- Source: US-04. Actor: lifecycle processor.
- The system compares a new cluster with trends active in the previous 48 hours, updates a match or creates a new profile, and records a history point.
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
| FR-EVT-001 | UC-01 | On schedule, the system collects new content from configured targets and sends normalized records within 120 seconds. | Use a mock source to verify records and timing. |
| FR-EVT-002 | UC-02 | At batch start, the system cleans text, normalizes informal Vietnamese, and creates 768-dimensional semantic vectors for valid text. | Test Unicode, empty content, and vector dimensions. |
| FR-EVT-003 | UC-02 | Given vectors, the system forms density-based clusters with a configurable minimum size of at least 3, default 15, and labels noise as -1. | Test qualifying, undersized, and noise inputs. |
| FR-EVT-004 | UC-02 | When clusters form, the system calculates TrendScore from velocity, recency, engagement, and source diversity under §10.1, then maps it to 0–100. | Test boundary data, zero denominators, and scores. |
| FR-EVT-005 | UC-03 | When a cluster qualifies, the system produces a topic, 1–3 summary points, sentiment distribution, risk level, and recommendations from representative content. | Validate the output contract and source grounding. |
| FR-EVT-006 | UC-04 | When a new cluster scores at least 0.75 against a trend active within 48 hours, the system assigns items to the stable trend ID and extends its history. | Test both sides of the threshold and 48-hour boundary. |
| FR-EVT-007 | UC-02, UC-04 | When a batch is replayed before processing is acknowledged, the system reuses its batch_id and stable identities so items and history points are not duplicated. | Fail between persistence and acknowledgment, then replay. |
| FR-STA-001 | UC-05 | When a trend is Emerging under §3.2, the interface highlights it and supports filtering by that state. | Check badge and filter with qualifying and nonqualifying data. |
| FR-STA-002 | UC-02 | When two consecutive observation windows contain no new items, the trend score declines using the recency component in §10.1. | Test timestamps and score decline. |
| FR-STA-003 | UC-01 | If one source times out or is blocked, the other sources continue polling and emitting data. | Fail one source and verify the others. |
| FR-ERR-001 | UC-03 | If an AI service returns invalid output, the system retries at most twice before creating a valid fallback from source content. | Mock invalid JSON, quota failure, and fallback. |
| FR-ERR-002 | UC-01 | If a source returns HTTP 429, the system backs off and pauses that source until the next window. | Mock 429 and inspect subsequent polls. |
| FR-ERR-003 | UC-05 | If pagination or filter parameters are invalid, the API returns HTTP 400 with the project error envelope. | Check `error.code=INVALID_QUERY_PARAMETER` and field details. |
| FR-OPT-001 | UC-03 | If local inference is enabled and cloud AI quota is exhausted, the system routes analysis to the local model. | Mock quota exhaustion and verify the route. |
| FR-OPT-002 | UC-05 | If If-None-Match matches the current representation, the API returns HTTP 304 without a body; otherwise it returns current data with an ETag. | Test both conditional-request outcomes. |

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
| NFR-07 | A collector worker polls continuously. | Resident memory below 30 MB per worker. | Measure steady-state RSS. | UC-01 |
| NFR-08 | Startup and operation with service keys. | No secrets in source, logs, or committed files. | Scan the repository and test logs. | BR-06 |
| NFR-09 | AI analysis on an evaluation dataset. | All emitted results pass schema validation; every factual claim in the evaluated sample is supported by source content. | Validate schema automatically and review samples. | UC-03 |
| NFR-10 | A user filters the trend list. | Updated results appear within one second, as required by the BRD. | Measure the interface with representative data. | US-01, UC-05 |

## 7. Data Limits and Retention

- The event stream retains acknowledged content for seven days so it can be replayed. The 48-hour trend-matching window does not define event retention.
- Trend profiles, including Archived ones, remain queryable online for 12 months. The 72-hour inactivity rule changes lifecycle state; it does not delete data.
- Semantic vectors need to exist only during the active batch. The data design sets retention for normalized source items.
- Design estimates are 2,000–5,000 items per day, roughly 2.5 KiB per event, and roughly 5 MB of structured trend data per day. Deployment measurements must replace these assumptions.

## 8. Verification

Each FR has a verification condition in §5 and each NFR has a check or measurement in §6. Tests should use mock sources for failures, empty batches, replay, and time boundaries. Performance measurements must record the host and dataset. Document approval is not runtime verification.

## 9. Direct Traceability

Each use case in §4 names its source US; each FR in §5 names its source UC; each NFR in §6 names its source. Existing IDs stay stable so the API, architecture, data design, and checklist can reference them directly without a duplicate matrix.

### 9.1. Decision needed before implementation

The Emerging rule still needs a decision before implementation:

- The previous SRS required fewer than 10 historical items for an Emerging badge. The default minimum cluster size is 15, so both conditions cannot hold under the default configuration.
- FR-STA-001 currently uses the lifecycle state under BU-R-02. The “fewer than 10 items” condition is not retained.

## 10. Established Result Formulas

### 10.1. Trend score

TrendScore = α × Velocity + β × Recency + γ × ln(1 + Engagement) + δ × Diversity.

Score components:

- Velocity: item growth between windows, with a minimum denominator of 1.
- Recency: declines as e^(−λΔt).
- Engagement: a weighted interaction total.
- Diversity: 1 − Σpᵢ², where pᵢ is the share of items from each source.

Normalize components before mapping the score to 0–100. Default weights are α = 0.35, β = 0.25, γ = 0.25, and δ = 0.15; their sum is 1.

### 10.2. Cross-window similarity

S_composite = 0.60 × cosine(new cluster vector, existing trend vector) + 0.25 × Jaccard(keywords) + 0.15 × e^(−μΔT).

Compare only trends active within 48 hours. A score of at least 0.75 extends the existing trend; a lower score creates a new trend. If several profiles qualify, selection order must be deterministic so replay produces the same result.
