# Implementation Plan: Vietnamese Social Media Trend Detection and Analysis

> Status: In review  
> Updated: 2026-10-27
> Sources: [Constitution](constitution.md), [BRD](01-brd.md), [SRS](02-srs.md), [SAD](03-architecture.md), [API](04-api.md), [database](05-database.md), [ADRs](adr/)  
> Current work: Four Python scrapers are implemented; Go backend coordination is next, Processor later. This older roadmap has not yet been reconciled against implementation evidence, so unchecked items do not mean no source exists.

> Reconciliation required: T001/T003/T006 predate the Python scraper implementation and ADR-0007; T005 omits backend-owned scraper schedules and private poll status. Processor and trend tasks must follow the revised topic/trend observation model before execution. Do not treat the old Go scraper assumptions or fixed TrendScore as current requirements.

## 1. Execution Rules

- Each package includes its implementation, relevant automated tests, integration, and necessary documentation. Plan smaller coding steps only when executing it.
- `[P]` means the ready package can progress alongside other ready packages without shared unfinished contract changes. Dependencies below name direct prerequisites.
- Follow the referenced contracts. Do not install a new dependency without the user's approval and a recorded standard-library, maintenance, license, and security review.
- Run verification in Docker, the project's authoritative environment. Check off a package only with observed evidence; design approval does not prove runtime behavior.
- The former 94 unchecked file-level tasks are consolidated into the packages below. IDs here are the new work-package IDs; no completed task or implementation evidence was removed.

## 2. Definition of Done

For each package, verify the documented outcome and applicable acceptance criteria; run relevant automated tests plus build, type, lint, and Go race checks for affected code in Docker. Handle errors and untrusted input explicitly, keep secrets out of code/logs/client assets, and keep the API, database, architecture, and operational docs consistent. Record commands, results, and justified exceptions before changing `[ ]` to `[x]`.

## 3. Implementation Phases

### Phase 1: Runnable, contract-safe foundation

**Outcome:** The approved services boot in an isolated Docker topology with validated configuration, durable infrastructure, and safe public/private boundaries.

- [ ] T001 Establish service runtimes and configuration
  - **Outcome:** Four independent scraper modules and containers, the processor, API, and dashboard build and start with typed settings, structured logs, test/lint commands, and sanitized environment examples.
  - **Scope:** Each scraper owns its entry point, internal packages, module manifest, and Dockerfile; include dependency review, startup validation, logging, and local developer instructions without inventing targets or credentials.
  - **References:** Constitution Articles 1–3, 5–6; SRS FR-UBI-001–003; SAD §§3.4, 6; ADR-0001/0005/0006.
  - **Depends on:** None.
  - **Verify:** Docker builds succeed; invalid settings fail safely; tests inspect log context and absence of secrets.

- [ ] T002 Bring up messaging and persistent storage
  - **Outcome:** Private Kafka and MongoDB services start, source topics exist, and exactly five validated collections have the approved indexes and seed behavior.
  - **Scope:** Compose topology, health checks, volumes, replica set, idempotent topic/bootstrap/migration execution, safe rerun and rollback notes; seed only operator-supplied configuration.
  - **References:** SAD §§2.2, 6, 8; DB §§3, 5, 8; ADR-0002/0004.
  - **Depends on:** T001.
  - **Verify:** Docker restart and repeated bootstrap preserve data; validators, unique/TTL indexes, transaction prerequisite, and private network are inspected.

- [ ] T003 [P] Connect source events to Kafka
  - **Outcome:** Typed raw-post and source-health events retain stable identities, UTC time, provenance, and acknowledged delivery.
  - **Scope:** Acknowledged Kafka publishing, retries, failure handling, and source topic routing within each scraper module; source adapters are delivered in T006.
  - **References:** SRS §2.3, FR-EVT-001, FR-STA-003; SAD §5.1; ADR-0002.
  - **Depends on:** T001, T002.
  - **Verify:** Docker contract tests publish and consume valid events; broker failure does not silently lose or acknowledge an event.

- [ ] T004 [P] Establish processor persistence and job state
  - **Outcome:** Processor can consume without early offset commit and persist a sealed batch and job state using the exact database contract.
  - **Scope:** Mongo/Kafka clients, collection models, absent-field semantics, deterministic batch IDs, atomic state transitions, and no-input manual completion.
  - **References:** DB §§2.2, 3, 4; SRS FR-EVT-007; SAD §7.3.
  - **Depends on:** T001, T002.
  - **Verify:** Docker integration tests cover transaction commit, duplicate/ambiguous replay, job compare-and-set, and offset ordering.

- [ ] T005 [P] Establish API boundary and private processor control
  - **Outcome:** Versioned routes, health/readiness, authenticated role checks, request limits, envelopes, and private IPC behave as specified.
  - **Scope:** Public DTOs separate from BSON models; request correlation, CORS, error translation, timeouts, and private network access.
  - **References:** API §§1, 3–5, especially §§5.6–5.7; Constitution Articles 3–5; ADR-0005.
  - **Depends on:** T001, T002.
  - **Verify:** Docker contract tests cover auth, roles, readiness, errors, rate limits, and inaccessible private IPC.

### Phase 2: Discover and rank trends

**Outcome:** Targeted sources produce a ranked, filterable trend through a replay-safe batch and public dashboard.

- [ ] T006 Collect configured public sources
  - **Outcome:** Threads, TikTok, YouTube, and RSS scraper modules normalize target content in separate containers; one container failing does not stop the others.
  - **Scope:** Source adapters, poll scheduling, pagination, rate limits, 120-second budget, confirmed health events, and bounded content; no automated test requires live credentials.
  - **References:** BRD BR-01/02; SRS UC-01, FR-EVT-001, FR-STA-003, FR-ERR-002, NFR-06/07; SAD §5.1.
  - **Depends on:** T003.
  - **Verify:** Fixture tests cover each adapter, malformed/empty pages and 429; Docker failure injection leaves other sources publishing.

- [ ] T007 Process Vietnamese content into scored clusters
  - **Outcome:** Nonempty scheduled batches become cleaned text, 768-dimensional embeddings, density clusters, and 0–100 TrendScores without keyword lists.
  - **Scope:** Unicode/teencode normalization, deduplication, ViSoBERT, UMAP/HDBSCAN, noise/small-batch handling, scoring formula, and bounded 15–30-minute/5,000-item windows.
  - **References:** BRD BR-02/03; SRS UC-02, FR-EVT-002–004, §§10.1, 6; ADR-0003.
  - **Depends on:** T004.
  - **Verify:** Deterministic fixtures cover empty/sparse windows, vector size, cluster threshold/noise, zero denominators, and score bounds.

- [ ] T008 Persist and replay trend batches
  - **Outcome:** Posts, initial trends, bounded history, metrics, and completed runs commit together; Kafka offsets advance only after durable success.
  - **Scope:** Stable UUID identities, post deduplication, sealed offset manifest, transaction, ambiguous-outcome replay, and no run for empty scheduled polls.
  - **References:** SRS FR-EVT-007, NFR-05; DB §§3–4; SAD §§5.1, 7.3.
  - **Depends on:** T007.
  - **Verify:** Docker crash/replay tests show no duplicate post, trend, history point, or lost acknowledged record.

- [ ] T009 Serve trend ranking and source health
  - **Outcome:** `GET /api/v1/trends` and approved metrics return stable, filterable results with valid envelopes, source-health UNKNOWN semantics, and conditional responses.
  - **Scope:** Indexed queries, pagination/sort/filter/projection validation, ETag behavior, and idempotent health observation persistence.
  - **References:** SRS UC-05, FR-ERR-003, FR-OPT-002; API §§2–5; DB §§3.5, 5.
  - **Depends on:** T003, T004, T005, T008.
  - **Verify:** Docker API tests cover valid/invalid queries, empty and out-of-range pages, 304, and health before/after confirmed observations.

- [ ] T010 Show a usable leaderboard
  - **Outcome:** The dashboard shows ranked trends, filters, source context, loading/errors, and paginated results from the real API.
  - **Scope:** Typed client, public configuration, accessible rendering, and responsive query behavior; no server credentials in the client bundle.
  - **References:** BRD US-01; SRS UC-05, NFR-10; API §§2, 5.2–5.3; ADR-0006.
  - **Depends on:** T001, T009.
  - **Verify:** Component tests and a Docker browser/API check cover filtering, empty/error states, and visible result updates.
  - **Current delivery (2026-11-01):** The explicitly approved User/Admin dashboard includes the complete analytical frontend using labelled demo data and live scraper management. This task remains unchecked because real analytical API integration still depends on T009 and the Processor. Dashboard verification is recorded in `apps/dashboard/README.md`.

- [ ] T011 Prove the end-to-end discovery slice
  - **Outcome:** A credential-free multi-source fixture reaches the leaderboard and survives a repeated batch.
  - **Scope:** Cross-service integration, realistic synthetic data, replay, sparse/empty windows, and recorded processing time.
  - **References:** BRD US-01; SRS UC-01/02/05, NFR-03–05; SAD §5.1.
  - **Depends on:** T006, T008, T010.
  - **Verify:** Docker run records fixture inputs, API/UI outputs, duplicate counts, and batch duration against SRS targets.

### Phase 3: Trend lifecycle, intelligence, and control

**Outcome:** Users can follow a trend across windows, inspect grounded analysis, and operate the pipeline through the documented controls.

- [ ] T012 Continue trend identity and lifecycle
  - **Outcome:** Matching clusters extend one stable trend; nonmatches create new trends; scores decay and Emerging state is displayed from approved rules.
  - **Scope:** Similarity, 48-hour boundary, deterministic winner, history bounds, lifecycle transitions, and dashboard badge/filter.
  - **References:** BRD US-02/04, BR-05; SRS UC-04, FR-EVT-006, FR-STA-001/002, §§3.2, 9.1, 10.2; DB §§3.1, 4.
  - **Depends on:** T008, T010; resolve the open Emerging threshold in SRS §9.1 before implementing that rule.
  - **Verify:** Docker and fixture tests cover threshold edges, two empty windows, duplicate replay, history limits, and UI state.

- [ ] T013 Generate grounded trend analysis
  - **Outcome:** Qualifying trends carry source-grounded topic, summary, sentiment, risk, and recommendations even when the provider fails.
  - **Scope:** Representative-item selection, validated structured output, bounded retries, heuristic fallback, and optional local inference when configured.
  - **References:** BRD US-03, BR-04; SRS UC-03, FR-EVT-005, FR-ERR-001, FR-OPT-001, NFR-09; SAD §2.7; DB §3.1.
  - **Depends on:** T008.
  - **Verify:** Schema and source-grounding checks pass for normal, invalid JSON, quota, timeout, and fallback cases without live paid calls.

- [ ] T014 Expose trend detail and evidence
  - **Outcome:** A user can inspect one trend's analysis and paginated source posts in the dashboard.
  - **Scope:** Trend detail/posts API, bounded database reads, field projection, conditional/error behavior, and UI unknown/fallback states.
  - **References:** BRD US-03/04; SRS UC-03/05; API §5.2; DB §§2.4, 3.1–3.2, 5.
  - **Depends on:** T009, T013.
  - **Verify:** Docker API and UI tests cover evidence linkage, pagination, missing trends, fallback values, and no internal field leakage.

- [ ] T015 Operate jobs and configuration
  - **Outcome:** Authorized operators can view/edit configuration and list, trigger, inspect, and cancel jobs with durable states.
  - **Scope:** Public endpoints, private processor IPC, idempotent trigger, role checks, ETag/If-Match, no-input completion, and audited cancellation.
  - **References:** API §§4.3, 5.4–5.8; DB §§3.3–3.4, 4; SAD §5.2.
  - **Depends on:** T004, T005, T009.
  - **Verify:** Docker contract tests cover duplicate triggers, stale preconditions, races, forbidden access, and authoritative job state.

- [ ] T016 Display live operations
  - **Outcome:** The dashboard shows metrics, source health, job progress, configuration, and recovery from stream disconnects.
  - **Scope:** Job SSE with bounded replay/heartbeat, reconnect to job snapshot, authorized controls, and visible errors.
  - **References:** API §§5.3–5.5, 6; SRS UC-05; BRD BR-06.
  - **Depends on:** T010, T015.
  - **Verify:** Docker/browser tests cover ordered events, reconnect, cancel, config conflict, and UNKNOWN health.

### Phase 4: Recovery and release evidence

**Outcome:** The integrated system has verified retention, security, capacity, and operator recovery procedures.

- [ ] T017 Implement retention and recovery
  - **Outcome:** Old data expires by the approved TTL/sweep rules and failed runs can be recovered without duplicate effects.
  - **Scope:** Restart-safe sweeps, backup/restore, same-run operator repair, Kafka offset barrier, and recovery runbook.
  - **References:** DB §§4.3, 6, 7.3, 8; SAD §7; SRS NFR-05/06.
  - **Depends on:** T012, T015.
  - **Verify:** Docker tests exercise TTL/retention, interrupted sweep, restore, permanent failure repair, and replay.

- [ ] T018 Measure capacity and query behavior
  - **Outcome:** Actual batch, API, worker-memory, Mongo query, and storage measurements are compared with approved targets on a declared host.
  - **Scope:** Representative workloads, Mongo explain plans, 20-GiB headroom, bottleneck fixes where needed, and recorded limits.
  - **References:** SRS NFR-01–04, 07, 10; SAD §6; DB §§5.2, 6.3.
  - **Depends on:** T011, T012, T014, T016.
  - **Verify:** Save workload, hardware, latency percentiles, RSS, scans/sorts, and capacity estimates; report failures honestly.

- [ ] T019 Harden and document the release
  - **Outcome:** A reproducible Docker deployment has verified access controls, dependency/security review, and requirement-to-evidence coverage.
  - **Scope:** Auth/role/CORS/rate-limit/private-port checks, secret scans, approved dependency audits, bootstrap/operation instructions, and traceability matrix.
  - **References:** Constitution Articles 1–6; SRS §§6, 8–9; API §§1, 5–6; SAD §§6–8.
  - **Depends on:** T017, T018.
  - **Verify:** Record Docker test/build/lint/race results, security findings, recovery exercise, and evidence for every in-scope BRD story/SRS requirement; leave unverified work unchecked.

## 4. Deferred Work

| Item | Reason deferred | Revisit trigger | Source |
| :--- | :--- | :--- | :--- |
| Full internet crawling, private account collection, and additional platforms | Outside the targeted public-source thesis scope. | New approved product scope and source access. | BRD §3 |
| Cloud-scale or multi-host deployment | Single-host self-hosting is the approved validation boundary. | Measured host limits or a new deployment requirement. | SAD §6 |


## 5. Scoped implementation evidence — 2026-11-09

Human-approved scraper execution control adds cooperative pause/resume/cancel to all four sources, durable backend control intent, paused-source uniqueness, offline index migration and dashboard detail controls. This is scraper work, distinct from Processor job controls in T015/T016; those wider outcomes remain unchecked. Contract, rollout constraints and verification references: [scraper-run-control.md](scraper-run-control.md).
