# Software Requirements: Vietnamese Online Trend Detection and Analysis System

> Status: In Review
> Updated: 2026-10-27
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

- A source item has a stable source identity and preserves observed fields, including nullable publication time and engagement counters. `null` means unavailable or unobserved; `0` means observed zero. Collection time cannot replace missing publication time. It has a trend reference only when assigned. Noise and unassigned items remain traceable.
- A topic groups semantically related items; it is not automatically a trend. Topic and trend observations retain temporal evidence, source coverage, and reasons for their assessments. A trend profile keeps one stable ID across its observation windows, a canonical topic, a nullable experimental ranking score, and lifecycle state. Its intelligence contains:
  - 1–3 summary points, `sentiment_distribution`, free-string `content_type`, and `risk_level`.
  - Separate recommendations for marketing and social management.
  - Optional sentiment confidence, omitted when unavailable.
- Replaying the same processed input must not add a second observation. The exact persistence shape, field limits, and batch identity belong in the API and data design and remain pending Processor implementation.

### 3.2. Trend Lifecycle

Trend lifecycle rules:

- Topic evaluations are `INSUFFICIENT_DATA`, `LOW_POTENTIAL`, `STABLE_TOPIC`, or `POTENTIAL_TOPIC`. Trend states are `CANDIDATE`, `RISING`, `PEAKED`, `FALLING`, `ENDED`, `DISMISSED`, and `ARCHIVED` under BU-R-02.
- Cluster membership is evidence of a topic, not proof of a trend. Confirmation and transitions require comparable time windows, independent spread, and adequate coverage.
- An ended trend remains queryable. A new surge of the same topic creates a new trend; archival timing requires validation.
- Risk follows BU-R-03; trend merging follows BU-R-04.

## 4. Use Cases

### UC-01: Collect from multiple sources

- Source: US-01. Actor: scheduled collector.
- The backend schedules each source and submits an idempotent private poll command to its scraper. The scraper reads configured targets, normalizes observed content, and sends acknowledged records to the event stream.
- The backend inspects the poll snapshot for the final result; command acceptance alone does not prove collection succeeded. Poll status is retained only in scraper memory and can become unknown after restart.
- Rate limits or errors pause only the affected source. If the event stream is unavailable, unacknowledged data must not be reported as successfully sent.

### UC-02: Cluster and rank content

- Source: US-01, US-02. Actor: periodic processor.
- The future processor cleans text, creates semantic representations, separates clusters from noise, then evaluates topics across comparable observations before confirming trends. A score is absent when its inputs or calibration are insufficient.
- An empty poll does not create a fictitious batch. A nonempty batch with too few valid items completes without a trend. Failure before persistence leaves input available for replay.

### UC-03: Analyze content and risk

- Source: US-03. Actor: intelligence processor.
- From 3–5 representative items, the system obtains a title, up to three summary points, sentiment distribution, risk level, and recommendations.
- If the AI service fails or returns invalid output, the system retries within a limit and produces a valid fallback. The interface must not present inferred data as a confirmed conclusion.

### UC-04: Continue event history

- Source: US-04. Actor: lifecycle processor.
- The future processor compares a new observation with existing topics and active trends, updates a supported match or creates a new profile, and records an observation. A renewed surge after an ended trend receives a new trend identity linked to the same topic.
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
| FR-EVT-002 | UC-02 | At batch start, the system cleans text, normalizes informal Vietnamese, and creates 768-dimensional semantic vectors for valid text. | Test Unicode, empty content, and vector dimensions. |
| FR-EVT-003 | UC-02 | Given vectors, the system forms density-based clusters with a configurable minimum size of at least 3, default 15, and labels noise as -1. | Test qualifying, undersized, and noise inputs. |
| FR-EVT-004 | UC-02 | When comparable observations and calibrated parameters exist, the system may calculate experimental TrendScore from burst, growth, and independent spread under §10.1; otherwise it returns no score with a reason. | Test missing history, inadequate coverage, zero denominators, and score bounds. |
| FR-EVT-005 | UC-03 | When a cluster qualifies, the system produces a topic, 1–3 summary points, sentiment distribution, risk level, and recommendations from representative content. | Validate the output contract and source grounding. |
| FR-EVT-006 | UC-04 | When evidence supports a match to an active trend, the system retains its identity and extends its observations; a renewed surge after an ended trend receives a new trend ID under the same topic. | Test stable matching, ambiguous matches, and revival without reusing an ended trend ID. |
| FR-EVT-007 | UC-02, UC-04 | When a batch is replayed before processing is acknowledged, the system reuses its batch_id and stable identities so items and history points are not duplicated. | Fail between persistence and acknowledgment, then replay. |
| FR-STA-001 | UC-05 | When a trend is `RISING` under §3.2, the interface highlights it and supports filtering by that state; a topic with insufficient data is not presented as confirmed. | Check badge and filter with qualifying and insufficient data. |
| FR-STA-002 | UC-02 | When comparable observations show sustained decline with adequate coverage, the system may move a trend toward `FALLING` or `ENDED`; missing input does not prove decline. | Test consecutive observations, missing coverage, and state stability. |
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
| NFR-07 | Each Python scraper runs as a long-lived browser or HTTP worker. | Record steady-state and peak resident memory on the declared host; a numerical limit remains to be set from measurements. | Measure each scraper separately during representative polls. | UC-01 |
| NFR-08 | Startup and operation with service keys. | No secrets in source, logs, or committed files. | Scan the repository and test logs. | BR-06 |
| NFR-09 | AI analysis on an evaluation dataset. | All emitted results pass schema validation; every factual claim in the evaluated sample is supported by source content. | Validate schema automatically and review samples. | UC-03 |
| NFR-10 | A user filters the trend list. | Updated results appear within one second, as required by the BRD. | Measure the interface with representative data. | US-01, UC-05 |

## 7. Data Limits and Retention

- The event stream is planned to retain acknowledged content for seven days so it can be replayed. The trend-matching window remains to be calibrated and does not define event retention.
- Trend profiles, including archived ones, remain queryable online for the planned retention period. Archival thresholds must be calibrated and do not imply immediate deletion.
- Semantic vectors need to exist only during the active batch. The data design sets retention for normalized source items.
- Design estimates are 2,000–5,000 items per day, roughly 2.5 KiB per event, and roughly 5 MB of structured trend data per day. Deployment measurements must replace these assumptions.

## 8. Verification

Each FR has a verification condition in §5 and each NFR has a check or measurement in §6. Tests should use mock sources for failures, empty batches, replay, and time boundaries. Performance measurements must record the host and dataset. Document approval is not runtime verification.

## 9. Direct Traceability

Each use case in §4 names its source US; each FR in §5 names its source UC; each NFR in §6 names its source. Existing IDs stay stable so the API, architecture, data design, and checklist can reference them directly without a duplicate matrix.

### 9.1. Decisions needed before Processor implementation

Calibrate trend confirmation, matching window, archival threshold, score parameters, and minimum coverage using collected data. The previous fixed Emerging item threshold and score weights are not governing rules.

## 10. Experimental Result Formula

### 10.1. Trend score

The candidate formula is `TrendScore_t = 100 × (w_B B_t + w_V V_t + w_S S_t)`, where burst `B_t`, growth `V_t`, and independent spread `S_t` are defined in [trend.md](trend.md#12-điểm-số-và-vòng-đời). Weights and normalization constants have no approved defaults. Engagement remains separate evidence. If comparable history, coverage, or calibrated parameters are missing, return `null` with a reason; do not substitute zero or use the score alone to confirm a trend.

### 10.2. Cross-window similarity

No fixed composite weights, threshold, or time window have been validated. Matching must be deterministic for replay and preserve the distinction between continuing an active trend and starting a new trend for an ended topic. Calibrate the rule before Processor implementation.
