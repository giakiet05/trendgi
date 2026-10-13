# API Contract: Vietnamese Social Media Trend Analysis

> Status: In review · Updated: 2026-10-13  
> Sources: [SRS](02-srs.md), [SAD](03-architecture.md), [BRD](01-brd.md)  
> Canonical contract: this document; no separate OpenAPI source

## 1. Contract Overview

The Go Gateway owns the browser-facing HTTP API:

- Protected routes use `/api/v1`, HTTPS at the deployed ingress, JSON with `snake_case` fields, and ISO 8601 UTC timestamps.
- The dashboard never calls MongoDB, Kafka, or the Processor directly.
- `analyst` may read trends, metrics, and jobs. `admin` may also trigger/cancel jobs and read/replace configuration.
- Missing or invalid Bearer tokens return `401 AUTHENTICATION_REQUIRED`; insufficient roles return `403 PERMISSION_DENIED`.
- `/healthz` and `/readyz` are unauthenticated probes outside `/api/v1`.

### 1.2 Shared headers and access

| Header | Applies to | Rule |
| :--- | :--- | :--- |
| `Authorization: Bearer <token>` | Protected requests, including SSE | Required; never put tokens in a URL. |
| `X-Request-ID` | Requests and responses | Optional validated client ID; server generates one otherwise and propagates it to private IPC. |
| `Idempotency-Key` | `POST /pipeline/jobs` | Required unique key for one logical trigger; see §1.3. |
| `If-None-Match` | JSON GETs with ETag | Optional exact validator; matching response is bodyless `304`. |
| `If-Match` | Cancel and config PUT | Required current strong ETag; `*` and weak validators are rejected. |
| `ETag`, `Location` | Documented responses | ETag validates a representation/version; Location identifies a newly accepted job. |
| `Retry-After` | Rate/dependency failures when retryable | Delay in seconds. |

- JSON request and response bodies use `application/json`.
- Unknown or unexpected bodies on GET/cancel return `400 MALFORMED_REQUEST`.
- Public query strings may not exceed 8,192 encoded bytes.
- Application error codes in §3 are stable; human-readable messages may change.

### 1.3 Idempotency and correlation

A job trigger key is scoped to the authenticated principal and operation for 24 hours:

- The Processor durably stores the key with the effective validated body, including defaults. Gateway restarts cannot erase this mapping.
- The same key/body returns the original job without a second run. The same key with a different body returns `409 IDEMPOTENCY_KEY_REUSED`.
- Clients use a new key for each new intent.
- The Gateway validates and forwards `X-Request-ID`. It derives the private actor ID from the verified token, never from a browser-supplied actor header.

### 1.4 CORS and rate limits

The Gateway allows only configured dashboard origins, never wildcard authenticated origins:

- **Methods:** `GET`, `POST`, `PUT`, `OPTIONS`.
- **Allowed request headers:** `Authorization`, `Content-Type`, `Idempotency-Key`, `If-Match`, `If-None-Match`, `Last-Event-ID`, `X-Request-ID`.
- **Exposed response headers:** `ETag`, `Location`, `X-Request-ID`, `Retry-After`, and rate-limit headers.
- **Protected REST/SSE connection attempts:** 100/minute per client IP, burst 20.
- **Admin trigger/cancel commands:** 10/minute per principal, burst 2. These requests consume both buckets; SSE frames consume no tokens.
- **Limit exceeded:** `429 RATE_LIMIT_EXCEEDED` with `Retry-After` and `X-RateLimit-Limit/Remaining/Reset`.
- Probe routes are outside business quotas. Limits are deployment-tunable.

## 2. Collection Querying

`GET /trends`, `/trends/{trend_id}/posts`, and `/pipeline/jobs` share these query rules:

- **Pagination:** `page[number]` defaults to 1 and must be ≥1. `page[size]` defaults to 20 and must be 1–100.
- **Page response:** `meta.page` contains `{number, size, total, has_next}`. An empty page has `data: []`; a page beyond the last page still reports the requested page number.
- **Sorting:** `sort` is a comma-separated list of public fields; `-` means descending. The server appends `id` as a unique tie-breaker.
- **Filtering:** Only the endpoint's listed `filter[...]` keys are accepted. `gte` and `lte` bounds are inclusive. Search is lexical, not semantic.
- **Sparse fields:** `fields[resource]` accepts only whitelisted public fields and must retain the stated identity fields.
- **Invalid queries:** Unknown keys/operators, invalid types/enums/ranges, contradictory dates, and unsupported fields return `400 INVALID_QUERY_PARAMETER`. `error.details` identifies the public parameter.

## 3. Shared Response and Error Contracts

### 3.1 Success

Every body-bearing JSON success uses `{"success":true,"data":...,"meta":...}`:

- `data` follows the endpoint schema below. `meta` is optional, except paginated responses require `meta.page`; include `meta.request_id` when request correlation is available.
- Request bodies have no shared wrapper. `204` and `304` have no body.
- A newly accepted job returns `202`, `PipelineJob` under `data`, and `Location: /api/v1/pipeline/jobs/{job_id}`.
- Resource GETs return `ETag` and `Cache-Control: private, no-cache`. Job/config ETags used by `If-Match` are strong.

```json
{"success":true,"data":{"id":"0199d9f0-8f33-7a2c-b4e1-1234567890ab","status":"QUEUED","progress_percent":0,"created_at":"2026-10-13T12:00:00Z","status_url":"/api/v1/pipeline/jobs/0199d9f0-8f33-7a2c-b4e1-1234567890ab","events_url":"/api/v1/pipeline/jobs/0199d9f0-8f33-7a2c-b4e1-1234567890ab/events"},"meta":{"request_id":"req-123"}}
```

### 3.2 Error

All JSON failures use `application/json` and the project envelope below:

- `error.code` and `error.message` are required.
- `error.details` is an optional array of `{field, message}` for actionable validation issues. `error.request_id` is optional when a valid correlation ID exists.
- Never include internal queries, stack traces, credentials, or raw source payloads.
- This is **not** RFC 7807/9457 Problem Details. Once an SSE stream has started, errors use a `stream.error` event instead.

```json
{"success":false,"error":{"code":"INVALID_QUERY_PARAMETER","message":"The query contains invalid values.","details":[{"field":"page[size]","message":"must be between 1 and 100"}],"request_id":"req-123"}}
```

### 3.3 Application error codes

| Code | HTTP | Trigger / client action |
| :--- | :---: | :--- |
| `MALFORMED_REQUEST` | 400 | Invalid syntax, unsupported media type, or unexpected body; correct request. |
| `INVALID_QUERY_PARAMETER` | 400 | Unsupported/invalid query; correct listed parameter. |
| `AUTHENTICATION_REQUIRED` | 401 | Missing/invalid token; obtain valid token. |
| `PERMISSION_DENIED` | 403 | Role disallows action; do not retry unchanged. |
| `TREND_NOT_FOUND`, `PIPELINE_JOB_NOT_FOUND` | 404 | Missing/inaccessible resource; refresh list. |
| `PIPELINE_ALREADY_RUNNING`, `PIPELINE_CANCEL_NOT_ALLOWED`, `IDEMPOTENCY_KEY_REUSED` | 409 | Active-run, state, or request-key conflict; inspect current job/intent. |
| `CONCURRENCY_CONFLICT` | 412 | Stale strong ETag; fetch and reconcile. |
| `VALIDATION_FAILED` | 422 | Well-formed JSON fails body/domain validation; correct `error.details`. |
| `PRECONDITION_REQUIRED` | 428 | Required `If-Match` absent; fetch ETag. |
| `RATE_LIMIT_EXCEEDED` | 429 | Bucket exhausted; wait for `Retry-After`. |
| `INTERNAL_SERVER_ERROR` | 500 | Unexpected failure; report request ID. |
| `DATABASE_UNAVAILABLE`, `PROCESSOR_UNAVAILABLE` | 503 | Required dependency unavailable; bounded retry. |

`SSE_REPLAY_UNAVAILABLE` and `SSE_INVALID_LAST_EVENT_ID` are `stream.error` event codes, not HTTP error responses after a stream is established. Do not retry a mutation automatically without its original idempotency key or a fresh state read.

### 3.4 Status and outcome rules

For protected JSON operations:

- `401`, `403`, `429`, and `500` can occur in addition to the endpoint-specific outcomes in §5.
- `503 DATABASE_UNAVAILABLE` applies to database-backed reads/writes; `503 PROCESSOR_UNAVAILABLE` applies to control operations.
- Invalid UUIDv7 path syntax returns `400 MALFORMED_REQUEST`; an unknown valid ID returns the relevant `404`.
- Authentication and authorization run before conditional read evaluation.
- `304`, `204`, SSE frames, and probe responses never contain either JSON envelope.

## 4. Conditional Requests and Compatibility

### 4.1 ETags and cache

ETag rules:

- Tags are opaque quoted values and change when the effective representation changes. Clients replay them verbatim.
- A collection validator covers its normalized query, authorization scope, selected fields, and representation version.
- A read-only ETag may be weak (`W/"..."`); jobs/configs that support mutation return strong tags.
- Authenticated GETs use `Cache-Control: private, no-cache`. SSE uses `no-cache, no-transform` and no ETag.

### 4.2 Conditional GET

All JSON GETs in §5 accept optional `If-None-Match`: current tag yields bodyless `304` plus current cache headers; otherwise `200` with the normal success envelope and ETag. A missing/inaccessible resource returns `404`, never a revealing `304`.

### 4.3 Conditional mutations

`POST /pipeline/jobs/{job_id}/cancel` and `PUT /configs` require the latest strong `If-Match` from their GET resource:

- Missing validator: `428 PRECONDITION_REQUIRED`.
- Stale, weak, or `*` validator: `412 CONCURRENCY_CONFLICT`.
- Matching job version in a non-cancellable state: `409 PIPELINE_CANCEL_NOT_ALLOWED`.
- Success: `200`, updated object, and new strong ETag.

Trigger creation uses `Idempotency-Key`, not `If-Match`.

### 4.4 Versioning

`/api/v1` is the major version:

- Additive optional fields/endpoints are compatible.
- Renaming, removing, changing requiredness/type/status semantics, or changing an enum's meaning requires a new major version.
- Adding enum values needs a client compatibility review. Clients should fall back to status and generic handling for unknown error codes.
- No endpoint is currently deprecated. A future removal needs a documented migration and notice; there is no current `Sunset`, `Deprecation`, or `410` response contract.

## 5. Endpoint Contracts

### 5.1 Inventory

All paths below are relative to `/api/v1` except the probes and private IPC. `A` means `analyst` or `admin`; `D` means `admin` only.

| Method | Path | Access | Source |
| :---: | :--- | :---: | :--- |
| GET | `/trends` | A | US-01/02, UC-05, FR-STA-001, FR-ERR-003 |
| GET | `/trends/{trend_id}` | A | US-03/04, UC-03/04/05, FR-EVT-005/006 |
| GET | `/trends/{trend_id}/posts` | A | US-01/03, UC-05 |
| GET | `/metrics/summary` | A | BO-02, FR-STA-003 |
| GET | `/pipeline/jobs` | A | BR-06, FR-UBI-001 |
| POST | `/pipeline/jobs` | D | UC-02, FR-EVT-002–007 |
| GET | `/pipeline/jobs/{job_id}` | A | BR-06, FR-UBI-001 |
| POST | `/pipeline/jobs/{job_id}/cancel` | D | BR-06, SAD control boundary |
| GET | `/pipeline/jobs/{job_id}/events` | A | FR-UBI-001, SAD progress boundary |
| GET, PUT | `/configs` | D | FR-EVT-001, FR-UBI-002 |
| GET | `/healthz`, `/readyz` | Public | SAD deployment probes |

For all collections, `sort` defaults to a deterministic order and page defaults are in §2. No endpoint accepts cookies or a JSON body except the two documented POST/PUT bodies. The four source names are `threads`, `tiktok`, `youtube`, `news`.

### 5.2 Trends and evidence

#### GET `/trends`

Purpose: paginated ranking and filtering; access A. Inputs are query-only:

| Query | Type; default/constraints |
| :--- | :--- |
| `filter[lifecycle_status]` | One of `EMERGING`, `SPIKING`, `PEAKED`, `DECAYING`, `ARCHIVED`. |
| `filter[platform]` | One or more comma-separated source names. |
| `filter[risk_level]` | One or more `LOW`, `MEDIUM`, `HIGH`. |
| `filter[first_detected_at][gte/lte]` | ISO 8601 UTC bounds, inclusive. |
| `filter[q]` | UTF-8 lexical query, 1–200 characters. |
| `sort` | `trend_score`, `velocity`, `first_detected_at`, `last_updated_at`, `id`; default `-trend_score,-last_updated_at,id`. |
| `page[number]`, `page[size]` | §2 defaults and bounds. |
| `fields[trends]` | Any `TrendListItem` field below; `id` mandatory. |

Responses: `200` returns `TrendListItem[]` plus `meta.page`; `304` means unchanged; invalid query returns `400 INVALID_QUERY_PARAMETER`. `ETag` and private cache headers apply.

Each `TrendListItem` requires:

- `id` (UUIDv7), `topic` (1–200 chars), `lifecycle_status`, and `risk_level`.
- `trend_score` (0–100) and `velocity` (-1..1).
- `source_distribution`: numeric 0–1 ratios for all four sources.
- `first_detected_at` and `last_updated_at` (UTC).

`id` breaks ties. Arbitrary database projection keys are not accepted.

#### GET `/trends/{trend_id}`

Purpose: complete trend and history; access A.

- **Input:** required UUIDv7 path `trend_id`; optional `If-None-Match` beyond §1.
- **Responses:** `200 TrendDetail`, `304` if unchanged, `400 MALFORMED_REQUEST` for invalid ID, or `404 TREND_NOT_FOUND` for unknown/inaccessible ID. `ETag` applies.

`TrendDetail` includes every required `TrendListItem` field, plus:

- `keywords`: ≤50 unique strings, each 1–64 chars.
- `recency`, `engagement_score`, `diversity_score`: numbers from 0–1.
- `post_count`, `engagement_total`: nonnegative integers.
- `intelligence` and `history` as defined below.

`intelligence` requires:

- `summary`: ≤3 nonempty strings, each ≤500 chars; this is the description, with no separate `description` field.
- `keywords`: same bounds as root `keywords`.
- `sentiment`: `positive|neutral|negative`.
- `sentiment_distribution`: `positive_ratio`, `neutral_ratio`, and `negative_ratio`, each 0–1 and totaling 1 within 0.000001.
- `content_type`: 1–64 chars.
- `recommendations`: required `marketing` and `social_management` arrays, each with ≤3 unique strings of 1–1000 chars. Either array may be empty.
- Optional `sentiment_confidence`: 0–1.

Root `risk_level` projects persisted intelligence risk; root `keywords` projects intelligence keywords. Every `history` item requires UTC `batch_timestamp`, `score` (0–100), and nonnegative `post_count` and `engagement_total`. Intelligence values are model estimates, not population statistics.

#### GET `/trends/{trend_id}/posts`

Purpose: paginated public evidence for one trend; access A.

- **Path:** required UUIDv7 `trend_id`.
- **Query:** `sort` allows `published_at`, `ingested_at`, `engagement_total`, `id` (default `-published_at,id`); page parameters follow §2. `fields[posts]` may select public fields below but must retain `id` and `url`.
- **Responses:** `200 RawPostEvidence[]` plus `meta.page`, `304` if unchanged, `400` for invalid query/ID, or `404 TREND_NOT_FOUND` for unknown/inaccessible trend. `ETag` applies.

Each evidence item requires:

- `id` (UUIDv7), `source` (four-source enum), and `external_id` (1–256 chars).
- `url` (URI ≤2048 chars), `author` (1–200 chars), and `title` (1–500 chars).
- `metrics` with nonnegative integer `views`, `likes`, `comments`, and `shares`.
- `published_at` and `ingested_at` (UTC).

Optional `content` is ≤5000 chars; optional `tags` is ≤50 unique strings of 1–64 chars. Credentials, private account identifiers, and raw internal payloads are never returned.

### 5.3 Metrics

#### GET `/metrics/summary`

Purpose: current overview and observed source health; access A. There are no query inputs or request body.

- `200` returns required UTC `as_of`, nonnegative `daily_ingested_items` and `active_trends`, `source_distribution` with a nonnegative integer count per source, and `scraper_health` with an entry per source.
- Each health entry requires `status` in `UNKNOWN|HEALTHY|DEGRADED|DOWN`. Optional UTC `last_success_at` is omitted until a successful poll is confirmed; a post event alone does not establish health.
- `304` means unchanged; database failure is `503 DATABASE_UNAVAILABLE`. `ETag` applies.

Example `data`:

```json
{"as_of":"2026-10-13T12:30:00Z","daily_ingested_items":2840,"active_trends":27,"source_distribution":{"threads":610,"tiktok":920,"youtube":780,"news":530},"scraper_health":{"threads":{"status":"HEALTHY","last_success_at":"2026-10-13T12:29:40Z"},"tiktok":{"status":"UNKNOWN"},"youtube":{"status":"HEALTHY","last_success_at":"2026-10-13T12:29:55Z"},"news":{"status":"DEGRADED"}}}
```

### 5.4 Pipeline jobs

`PipelineJob` is the job list/detail/create/cancel data shape:

- **Required:** `id` (UUIDv7), `status` (`QUEUED|RUNNING|COMPLETED|FAILED|CANCELLED`), `progress_percent` (integer 0–100), `created_at` (UTC), and relative `status_url`/`events_url` URIs.
- **Optional when applicable:** `current_stage` (1–100 chars), `batch_id` (UUIDv7), `sources` (1–4 unique source names), `error_code` (1–64 chars), sanitized `error_detail` (1–500 chars), and UTC `started_at`/`completed_at`.
- **Terminal values:** `COMPLETED` has progress 100. `CANCELLED` preserves observed progress and has `completed_at`.
- **Public transitions:** `QUEUED→RUNNING→COMPLETED|FAILED|CANCELLED`, plus `QUEUED→CANCELLED` or no-input `QUEUED→COMPLETED`. Terminal states cannot restart through the public API.

#### GET `/pipeline/jobs`

Purpose: list recent/active jobs; access A.

- **Filters:** `filter[status]` accepts one or more comma-separated job states; `filter[created_at][gte/lte]` accepts inclusive ISO 8601 UTC bounds.
- **Sort and page:** `sort` allows `created_at`, `started_at`, `completed_at`, `status`, `id` (default `-created_at,id`); page parameters follow §2.
- **Responses:** `200 PipelineJob[]` with `meta.page`, `304` if unchanged, `400 INVALID_QUERY_PARAMETER` for invalid query, or `503 DATABASE_UNAVAILABLE`. `ETag` applies.

#### POST `/pipeline/jobs`

Purpose: trigger one incremental batch; access D. Required header `Idempotency-Key` is a UUID string; body media type `application/json`, direct object (no wrapper). Every field is optional but unknown fields are rejected:

| Field | Type | Validation and default |
| :--- | :--- | :--- |
| `sources` | array of source strings | Unique, 1–4; default all four. |
| `batch_window_minutes` | integer | `15` or `30`; default `30`. |
| `max_items` | integer | 100–5000; default `5000`. |
| `reason` | string | If supplied, 1–200 chars. |

```json
{"sources":["threads","youtube"],"batch_window_minutes":30,"max_items":3000,"reason":"Reprocess the latest breaking-news window"}
```

Responses and edge cases:

- `202` returns `PipelineJob` with `Location`; the same key/body returns the original job.
- Missing/malformed idempotency header: `400 MALFORMED_REQUEST`. Invalid JSON fields/body: `422 VALIDATION_FAILED`.
- Active run: `409 PIPELINE_ALREADY_RUNNING`. Reused key/different body: `409 IDEMPOTENCY_KEY_REUSED`. Unavailable Processor/DB: `503`.
- With no eligible records, the accepted job records `started_at`, completes directly from `QUEUED` at progress 100, and records `completed_at`. It does not invent a manifest/`batch_id` or advance Kafka offsets.
- An empty scheduled tick creates no run.

#### GET `/pipeline/jobs/{job_id}`

Purpose: authoritative point-in-time snapshot; access A. Required UUIDv7 path `job_id`; optional `If-None-Match`. `200` returns `PipelineJob` and a strong ETag; `304` if unchanged; invalid ID `400`, unknown/inaccessible job `404 PIPELINE_JOB_NOT_FOUND`, DB unavailable `503 DATABASE_UNAVAILABLE`.

#### POST `/pipeline/jobs/{job_id}/cancel`

Purpose: cancel a queued/running job; access D.

- **Inputs:** required UUIDv7 path `job_id`, current strong `If-Match`, no body.
- **Success:** `200` returns updated `PipelineJob` and a new strong ETag.
- **Failures:** invalid ID `400`, missing job `404`, non-cancellable state `409 PIPELINE_CANCEL_NOT_ALLOWED`, missing/stale validator `428`/`412`, or Processor unavailable `503`.
- Repeated cancellation never creates another job.

#### GET `/pipeline/jobs/{job_id}/events`

Purpose: ordered job progress stream; access A.

- **Inputs:** required UUIDv7 path `job_id` and `Accept: text/event-stream`; optional `Last-Event-ID` formatted `<job_id>:<positive sequence>`.
- **Success:** `200` opens SSE with `Content-Type: text/event-stream`, `Cache-Control: no-cache, no-transform`, and `X-Accel-Buffering: no`.
- **Before stream start:** invalid ID `400`, missing job `404`, auth errors `401/403`, and Processor unavailable `503` use §3 JSON errors.
- **After stream start:** only §6 stream events carry errors. Disconnect does not cancel the job.

### 5.5 Configuration

Configuration contains no secrets. `GET` and `PUT` use the same closed object shape:

| Field | Type | Validation |
| :--- | :--- | :--- |
| `source_targets` | object | Required keys `threads`, `tiktok`, `youtube`, `news`; each is 1–100 unique absolute URI strings, each ≤2048 chars. |
| `source_rate_limits` | object | Required four source keys; each integer 1–1000. |
| `pipeline` | object | Required `batch_interval_minutes` (15 or 30), `min_cluster_size` (3–100), `min_samples` (1–100), `archival_after_hours` (72–720). |

Unknown keys at any level are rejected. The full object is required for `PUT`; no partial update semantics.

#### GET `/configs`

Purpose: return sanitized mutable settings; access D. No query/body. `200` returns the configuration object and strong ETag; `304` if unchanged; `503 DATABASE_UNAVAILABLE` if unavailable. Credentials, cookies, and provider keys never appear.

#### PUT `/configs`

Purpose: atomically replace mutable settings; access D. Required current strong `If-Match`; `application/json` body matching the full table above. Example:

```json
{"source_targets":{"threads":["https://www.threads.net/@example"],"tiktok":["https://www.tiktok.com/@example"],"youtube":["https://www.youtube.com/@example"],"news":["https://example.vn/rss"]},"source_rate_limits":{"threads":60,"tiktok":30,"youtube":60,"news":120},"pipeline":{"batch_interval_minutes":30,"min_cluster_size":15,"min_samples":5,"archival_after_hours":72}}
```

`200` returns the accepted sanitized configuration and new strong ETag. Malformed JSON is `400 MALFORMED_REQUEST`; invalid/unknown fields are `422 VALIDATION_FAILED` with field details; absent/stale ETag is `428`/`412`; DB unavailable is `503 DATABASE_UNAVAILABLE`.

### 5.6 Operational probes

| Operation | Access | Success | Failure |
| :--- | :--- | :--- | :--- |
| `GET /healthz` | Public | `200 {"status":"alive","service":"api-gateway"}` | `503` with minimal status. |
| `GET /readyz` | Public | `200 {"status":"ready","service":"api-gateway"}` | `503` with minimal status. |

No business envelope, cache, query, or body applies. Readiness checks MongoDB and private Processor control, not Kafka directly. Detailed infrastructure errors and secrets are never returned.

### 5.7 Private Processor IPC

The Gateway alone calls `http://processor:8000/internal` on the private Docker network:

- It sends a deployment service Bearer token and propagates `X-Request-ID`; browser CORS is disabled.
- The Processor validates service authentication.
- The Gateway applies user auth/roles and sanitizes private failures into §3 public errors.

| Private operation | Request | Processor response |
| :--- | :--- | :--- |
| `POST /internal/jobs/trigger` | Same validated trigger body, `Idempotency-Key`, trusted `X-Actor-ID` from verified principal. | Create/return `PipelineJob`; Gateway maps to public `202`. |
| `GET /internal/jobs/{job_id}/status` | UUIDv7 path, correlation ID. | `PipelineJob` snapshot. |
| `POST /internal/jobs/{job_id}/cancel` | UUIDv7 path, strong `If-Match`, empty body. | Updated job or state/version error. |
| `GET /internal/jobs/{job_id}/events` | UUIDv7 path, `Accept: text/event-stream`, optional `Last-Event-ID`. | Ordered SSE forwarded unchanged. |

Private JSON uses the same success/error envelopes, field names, statuses, and error codes. The Gateway verifies returned shapes. Internal credentials and raw errors never reach the browser. This table is the complete private operation inventory; no public retry endpoint exists.

### 5.8 Job recovery boundary

A permanently failed sealed batch preserves its job ID, manifest, `batch_id`, and uncommitted offsets:

- After repair, a deployment-only audited compare-and-set may reopen that same `FAILED` run as `RUNNING`. A mismatch stops recovery.
- This action is not exposed through HTTP and adds no client command.
- A public snapshot may later show the original run progressing after operator intervention.

## 6. Server-Sent Events

`GET /pipeline/jobs/{job_id}/events` is a progress view; `GET /pipeline/jobs/{job_id}` is the authoritative snapshot.

- A fetch-based SSE client supplies the Bearer header because native browser `EventSource` cannot.
- The Gateway preserves Processor event order and IDs, disables buffering, and closes only the subscription on browser disconnect.
- A stream for an already terminal job emits its terminal event and closes.

Each frame contains:

- `id: <job_id>:<sequence>` and `event: <name>`.
- A one-line JSON `data` value requiring `job_id` (UUIDv7), positive `sequence`, and UTC `occurred_at`.
- A connection recommendation of `retry: 5000`.

IDs increase per job and are forwarded without regeneration. Event-specific required fields:

| Event | Additional required fields | Semantics |
| :--- | :--- | :--- |
| `job.started` | `status=RUNNING`, `started_at` | Execution begins. |
| `job.stage_changed`, `job.progress` | `status=RUNNING`, `current_stage`, `progress_percent` | New stage/progress. |
| `job.completed` | `status=COMPLETED`, `completed_at` | Include `batch_id` for a sealed nonempty batch; omit it for no-input completion. |
| `job.failed` | `status=FAILED`, `error_code`, `error_detail`, `completed_at` | Sanitized failure. |
| `job.cancelled` | `status=CANCELLED`, `completed_at` | Explicit cancellation. |
| `heartbeat` | `server_time` | Transport liveness, no state change. |
| `stream.error` | `error_code`, `error_detail`, `retryable` | Flush then close stream. |

`status`, stage/progress, error fields, and timestamps use the `PipelineJob` types/bounds in §5.4. `retryable` is boolean; `server_time` is UTC. A heartbeat is emitted every 15 seconds; reverse-proxy read timeout is at least 60 seconds. Example:

```text
id: 0199d9f0-8f33-7a2c-b4e1-1234567890ab:13
event: job.progress
retry: 5000
data: {"job_id":"0199d9f0-8f33-7a2c-b4e1-1234567890ab","sequence":13,"occurred_at":"2026-10-13T12:15:30Z","status":"RUNNING","current_stage":"clustering","progress_percent":65}

```

Replay and reconnect rules:

- `Last-Event-ID` replays later events from a per-job buffer bounded by 15 minutes and 100 events. The first exceeded limit evicts the oldest events. Without this header, start at the current live position.
- A stale ID emits `stream.error` with `SSE_REPLAY_UNAVAILABLE`, `retryable:true`. A malformed, wrong-job, or future ID emits `SSE_INVALID_LAST_EVENT_ID`, `retryable:false`.
- The client fetches the job snapshot, clears the invalid/stale ID, reconnects, and deduplicates by full event ID.
- Terminal events are flushed before closing. Reconnecting to a terminal job returns its terminal event again.
- Transport reconnect uses the server's 5-second hint with exponential backoff capped at 30 seconds. A lost stream alone never implies job completion or cancellation.

## 7. Scope Boundary

The API has no uploads, outbound webhooks, or WebSocket interface. The public endpoint set is exactly the §5.1 inventory. Any later client-visible contract change needs requirement review and an API revision.
