# API reference

> Reviewed against v0.9.13 on 2026-12-08. This guide consolidates current boundaries and route families. Exact request/response field validation lives in the linked handlers, DTOs and worker schemas; the old scraper-only proposal is no longer an exhaustive API specification.

## 1. Boundaries and authentication

| Boundary | Prefix / service | Purpose |
| --- | --- | --- |
| Admin API | `/api/v1/admin` | Collection, pipeline, analytics, publication control and operations |
| Sign-in API | `/api/v1/auth` | OIDC login/callback, current principal and logout |
| Public site API | `/api/public/v1` | Publication-specific reads and bounded feedback/traffic submissions |
| Scraper private API | Each source service, normally port 8000 | Poll commands, status, control and safe runtime defaults |
| Processor private API | Processor service, normally port 8000 | One job attempt, status, cancel and watermarks |
| Deployment probes | `/healthz`, `/readyz` | Component liveness and component-specific readiness |

Admin authentication is implemented: browser OIDC sessions use the opaque `trend_session` cookie; configured service credentials can use Bearer authentication. The Backend enforces permissions, not the web route layout. Session writes enforce origin checks. `AUTH_MODE=off` is permitted only with development mode; it is not a production access policy.

The [auth middleware](../apps/server/internal/auth/middleware.go) is authoritative: the access-management routes require admin access; writes require admin access; most other reads require a signed-in viewer; selected overview/analytical/system reads are explicitly public. Do not assume every `/api/v1/admin` GET has identical access requirements.

Private worker APIs rely on deployment isolation as configured. They are not browser APIs and do not inherit the admin session automatically. Scrapers publish raw content through Kafka, not in poll response bodies.

## 2. Shared conventions

JSON uses `snake_case` and UTC timestamps where timestamps cross the Backend boundary. Requests use the owning DTO's closed-body and query validation. Config/control writes use expected revisions; stale revisions conflict rather than silently overwriting newer state.

Typical Backend success:

```json
{"success":true,"data":{},"meta":{"request_id":"example"}}
```

Typical Backend error:

```json
{"success":false,"error":{"code":"VALIDATION_FAILED","message":"Invalid input.","request_id":"example"}}
```

Optional `error.details` identifies invalid fields. Clients branch on stable application error codes. Probes, SSE, CSV and private worker responses have their own formats; do not wrap every successful HTTP response in a business envelope.

Malformed input, unsupported query parameters and domain-validation failures are distinct. Depending on the endpoint, invalid input returns 400 or 422; unavailable dependencies return 503; revision/idempotency/active-run conflicts return 409. Use the handler's specific application code rather than treating every non-2xx response as retryable.

## 3. Scraper control

The five source values are `threads`, `tiktok`, `youtube`, `news`, `facebook`. Prefix every route below with `/api/v1/admin/scrapers`.

| Method | Suffix | Contract |
| --- | --- | --- |
| GET | empty | Source summaries, including missing configuration and latest observed service/run state |
| GET / PUT | `/{source}/config` | Versioned enabled/schedule/runtime-override configuration |
| GET | `/{source}/runtime-config` | Allowlisted startup defaults proxied from the source |
| GET / POST | `/{source}/seed-channels` | List/create source-specific targets |
| PUT | `/{source}/seed-channels/{seed_channel_id}` | Revision-aware target update |
| GET / POST | `/{source}/keywords` | List/create supported keyword targets; News has no keyword capability |
| PUT | `/{source}/keywords/{keyword_id}` | Update supported keyword fields |
| POST | `/{source}/runs` | Submit a manual poll using the requested seed/keyword scope |
| GET | `/runs` | Cross-source durable run history |
| GET | `/runs/{run_id}` | Run detail and active reconciliation |
| POST | `/runs/{run_id}/pause`, `/resume`, `/cancel` | Cooperative control with `expected_control_revision` |

Manual submission requires a canonical UUIDv7 `Idempotency-Key`. An identical accepted command returns its original run; using the same key for a different source/scope conflicts. A new accepted run returns 202; acknowledgment does not prove collection success.

Configuration, seeds and keyword payloads are defined in [scraper DTOs](../apps/server/internal/scraper/http/dto) and [routes](../apps/server/internal/scraper/http/router). Runtime defaults are source-specific; missing/unavailable values are not synthesized. Source config disable blocks new runs, not resuming an existing paused execution.

The Backend schedule uses the same dispatch safeguards. An active run (including pause/control-pending states) holds the source slot. The tracker persists confirmed counts and monotonic snapshots. See [scraping](scraping.md) for control semantics and [sources](sources.md) for capabilities.

## 4. Pipeline control and backtests

Prefix routes with `/api/v1/admin/pipeline`.

| Method | Suffix | Purpose |
| --- | --- | --- |
| GET | `/summary` | Volumes, retained/expired backlog and active/latest runs |
| GET / POST | `/runs` | List/create INGEST, REPROCESS or EVALUATE runs |
| GET | `/runs/{run_id}` | Stages, steps, attempts, counters and errors |
| POST | `/runs/{run_id}/{action}` | Supported pause/resume/cancel/retry control |
| GET | `/runs/{run_id}/cluster-map` | Run-scoped sampled visualization |
| GET / PUT | `/config` | Validated Processing configuration |
| GET | `/config/history` | Configuration revisions |
| GET / PUT | `/schedule` | Pipeline schedule |
| GET | `/documents`, `/documents/{document_id}` | Versioned documents and provenance |
| GET / POST | `/backtests` | Backtest series and frozen Processing parameters; mode restrictions apply |
| GET | `/backtests/{series_id}` | Series detail |
| POST | `/backtests/{series_id}/pause`, `/resume`, `/cancel`, `/retry` | Series control |

[The handler](../apps/server/internal/pipeline/http/handler.go) also registers development tools and offset-reset routes. Those operations have additional mode, revision, confirmation and active-work restrictions; they are not routine read endpoints.

The Backend snapshots Processing parameters from stored configuration plus validated run overrides. This includes source/discovery filters, composition recipe, encoder profile, HDBSCAN parameters, the rules of matching and trends, and `analysis_mode` (`none`, `full`). A series snapshot does not freeze the corpus or provider environment. Evaluation must be chronological within a namespace.

Pause is a step-boundary operation. A resend reuses the attempt's job ID; a user retry creates a new attempt over sealed input. See [the pipeline guide](pipeline-walkthrough.md) and [Backend models](../apps/server/internal/pipeline/model).

The server deletes the documents, clusters and map of a live run 7 days after it finished. `POST /runs/{run_id}/pin` keeps them and `/unpin` releases them; backtest runs are never expired.

## 5. Analytics, publication and operations

| Family | Prefix | Implementation |
| --- | --- | --- |
| Internal analytics | `/api/v1/admin/analytics` | [Handler](../apps/server/internal/analytics/handler.go): snapshot, insights, paginated topics/trends, detail, analyses and manual decisions. Trends carry `topic_id` and read name, summary and domain from the topic; `waves`, `z` and `score` are gone |
| Public publication | `/api/public/v1` | [Handler](../apps/server/internal/publication/handler.go): hot/rising rankings, topic detail, archive/day views, sitemap and stats; feedback/traffic submissions have separate handlers |
| Admin publication | Backend publication group under the admin API | Same handler's admin routes: rules, per-topic publication decisions, feedback moderation and traffic |
| Backup/restore | `/api/v1/admin/backup` | [Handler](../apps/server/internal/backup/handler.go); restore requires explicit confirmation |
| Access | `/api/v1/admin/system/access` | [Auth handler](../apps/server/internal/auth/handler.go) |
| Change stream | `/api/v1/admin/events` | [SSE hub](../apps/server/internal/events) |

Admin analytics lists use database pagination, filtering and sorting. Per-ID detail retrieves its own evidence/history rather than treating the current list page as a full dataset. Optional Redis cache-aside preserves the route contract and falls back to MongoDB.

Public publication reads do not expose the entire admin snapshot. Public feedback and traffic endpoints can store bounded submissions; that does not grant callers analytical/admin mutation access. Exact public query/body validation is in the publication handler and models.

SSE carries change notices and run-log events. Clients refetch affected queries; reconnect/fallback polling is implemented in [the admin client](../apps/admin-web/src/data/live-events.ts). SSE is not the raw-event transport or private worker progress protocol.

## 6. Private scraper contract

| Method | Route | Behavior |
| --- | --- | --- |
| POST | `/internal/polls` | UUIDv7 command ID, complete targets/options; 202 new, 200 identical replay, 409 reused ID with changed effective input |
| GET | `/internal/polls/{poll_id}` | In-memory poll state, progress, result/error and snapshot/control revisions |
| PUT | `/internal/polls/{poll_id}/control` | Cooperative pause/resume/cancel with monotonic control revision |
| GET | `/internal/runtime-config` | Safe startup defaults only |
| GET | `/healthz`, `/readyz` | Source-specific liveness/readiness |

Source-specific session/display APIs are additional private operations, not general public endpoints. See [shared schemas/control](../apps/scraper/shared/src/scraper_shared) and each source composition root. A scraper restart can lose poll state; the Backend does not silently restart the crawl under a new command.

## 7. Private Processor contract

| Method | Route | Behavior |
| --- | --- | --- |
| POST | `/internal/jobs` | Closed job/attempt input; 202 new, 200 identical replay, 409 command conflict/worker busy, 503 worker not ready |
| GET | `/internal/jobs/{job_id}` | In-memory snapshot with revisions, progress, result and error |
| PUT | `/internal/jobs/{job_id}/control` | Cancel with control revision; Backend owns pause/resume |
| GET | `/internal/watermarks` | Kafka low/high offsets for backlog and sealing |
| GET | `/healthz`, `/readyz` | Worker liveness/readiness, not proof of completed output |

See [worker schemas](../apps/processor/src/trend_processor/worker/schemas.py), [worker API](../apps/processor/src/trend_processor/worker) and [pipeline definition](../apps/server/internal/pipeline/model/run.go). Durable execution history is in Backend `pipeline_runs`, not worker memory.

## 8. Verification

Use Docker handler/service/repository tests and disposable integration stacks when changing contracts. Inspect final artifacts and counters for end-to-end claims. This consolidation performs documentation/source consistency checks only; no new service, migration or live API verification is claimed.
