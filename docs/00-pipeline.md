<!--
[AI AGENT DIRECTIVE: PRAGMATIC TEMPLATE ADAPTATION]
1. DOMAIN FIDELITY: Adapted specifically to Vietnamese Social Media Trend Detection and Analysis System (KLTN - UIT).
2. PRAGMATIC PRUNING (YAGNI): Tailored to Polyglot Monorepo architecture.
3. ZERO PLACEHOLDER LEAKS: All metadata populated with concrete project invariants.
-->

# Project Engineering Pipeline & Governance Dashboard

> **Document Identifier**: PIPE-TREND-001  
> **Project Name**: Vietnamese Social Media Trend Detection and Analysis System  
> **Target Tech Stack**: Python (implemented scraper services; planned Processor) | Go (implemented scraper-control API) | TypeScript (implemented React/Vite dashboard; analytical and Processor demo) | Apache Kafka | MongoDB
> **Project Profile**: Standard Business Project (Graduation Thesis / Production-Grade Self-Hosted System)  
> **Last Synchronized**: 2026-11-01
> **Lead Architect / Approver**: Quách Gia Kiệt  

---

## Table of Contents
- [1. Pipeline State Machine & Transition Rules](#1-pipeline-state-machine--transition-rules)
- [2. Master Governance Dashboard](#2-master-governance-dashboard)
- [3. Pre-Execution Gate Verification Protocol](#3-pre-execution-gate-verification-protocol)
- [4. Formal Sign-off & Bypass Audit Trail](#4-formal-sign-off--bypass-audit-trail)

---

## 1. Pipeline State Machine & Transition Rules

To eliminate "vibe coding" and enforce strict **Architecture-First** engineering discipline while remaining **Pragmatic and Scalable**, every engineering artifact in this project adheres to a finite state machine:

```
[LOCKED] ──(Prerequisite Approved or N/A)──> [READY] ──(Command Triggered)──> [IN_PROGRESS]
   │                                                                               │
   ├──(Bypassed with Rationale)──> [N/A] ──────────────────────────────────────────┼──(Unlocks Next: READY)
   │                                                                               │
[APPROVED] <──(Human Sign-off / Review Pass)── [IN_REVIEW] <──(Draft Saved)────────┘
   │
   └──(Unlocks Next Stage)──> [Next Stage: READY]
```

### State Definitions
1. **`LOCKED`**: Stage is strictly prohibited from execution. Its preceding prerequisite stage has not achieved `APPROVED` or `N/A` status. Any attempt by AI or human to generate artifacts in this stage will trigger an immediate **Gate Violation Halt**. (`Active Milestone`: `-`)
2. **`READY`**: Upstream prerequisites are 100% verified and approved (or bypassed as `N/A`). The stage is eligible to be triggered via its designated `/prag-*` skill command. (`Active Milestone`: `-`)
3. **`IN_PROGRESS`**: The designated skill is actively drafting or incrementally updating the stage's target artifact. The **`Active Milestone`** column tracks the precise active sub-step (e.g., `M5/6: Capacity Planning` or `Phase 2: Foundation (3/10)`).
4. **`IN_REVIEW`**: Artifact draft has been generated and validated against its master template. Execution is **HALTED**. Awaiting explicit human inspection and sign-off. (`Active Milestone`: `Complete (Awaiting Sign-off)`)
5. **`APPROVED`**: Human engineer has formally signed off on the artifact. The artifact is now a ratified baseline. Unlocks the subsequent stage. (`Active Milestone`: `Done`)
6. **`N/A - [Technical Rationale]`**: Stage is intentionally bypassed based on the project's concrete profile (e.g., CLI tools / event workers bypassing Stage 4 API; stateless utilities bypassing Stage 5 Database). Marking a stage `N/A` automatically satisfies the prerequisite gate for the subsequent stage without requiring artifact creation. (`Active Milestone`: `N/A`)

---

## 2. Master Governance Dashboard

| Stage | Artifact Name | Primary Target Path | Prerequisite Stage | Current Status | Active Milestone | Sign-off Date | Approved By | Gate Enforcement Rules |
| :---: | :--- | :--- | :---: | :---: | :---: | :---: | :---: | :--- |
| **0** | **Constitution** | `docs/constitution.md` | None | `APPROVED` | `Done` | 2026-10-13 | Quách Gia Kiệt | Concise AMD-002 amendment approved; six durable articles and twelve service factors. |
| **1** | **Business Requirements (BRD)** | `docs/01-brd.md` | Stage 0 | `IN_REVIEW` | `Synchronized draft — awaiting sign-off` | 2026-10-13 (prior version) | Awaiting review | Topic/trend distinction and evidence rules updated; prior approval applies to the earlier version. |
| **2** | **Software Requirements (SRS)** | `docs/02-srs.md` | Stage 1 | `IN_REVIEW` | `Synchronized draft — awaiting sign-off` | 2026-10-13 (prior version) | Awaiting review | Scraper command flow, nullable observations, and provisional TrendScore updated. |
| **3** | **System Architecture (SAD)** | `docs/03-architecture.md` | Stage 2 | `IN_REVIEW` | `Synchronized draft — awaiting sign-off` | 2026-10-13 (prior version) | Awaiting review | Implemented Python scrapers, Go scraper control, and hybrid React/Vite dashboard recorded; Processor execution remains planned. ADR-0007 revises ADR-0001's scraper runtime. |
| **4** | **API Specification** | `docs/04-api.md` | Stage 3 | `IN_REVIEW` | `Scraper-control, collection flags and image progress contract complete — awaiting sign-off` | 2026-10-13 (prior version) | Awaiting review | Public scraper config, safe numeric/boolean runtime-default reads, seed, keyword, and run APIs plus the upgraded private poll contract are defined; image and transcript overrides preserve explicit false and next-run inheritance. Unchanged config writes preserve revision and update time; scraper-control routes share `/api/v1/scrapers`. Processor and analytical read APIs are deferred. |
| **5** | **Database Design (DBDD)** | `docs/05-database.md` | Stage 4 | `APPROVED` | `Done` | 2026-10-28 | Quách Gia Kiệt | MongoDB aggregate model approved: 17 logical entities map to 12 collections; ADR-0008 supersedes ADR-0004. |
| **6** | **Tasks Checklist (WBS)** | `docs/06-tasks.md` | Stage 5 | `IN_REVIEW` | `Reconciliation needed` | 2026-10-11 (prior version) | Awaiting review | Existing roadmap predates implemented Python scrapers; completion evidence and dependencies need an audit. |
| **7** | **Implementation** | `Application Source` | Stage 6 | `IN_PROGRESS` | `Run controls live; TikTok startup deferred for transcript job` | Pending | Quách Gia Kiệt | Human explicitly approved full dashboard implementation on 2026-11-01. Docker checks passed: 35 frontend tests, 8 browser acceptance tests, 1 live browser integration, and 96 Go tests plus 297 subtests with race detection (89.0% coverage). Browser → Go → News → Kafka produced two validated raw items and one health event, matching counters. Production builds, lint, typecheck, Compose validation, and npm audit passed. Analytical and Processor screens remain labelled demo; real Processor, auth, and scheduling remain pending. Evidence: dashboard/server READMEs. |

*Note: `docs/adr/*` records are generated concurrently during Stage 3+ for consequential architectural decisions (ADR-0001 through ADR-0006 already accepted).*

---

## 3. Pre-Execution Gate Verification Protocol

Every `/prag-*` skill MUST execute this 3-layer verification algorithm prior to modifying or writing any artifact:

```
Step 1: Check existence of docs/00-pipeline.md
        ├── NOT FOUND: If current command is /prag-constitution -> Initialize pipeline.
        └── NOT FOUND: If current command is NOT /prag-constitution -> REJECT & HALT.

Step 2: Read docs/00-pipeline.md and inspect Prerequisite Stage Status:
        ├── Prerequisite is "APPROVED" or "N/A" ->
        │   Set Current Status to "IN_PROGRESS".
        │   Set Active Milestone to initial milestone (e.g., M1). Proceed.
        └── Prerequisite is neither "APPROVED" nor "N/A" -> REJECT with GATE VIOLATION error. STOP.

Step 3: Post-Generation Hook:
        ├── Update Current Status to "IN_REVIEW".
        ├── Update Active Milestone to "Complete (Awaiting Sign-off)".
        ├── Log generation timestamp.
        └── STOP and prompt human engineer for explicit review & sign-off.
```

---

## 4. Formal Sign-off & Bypass Audit Trail

Record every state transition (`IN_REVIEW` -> `APPROVED` or `LOCKED` -> `N/A`) in this log:

| Log ID | Stage | Artifact | Transition | Timestamp | Approver | Verification Evidence / Technical Rationale |
| :--- | :---: | :--- | :--- | :---: | :--- | :--- |
| `SIG-000` | 0 | `docs/constitution.md` | `INITIAL_DRAFT` -> `IN_REVIEW` | 2026-10-08 14:03:00 | Quách Gia Kiệt | Drafted 8 non-negotiable articles for Polyglot Monorepo (Go/Python/TS). |
| `SIG-001` | 0 | `docs/constitution.md` | `IN_REVIEW` -> `APPROVED` | 2026-10-08 14:28:00 | Quách Gia Kiệt | Ratified 8 core articles for Polyglot Monorepo baseline. |
| `SIG-002` | 1 | `docs/01-brd.md` | `LOCKED` -> `IN_REVIEW` | 2026-10-08 14:36:08 | Quách Gia Kiệt | Standardized 100% English BRD with BDD acceptance criteria & CMMI REQM traceability matrix. |
| `SIG-003` | 1 | `docs/01-brd.md` | `IN_REVIEW` -> `APPROVED` | 2026-10-08 15:42:45 | Quách Gia Kiệt | Formal sign-off on BRD baseline; unlocked Stage 2 (SRS). |
| `SIG-004` | 2 | `docs/02-srs.md` | `LOCKED` -> `IN_REVIEW` | 2026-10-08 15:44:16 | Quách Gia Kiệt | Drafted comprehensive 100% English SRS per ISO/IEC/IEEE 29148:2018, Cockburn UCs, EARS, and ATAM. |
| `SIG-005` | 2 | `docs/02-srs.md` | `IN_REVIEW` -> `APPROVED` | 2026-10-08 16:44:00 | Quách Gia Kiệt | Ratified Software Requirements Specification baseline; unlocked Stage 3 (Architecture). |
| `SIG-006` | 3 | `docs/03-architecture.md` | `IN_PROGRESS` -> `IN_REVIEW` | 2026-10-10 | Quách Gia Kiệt | Completed SAD Sections 1–8, synchronized timeout/load/memory contracts with SRS and Constitution, clarified four-container scraper isolation, and validated ADR alignment; awaiting human sign-off. |
| `SIG-007` | 3 | `docs/03-architecture.md` | `IN_REVIEW` -> `APPROVED` | 2026-10-10 | Quách Gia Kiệt | Human sign-off received in conversation after cross-artifact consistency patch; unlocked Stage 4 (API Specification). |
| `SIG-008` | 4 | `docs/04-api.md` | `LOCKED` -> `IN_PROGRESS` | 2026-10-10 | Quách Gia Kiệt | Started API contract workshop at M1/5: Global Conventions & Querying; established transport, security, IPC boundary, and JSON:API-style query conventions. |
| `SIG-009` | 4 | `docs/04-api.md` | `M1/5` -> `M2/5` | 2026-10-10 | Quách Gia Kiệt | Human-approved response format; added success envelopes, RFC 7807 Problem Details, HTTP status matrix, and custom error code dictionary. |
| `SIG-010` | 4 | `docs/04-api.md` | `M2/5` -> `M3/5` | 2026-10-10 | Quách Gia Kiệt | Human-approved response and error formats; added ETag conditional reads, If-Match cancellation locking, API versioning, and RFC 8594 sunset policy. |
| `SIG-011` | 4 | `docs/04-api.md` | `M3/5` -> `M4/5` | 2026-10-10 | Quách Gia Kiệt | Human-approved concurrency and lifecycle policies; added detailed trend, metrics, pipeline, configuration, health, and internal IPC endpoint contracts. |
| `SIG-012` | 4 | `docs/04-api.md` | `M4/5` -> `IN_REVIEW` | 2026-10-11 | Quách Gia Kiệt | Finalized SSE event types, event IDs, replay buffer, Last-Event-ID reconnect behavior, heartbeat cadence, terminal states, disconnect semantics, and N/A decisions for uploads, webhooks, and WebSockets; awaiting human sign-off. |
| `SIG-013` | 4 | `docs/04-api.md` | `IN_REVIEW` -> `APPROVED` | 2026-10-11 | Quách Gia Kiệt | Human sign-off received in conversation after SSE contract review; unlocked Stage 5 (Database Design). |
| `SIG-014` | 5 | `docs/05-database.md` | `LOCKED` -> `IN_PROGRESS` | 2026-10-11 | Quách Gia Kiệt | Started DBDD workshop at M1/5: MongoDB overview, collection ownership, connection pool budgets, query timeouts, and naming conventions. |
| `SIG-015` | 5 | `docs/05-database.md` | `M1/5` -> `M2/5` | 2026-10-11 | Quách Gia Kiệt | Human approved Milestone 1; advanced to Logical Data Model ERD. |
| `SIG-016` | 4 | `docs/04-api.md` | `APPROVED` -> `IN_REVIEW` | 2026-10-11 | Quách Gia Kiệt | User requested template completeness update; revision 0.7 adds traceability/remediation/examples, operational defaults and aligned Trend fields. Previous sign-off applies to revision 0.6; new schema revision needs review before downstream advancement. |
| `SIG-017` | 4 | `docs/04-api.md` | `IN_REVIEW` -> `APPROVED` | 2026-10-11 | Quách Gia Kiệt | Human explicitly approved all previous changes and requested M3 implementation; ratified API revision 0.7. |
| `SIG-018` | 5 | `docs/05-database.md` | `M2/5` -> `M3/5` | 2026-10-11 | Quách Gia Kiệt | Human approved preceding DBDD revisions through 0.1.7 and the string-UUID/absent-field approach; authorized Sections 3 and 7. |
| `SIG-019` | 5 | `docs/05-database.md` | `M3 drafting` -> `M3 awaiting review` | 2026-10-11 | — | Revision 0.2.0 contains five physical collection dictionaries and integrity/deletion rules. Document checks performed; MongoDB deployment tests not run. |
| `SIG-020` | 5 | `docs/05-database.md` | `M3/5 IN_REVIEW` -> `M3/5 APPROVED` | 2026-10-11 | Quách Gia Kiệt | Human directed continuation to the next DBDD milestone, approving the M3 field dictionary and integrity rules. |
| `SIG-021` | 5 | `docs/05-database.md` | `M3/5` -> `M4/5 IN_PROGRESS` | 2026-10-11 | Quách Gia Kiệt | Began transaction, locking, replay/idempotency, and index design after M3 approval. |
| `SIG-022` | 5 | `docs/05-database.md` | `M4 drafting` -> `M4 awaiting review` | 2026-10-11 | — | Revision 0.3.0 adds Sections 4–5, deterministic Kafka batch identity/offset manifest, and six internal field paths. Index/query design was reviewed against API access patterns; no MongoDB deployment benchmark or transaction test was run. |
| `SIG-023` | 5 | `docs/05-database.md` | `IN_PROGRESS` -> `IN_REVIEW` | 2026-10-11 | — | Revision 0.4.0 completes Sections 6 and 8, bounds trend history, defines retention and capacity, and specifies migration/bootstrap/seed behavior. M4 is included in the consolidated final review; no MongoDB integration, TTL timing, transaction, or performance test was run. Cross-document issues remain listed in DBDD Section 2.5. |
| `SIG-024` | 5 | `docs/05-database.md` | `IN_REVIEW` -> `APPROVED` | 2026-10-11 | Quách Gia Kiệt | Human explicitly declared the API and database design complete. Approved DBDD revision 0.4.0 and unlocked Stage 6; Section 2.5 alignment items remain unresolved pre-implementation work. |
| `SIG-025` | 0–5 | `docs/constitution.md`–`docs/05-database.md`; `docs/adr/*` | `APPROVED` -> `APPROVED` | 2026-10-11 | Quách Gia Kiệt | User-directed maintenance aligned approved service paths/dependencies, stable trend identity, source-health observations, job state/no-input/recovery, field names, transaction boundaries, and 20-GiB Mongo capacity. DBDD Section 2.5 is resolved in documentation; implementation verification remains pending. |
| `SIG-026` | 6 | `docs/06-tasks.md` | `IN_PROGRESS` -> `IN_REVIEW` | 2026-10-11 | — | User requested full checklist generation. Revision 1.0.0 contains five phases and 94 unchecked tasks; Stage 7 remains locked until explicit task sign-off. |
| `SIG-027` | 6 | `docs/06-tasks.md` | `IN_REVIEW` -> `APPROVED` | 2026-10-11 19:42:31 +07:00 | Quách Gia Kiệt | Human explicitly said to finalize the completed task plan. Approved revision 1.0.0 and unlocked Stage 7 as READY; no implementation task was started or marked complete. |
| `SIG-028` | 1 | `docs/01-brd.md` | `APPROVED` -> `IN_REVIEW` | 2026-10-13 20:29:00 +07:00 | — | Chuyển BRD sang mẫu ngắn gọn và tiếng Việt theo yêu cầu; giữ các mã BO, US, BR và BU-R đang được tài liệu sau tham chiếu. Bản chuyển đổi chờ người dùng duyệt. |
| `SIG-029` | 1 | `docs/01-brd.md` | `IN_REVIEW` -> `APPROVED` | 2026-10-13 20:31:40 +07:00 | Quách Gia Kiệt | Người dùng chỉ đạo tiếp sang SRS sau khi nhận bản BRD chuyển đổi; ghi nhận chấp thuận để tiếp tục pipeline. |
| `SIG-030` | 2 | `docs/02-srs.md` | `APPROVED` -> `IN_REVIEW` | 2026-10-13 20:37:35 +07:00 | — | Chuyển SRS sang mẫu ngắn gọn và tiếng Việt; giữ mã UC/FR và các số mục được checklist tham chiếu. Cần người dùng duyệt và chốt mâu thuẫn ngưỡng Mới nổi. |
| `SIG-031` | 1–2 | `docs/01-brd.md`, `docs/02-srs.md` | `APPROVED` -> `APPROVED`; `IN_REVIEW` -> `IN_REVIEW` | 2026-10-13 20:41:39 +07:00 | — | User-directed English translation of the concise BRD and SRS. Requirement IDs, section references, scope, and the open Emerging-rule decision remain unchanged. |
| `SIG-032` | 2 | `docs/02-srs.md` | `IN_REVIEW` -> `APPROVED` | 2026-10-13 | Quách Gia Kiệt | Human explicitly approved the concise English SRS to proceed with architecture and ADR maintenance; the Emerging-rule question remains tracked in SRS Section 9.1. |
| `SIG-033` | 3 | `docs/03-architecture.md`; `docs/adr/0001`–`0006` | `APPROVED` -> `IN_REVIEW` | 2026-10-13 20:50:44 +07:00 | — | User-directed concise English revision; retained the six accepted choices and downstream SAD section references. Documentation checks completed; runtime benchmarks remain pending. |
| `SIG-034` | 3 | `docs/03-architecture.md`; `docs/adr/0001`–`0006` | `IN_REVIEW` -> `APPROVED` | 2026-10-13 | Quách Gia Kiệt | Human directed continuation to the API after reviewing the concise SAD and ADR handoff. |
| `SIG-035` | 4 | `docs/04-api.md` | `APPROVED` -> `IN_REVIEW` | 2026-10-13 21:10:43 +07:00 | — | User approved migrating RFC 7807 errors to the project `success/error` envelope. Condensed all 11 public operations and synchronized the directly conflicting SRS, constitution, database, and task references; awaiting review. |
| `SIG-036` | 4 | `docs/04-api.md` | `IN_REVIEW` -> `APPROVED` | 2026-10-13 | Quách Gia Kiệt | Human said the API revision was good and directed continuation to the database design. |
| `SIG-037` | 5 | `docs/05-database.md` | `APPROVED` -> `IN_REVIEW` | 2026-10-13 21:44:06 +07:00 | — | User-directed concise English revision retained all five collections, 118 field paths, and 23 index rows; reordered physical-schema columns and aligned leaderboard index sort with the approved API. Runtime validation remains pending. |
| `SIG-038` | 5 | `docs/05-database.md` | `IN_REVIEW` -> `APPROVED` | 2026-10-13 | Quách Gia Kiệt | Human accepted the concise database design and directed continuation to the constitution. |
| `SIG-039` | 0 | `docs/constitution.md` | `APPROVED` baseline; AMD-002 `IN_REVIEW` | 2026-10-13 21:47:07 +07:00 | — | User-directed concise constitution amendment aligns cross-project principles, API error envelope, and Twelve-Factor service rules. Existing approved baseline remains in force until amendment sign-off. |
| `SIG-040` | 0 | `docs/constitution.md` | AMD-002 `IN_REVIEW` -> `APPROVED` | 2026-10-13 21:57:00 +07:00 | Quách Gia Kiệt | Human said the constitution revision was okay; concise amendment ratified. |
| `SIG-041` | 6 | `docs/06-tasks.md` | `APPROVED` -> `IN_REVIEW` | 2026-10-13 | — | User-directed rewrite consolidates 94 unchecked file-level tasks into 19 outcome-level work packages across four phases. Existing implementation remains unstarted; updated plan awaits review. |
| `SIG-042` | 3 | `docs/03-architecture.md`; `docs/adr/0001-monorepo-architecture-and-component-decoupling.md` | `APPROVED` -> `IN_REVIEW` | 2026-10-13 22:04:24 +07:00 | — | User-directed scraper naming and explicit four-container fault isolation; repository Dockerfile stubs still await relocation during implementation. |
| `SIG-043` | 3, 6 | `docs/03-architecture.md`, `docs/adr/0001-monorepo-architecture-and-component-decoupling.md`, `docs/06-tasks.md` | `IN_REVIEW` -> `IN_REVIEW` | 2026-10-13 | — | Corrected scraper layout to four independent Go modules, each with its own entry point, internal packages, manifest, Dockerfile, and container; aligned pending tasks. |
| `SIG-044` | 5 | `docs/05-database.md`; `docs/adr/0008-mongodb-aggregate-persistence-model.md`; `docs/03-architecture.md` | `IN_REVIEW` -> `APPROVED` | 2026-10-28 | Quách Gia Kiệt | Human explicitly finalized MongoDB. The approved model maps 17 logical entities to 12 collections; ADR-0008 supersedes the obsolete five-collection ADR-0004 model and the SAD is synchronized. |

The BRD, SRS, SAD, API, and task plan still await their current reviews. Scrapers
and the server's config/seed/keyword slices are implemented; Processor remains pending.
MongoDB integration is verified, with current scraper-control verification recorded
in the server README. TTL, multi-collection transactions, and performance remain
unverified. The wider roadmap packages remain unchecked until their complete
outcomes are satisfied.

### 2026-11-03 — Image archival implementation authorization

Kiệt explicitly accepted the image-archive plan: SeaweedFS S3, Boto3, archival inside existing scrapers, complete Threads carousels where observable, partial-item preservation, and backend/dashboard counters. This authorization covers the scoped implementation while broader architecture/API documents remain IN_REVIEW; it does not approve unrelated pending stages. OCR and the full ground-truth crawl remain outside this change.


### 2026-11-09 — Scraper execution control authorization

Kiệt explicitly approved implementation of cooperative pause/resume/cancel across all four scrapers, backend/MongoDB and dashboard. This scoped authorization includes control revisions, timeout accounting, cancellation buffer preservation, index migration code, and isolated tests. It does not approve unrelated pending roadmap work. User-authorized live rollout subsequently migrated the index with no active runs and stopped backend writes, then updated dashboard/backend and Threads/YouTube/News. TikTok image is built but startup remains deferred by explicit user choice to retain the active transcript job. Contract and verification: [scraper-run-control.md](scraper-run-control.md).
