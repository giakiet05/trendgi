# API Contract: Scraper Control Backend

> Status: In review<br>
> Updated: 2026-11-01<br>
> Sources: [SRS](02-srs.md), [SAD](03-architecture.md), [database design](05-database.md), and [ADR-0007](adr/0007-python-scraper-runtime-and-private-poll-control.md)<br>
> Canonical contract: this document; no separate OpenAPI source

## 1. Scope and Boundaries

This revision governs the Backend API required to configure and orchestrate the four scraper services. Processor, Topic, Trend, content-query, and dashboard-analysis endpoints are deferred until their service contracts are discussed.

- Public business routes use `/api/v1`, JSON, `snake_case`, and UTC ISO 8601 timestamps.
- All scraper-control routes share `/api/v1/scrapers`. Cross-source run history uses `/scrapers/runs`; source-specific dispatch uses `/scrapers/{source}/runs`.
- Supported sources are `threads`, `tiktok`, `youtube`, and `news`.
- Every business route requires `Authorization: Bearer <token>` with the `admin` role. Authentication implementation is outside this resource contract.
- `/healthz` and `/readyz` are public deployment probes outside `/api/v1`.
- Backend is the only MongoDB client in the scraper control plane. Scrapers never access MongoDB.
- Backend reads scraper configuration, seed channels, and keywords from MongoDB and sends complete target definitions in each private poll command.
- Scrapers publish collected items only to Kafka. No public or private HTTP response contains scraped items.
- Processor persistence begins after validation and preprocessing; it is outside this API revision.
- `seeds.json` and `keywords.json` are temporary development inputs, not the production source of truth.

### 1.1 Shared headers

| Header | Applies to | Required behavior |
| :--- | :--- | :--- |
| `Authorization` | All `/api/v1` routes | Required Bearer token with `admin` role. |
| `X-Request-ID` | All requests | Optional nonempty value up to 128 characters. Backend generates one when absent and returns it. |
| `Idempotency-Key` | Manual scraper-run creation | Required canonical UUIDv7. Backend uses it as the scraper `command_id`. |
| `Location` | Resource creation | Identifies the created seed channel, keyword, or accepted run. |

JSON request bodies are closed objects. Unknown fields return `422 VALIDATION_FAILED`. GET requests do not accept bodies.

## 2. Shared Response Contracts

### 2.1 Success envelope

Every body-bearing public success uses:

```json
{
  "success": true,
  "data": {},
  "meta": {"request_id": "req_01J..."}
}
```

- A single resource is returned as an object under `data`; a collection is returned as an array.
- Paginated collections include `meta.page` with `number`, `size`, `total_items`, and `total_pages`.
- `meta.request_id` is included when request correlation is available.

### 2.2 Error envelope

Clients branch on `error.code`; `message` is descriptive and may change.

```json
{  "success": false,
  "error": {
    "code": "VALIDATION_FAILED",
    "message": "The request contains invalid values.",
    "details": [{"field": "query", "message": "must not be empty"}],
    "request_id": "req_01J..."
  }
}
```

`details` is optional. Errors never expose stack traces, MongoDB queries, credentials, browser sessions, or raw scraper payloads. This envelope is not RFC 7807 or RFC 9457 Problem Details.

### 2.3 Application error codes

| Code | HTTP | Trigger | Client action |
| :--- | :---: | :--- | :--- |
| `MALFORMED_REQUEST` | 400 | Invalid JSON, invalid UUID syntax, unsupported media type, or unexpected body. | Correct the request. |
| `INVALID_QUERY_PARAMETER` | 400 | Unsupported or invalid pagination, filter, or sort parameter. | Correct the named parameter. |
| `AUTHENTICATION_REQUIRED` | 401 | Bearer token is absent or invalid. | Authenticate. |
| `PERMISSION_DENIED` | 403 | Token lacks the `admin` role. | Do not retry unchanged. |
| `SCRAPER_NOT_FOUND` | 404 | Source path is not one of the four supported sources. | Correct the source. |
| `SEED_CHANNEL_NOT_FOUND` | 404 | Seed-channel ID does not exist under the source. | Refresh the list. |
| `KEYWORD_NOT_FOUND` | 404 | Keyword ID does not exist under the source. | Refresh the list. |
| `SCRAPER_RUN_NOT_FOUND` | 404 | Run ID does not exist. | Refresh run history. |
| `DUPLICATE_SEED_CHANNEL` | 409 | `(source, target_key)` already exists. | Edit or reactivate the existing record. |
| `DUPLICATE_KEYWORD` | 409 | Normalized `(source, query)` already exists. | Edit or reactivate the existing record. |
| `CONFIG_REVISION_CONFLICT` | 409 | `expected_revision` is stale. | Fetch and reconcile the current config. |
| `SCRAPER_DISABLED` | 409 | A run was requested while the source config is disabled. | Enable the scraper or stop. |
| `NO_ACTIVE_TARGETS` | 409 | No active seed channel or supported keyword can be dispatched. | Activate at least one target. |
| `SCRAPER_RUN_ALREADY_ACTIVE` | 409 | The source already has a `QUEUED` or `RUNNING` run. | Poll the current run. |
| `IDEMPOTENCY_KEY_REUSED` | 409 | The key identifies another source or effective request. | Use a new key for new intent. |
| `SOURCE_CAPABILITY_UNSUPPORTED` | 422 | The source does not support the requested capability, such as News keywords. | Remove the unsupported operation. |
| `VALIDATION_FAILED` | 422 | A well-formed body violates field or domain rules. | Correct `error.details`. |
| `DATABASE_UNAVAILABLE` | 503 | MongoDB is unavailable. | Retry with bounded backoff. |
| `SCRAPER_UNAVAILABLE` | 503 | The selected scraper cannot accept or report a poll. | Inspect scraper readiness and retry later. |
| `INTERNAL_SERVER_ERROR` | 500 | Unexpected Backend failure. | Report the request ID. |

## 3. Resource Contracts

### 3.1 ScraperConfig

```json
{
  "source": "threads",
  "is_enabled": true,
  "schedule": {
    "is_enabled": true,
    "timezone": "Asia/Ho_Chi_Minh",
    "anchor_time": "06:00",
    "interval_minutes": 30
  },
  "runtime_overrides": {
    "seed_item_limit": 100,
    "keyword_item_limit": 1000
  },
  "revision": 3,
  "created_at": "2026-10-28T01:00:00Z",
  "updated_at": "2026-10-28T08:00:00Z"
}
```

Schedule rules:

- `timezone` is an IANA timezone and `anchor_time` uses local `HH:mm`.
- When enabled, the first daily run is at the anchor. Later runs add `interval_minutes` while still in that local calendar day. The sequence restarts at the next day's anchor.
- `interval_minutes` is a positive integer.
- Root `is_enabled=false` blocks scheduled and manual dispatch. `schedule.is_enabled=false` blocks only automatic dispatch.

Every runtime override is optional. An absent override uses the scraper's environment default. Credentials, Kafka settings, file paths, session paths, headless mode, and browser-profile settings are never accepted.

| Source | Allowed optional runtime overrides |
| :--- | :--- |
| Threads | `seed_item_limit`, `keyword_item_limit`, `seed_timeout_seconds`, `keyword_timeout_seconds`, `poll_timeout_seconds`, `target_delay_seconds` |
| TikTok | `seed_item_limit`, `keyword_item_limit`, `seed_timeout_seconds`, `keyword_timeout_seconds`, `poll_timeout_seconds`, `target_delay_min_seconds`, `target_delay_max_seconds` |
| YouTube | `seed_item_limit`, `keyword_item_limit`, `seed_timeout_seconds`, `keyword_timeout_seconds`, `poll_timeout_seconds`, `request_timeout_seconds`, `target_delay_seconds` |
| News | `request_timeout_seconds`, `worker_count`, `item_limit_per_feed` |

Item limits and worker count are positive integers. Timeouts are positive finite numbers. Delays are nonnegative finite numbers, and a minimum delay cannot exceed its maximum.

### 3.2 SeedChannel

```json
{
  "id": "019a0000-0000-7000-8000-000000000001",
  "source": "youtube",
  "target_key": "UCabsTV34JwALXKGMqHpvUiA",
  "display_name": "VTV24",
  "channel_config": {"group": "news"},
  "is_active": true,
  "created_at": "2026-10-28T01:00:00Z",
  "updated_at": "2026-10-28T01:00:00Z"
}
```

| Source | `target_key` | `channel_config` |
| :--- | :--- | :--- |
| Threads | Normalized profile handle | Must be `null` or omitted. |
| TikTok | Normalized profile handle | Must be `null` or omitted. |
| YouTube | Exact `UC` channel ID | Optional closed object containing optional string `group`. |
| News | Stable publisher name | Required NewsChannelConfig below. |

Target keys are trimmed before validation. Threads and TikTok accept handles
containing ASCII letters, digits, dots, or underscores; one leading `@` is
removed and the result is lowercased. YouTube IDs must contain `UC` followed by
22 letters, digits, `_`, or `-`; case is preserved. News publisher keys are
lowercased. Display names are trimmed and must not be empty.

NewsChannelConfig fields:

| Field | Type | Required | Rule |
| :--- | :--- | :---: | :--- |
| `publisher_id` | string | Yes | Nonempty stable publisher/domain identity. |
| `rss_index_url` | string or null | No | Absolute HTTPS URL without credentials. |
| `feed_urls` | array of strings | No | Unique absolute HTTPS URLs without credentials. |
| `default_timezone` | string or null | No | IANA timezone. |
| `feed_path_prefixes` | array of strings | No | Unique values beginning with `/`. |

News requires `rss_index_url`, at least one `feed_urls` entry, or both. `display_name` is the publisher display name.

### 3.3 ScraperKeyword

```json
{
  "id": "019a0000-0000-7000-8000-000000000002",
  "source": "threads",
  "query": "bigbang",
  "origin": {"type": "USER", "topic_id": null},
  "is_active": true,
  "created_at": "2026-10-28T01:00:00Z",
  "updated_at": "2026-10-28T01:00:00Z"
}
```

- Backend trims, collapses repeated whitespace, lowercases, then checks uniqueness and stores the query.
- Public creation always sets `origin.type=USER` and `origin.topic_id=null`; the client cannot supply `origin`.
- News does not support keywords.
- Topic-derived keyword creation is deferred to the Processor integration contract.

### 3.4 ScraperRun

```json
{
  "id": "019a0000-0000-7000-8000-000000000003",
  "command_id": "019a0000-0000-7000-8000-000000000004",
  "scraper_poll_id": null,
  "source": "threads",
  "trigger": "MANUAL",
  "status": "QUEUED",
  "health_status": null,
  "config_revision": 3,
  "requested_at": "2026-10-28T08:30:00Z",
  "started_at": null,
  "finished_at": null,
  "counts": {"targets_requested": 0, "targets_failed": 0, "items_published": 0},
  "error": null
}
```

- `trigger` is `MANUAL` or `SCHEDULED`.
- `status` is `QUEUED`, `RUNNING`, `COMPLETED`, `FAILED`, or `UNKNOWN`.
- `UNKNOWN` means the scraper accepted the command but its in-memory snapshot was lost or cannot be confirmed. It is not `FAILED`.
- `health_status` is `HEALTHY`, `DEGRADED`, `DOWN`, or `null`; it describes terminal collection coverage and is independent of execution status.
- `error`, when present, contains only `{code, message}` with sanitized bounded strings.
- A run contains aggregate counts only. Scraped items never appear in the run resource.

## 4. Public Endpoint Inventory

| Method | Path | Purpose |
| :---: | :--- | :--- |
| GET | `/api/v1/scrapers` | List source summaries, readiness, and latest runs. |
| GET | `/api/v1/scrapers/{source}/config` | Read one scraper configuration. |
| PUT | `/api/v1/scrapers/{source}/config` | Replace mutable scraper configuration. |
| GET | `/api/v1/scrapers/{source}/seed-channels` | List source seed channels. |
| POST | `/api/v1/scrapers/{source}/seed-channels` | Create a seed channel. |
| PUT | `/api/v1/scrapers/{source}/seed-channels/{seed_channel_id}` | Replace a seed channel. |
| GET | `/api/v1/scrapers/{source}/keywords` | List source keywords. |
| POST | `/api/v1/scrapers/{source}/keywords` | Create a user keyword. |
| PUT | `/api/v1/scrapers/{source}/keywords/{keyword_id}` | Replace a keyword's mutable values. |
| POST | `/api/v1/scrapers/{source}/runs` | Start a manual run using all active targets. |
| GET | `/api/v1/scrapers/runs` | List run history across sources. |
| GET | `/api/v1/scrapers/runs/{run_id}` | Read one run. |
| GET | `/healthz` | Report Backend process liveness. |
| GET | `/readyz` | Report readiness of Backend-owned dependencies. |

## 5. Public Endpoint Contracts

### 5.1 Scraper configuration

#### GET `/api/v1/scrapers`

Returns exactly four summary objects. Each contains `source`, `is_enabled`, `schedule`, `revision`, `service_status`, and `last_run`.

- `service_status` is `READY`, `NOT_READY`, or `UNREACHABLE`, based on a bounded private probe. Failure of one scraper does not fail the whole response.
- `last_run` is the latest ScraperRun for the source or `null`.
- Success: `200` with an array. MongoDB failure: `503 DATABASE_UNAVAILABLE`.

#### GET `/api/v1/scrapers/{source}/config`

- Path `source` is required and uses the source enum.
- Success: `200` with ScraperConfig.
- Failures: `404 SCRAPER_NOT_FOUND`; `503 DATABASE_UNAVAILABLE`.

#### PUT `/api/v1/scrapers/{source}/config`

```json
{
  "expected_revision": 3,
  "is_enabled": true,
  "schedule": {
    "is_enabled": true,
    "timezone": "Asia/Ho_Chi_Minh",
    "anchor_time": "06:00",
    "interval_minutes": 30
  },
  "runtime_overrides": null
}
```

| Field | Type | Required | Rule |
| :--- | :--- | :---: | :--- |
| `expected_revision` | integer | Yes | Positive current revision. |
| `is_enabled` | boolean | Yes | Root dispatch switch. |
| `schedule` | object | Yes | Complete schedule from §3.1. |
| `runtime_overrides` | object or null | Yes | Source-specific closed object from §3.1. |

- Success: `200` with the updated ScraperConfig and incremented revision.
- Failures: `404 SCRAPER_NOT_FOUND`; `409 CONFIG_REVISION_CONFLICT`; `422 VALIDATION_FAILED`; `503 DATABASE_UNAVAILABLE`.

### 5.2 Seed channels

#### GET `/api/v1/scrapers/{source}/seed-channels`

| Query | Type | Default and rule |
| :--- | :--- | :--- |
| `filter[is_active]` | boolean | Omitted means both states. |
| `page[number]` | integer | Default `1`; minimum `1`. |
| `page[size]` | integer | Default `20`; range `1..100`. |
| `sort` | string | `display_name`, `created_at`, or `updated_at`; prefix `-` for descending; default `display_name`. Backend appends `id` as a stable tie-breaker. |

Returns SeedChannel objects with page metadata. Invalid or unknown query parameters return `400 INVALID_QUERY_PARAMETER`. Other failures are `404 SCRAPER_NOT_FOUND` and `503 DATABASE_UNAVAILABLE`.

#### POST `/api/v1/scrapers/{source}/seed-channels`

```json
{
  "target_key": "theanh28entertainment",
  "display_name": "The Anh 28",
  "channel_config": null,
  "is_active": true
}
```

All four fields are required; `channel_config` may be `null` only where §3.2 permits it. Backend normalizes source-specific target keys before uniqueness checks.

- Success: `201` with SeedChannel and `Location`.
- Failures: `404 SCRAPER_NOT_FOUND`; `409 DUPLICATE_SEED_CHANNEL`; `422 VALIDATION_FAILED`; `503 DATABASE_UNAVAILABLE`.

#### PUT `/api/v1/scrapers/{source}/seed-channels/{seed_channel_id}`

Uses the same full body and validation as creation. `seed_channel_id` is UUIDv7. Source ownership cannot change.

- Success: `200` with the updated SeedChannel.
- Failures: `400 MALFORMED_REQUEST`; `404 SCRAPER_NOT_FOUND` or `SEED_CHANNEL_NOT_FOUND`; `409 DUPLICATE_SEED_CHANNEL`; `422 VALIDATION_FAILED`; `503 DATABASE_UNAVAILABLE`.

There is no delete endpoint. Set `is_active=false` to retain history without dispatching the target.

### 5.3 Keywords

#### GET `/api/v1/scrapers/{source}/keywords`

| Query | Type | Default and rule |
| :--- | :--- | :--- |
| `filter[is_active]` | boolean | Omitted means both states. |
| `filter[origin]` | string | `USER` or `TOPIC`; omitted means both. |
| `page[number]` | integer | Default `1`; minimum `1`. |
| `page[size]` | integer | Default `20`; range `1..100`. |
| `sort` | string | `query`, `created_at`, or `updated_at`; prefix `-` for descending; default `query`. Backend appends `id` as a stable tie-breaker. |

Returns ScraperKeyword objects with page metadata. News returns `422 SOURCE_CAPABILITY_UNSUPPORTED`. Invalid queries return `400 INVALID_QUERY_PARAMETER`; other failures are `404 SCRAPER_NOT_FOUND` and `503 DATABASE_UNAVAILABLE`.

#### POST `/api/v1/scrapers/{source}/keywords`

```json
{"query": "  BIGBANG  ", "is_active": true}
```

`query` is required and must contain 1–200 characters after normalization. `is_active` is required. The client cannot supply `origin`.

- Success: `201` with the normalized ScraperKeyword and `Location`.
- Failures: `404 SCRAPER_NOT_FOUND`; `409 DUPLICATE_KEYWORD`; `422 SOURCE_CAPABILITY_UNSUPPORTED` or `VALIDATION_FAILED`; `503 DATABASE_UNAVAILABLE`.

#### PUT `/api/v1/scrapers/{source}/keywords/{keyword_id}`

```json
{"query": "bigbang", "is_active": false}
```

Uses the same normalization as creation. `origin` and source ownership remain unchanged.

- Success: `200` with the updated ScraperKeyword.
- Failures: `400 MALFORMED_REQUEST`; `404 SCRAPER_NOT_FOUND` or `KEYWORD_NOT_FOUND`; `409 DUPLICATE_KEYWORD`; `422 SOURCE_CAPABILITY_UNSUPPORTED` or `VALIDATION_FAILED`; `503 DATABASE_UNAVAILABLE`.

There is no delete endpoint. Set `is_active=false` to retain history.

### 5.4 Scraper runs

#### POST `/api/v1/scrapers/{source}/runs`

- Requires `Idempotency-Key` UUIDv7 and no request body.
- Backend selects every active seed channel and supported active keyword for the source.
- Backend creates ScraperRun, then submits one complete private poll command. It never returns or stores scraped content through this endpoint.
- The same key and effective source returns the original run with `200`. A new accepted run returns `202` with ScraperRun and `Location: /api/v1/scrapers/runs/{id}`.
- Other failures: `400 MALFORMED_REQUEST`; `404 SCRAPER_NOT_FOUND`; `409 SCRAPER_DISABLED`, `NO_ACTIVE_TARGETS`, `SCRAPER_RUN_ALREADY_ACTIVE`, or `IDEMPOTENCY_KEY_REUSED`; `503 DATABASE_UNAVAILABLE` or `SCRAPER_UNAVAILABLE`.

Scheduled dispatch uses the same internal service operation, generates its own UUIDv7 command ID, and records `trigger=SCHEDULED`. A disabled schedule creates no run.

#### GET `/api/v1/scrapers/runs`

| Query | Type | Default and rule |
| :--- | :--- | :--- |
| `filter[source]` | string | One source; omitted means all. |
| `filter[status]` | string | Comma-separated run statuses; omitted means all. |
| `filter[trigger]` | string | `MANUAL` or `SCHEDULED`; omitted means both. |
| `page[number]` | integer | Default `1`; minimum `1`. |
| `page[size]` | integer | Default `20`; range `1..100`. |
| `sort` | string | `requested_at`, `started_at`, `finished_at`, or `status`; prefix `-` for descending; default `-requested_at`. Backend appends `id` as a stable tie-breaker. |

Returns ScraperRun objects with page metadata. Invalid queries return `400 INVALID_QUERY_PARAMETER`; MongoDB failure returns `503 DATABASE_UNAVAILABLE`.

#### GET `/api/v1/scrapers/runs/{run_id}`

`run_id` is UUIDv7. Returns `200` with ScraperRun, `400 MALFORMED_REQUEST`, `404 SCRAPER_RUN_NOT_FOUND`, or `503 DATABASE_UNAVAILABLE`.

The client polls this resource for progress. Scraper-run SSE, cancellation, and retry endpoints are outside MVP.

### 5.5 Probes

| Operation | Success | Failure |
| :--- | :--- | :--- |
| `GET /healthz` | `200 {"status":"alive","service":"server"}` | `503` only when the process cannot serve requests. |
| `GET /readyz` | `200 {"status":"ready","service":"server"}` | `503` when MongoDB or Backend initialization is unavailable. |

Probe responses do not use the business envelope. Individual scraper failure does not make Backend unready; it appears in `GET /api/v1/scrapers`.

## 6. Private Backend-to-Scraper Contract

The four scraper services expose the same routes on the private Docker network. Browser clients cannot call them. Service authentication will use a deployment Bearer token when the current private API is upgraded.

### 6.1 POST `/internal/polls`

The upgraded request replaces the current file-backed target-name selection:

```json
{
  "command_id": "019a0000-0000-7000-8000-000000000004",
  "targets": [
    {
      "kind": "SEED",
      "target_key": "theanh28entertainment",
      "display_name": "The Anh 28",
      "channel_config": null
    },
    {"kind": "KEYWORD", "query": "bigbang"}
  ],
  "options": {"seed_item_limit": 100, "keyword_item_limit": 1000}
}
```

Rules:

- `command_id` is UUIDv7.
- `targets` is a nonempty array of complete target definitions. Backend database IDs are not required by the scraper.
- `SEED` uses the source-specific shape in §3.2. `KEYWORD` contains only the normalized query and is invalid for News.
- `options` is optional. Omitted fields use scraper environment defaults.
- Reusing a command ID with the identical effective body returns the existing snapshot with `200`; reuse with a different body returns `409 COMMAND_ID_REUSED`.
- A new command returns `202`. Invalid source-specific targets return `422 INVALID_TARGET`; a full queue returns `409 SCRAPER_BUSY`; unavailable initialization returns `503 SCRAPER_NOT_READY`.

PollSnapshot remains:

```json
{
  "poll_id": "019a0000-0000-7000-8000-000000000005",
  "command_id": "019a0000-0000-7000-8000-000000000004",
  "source": "threads",
  "state": "RUNNING",
  "accepted_at": "2026-10-28T08:30:00Z",
  "started_at": "2026-10-28T08:30:01Z",
  "finished_at": null,
  "result": null,
  "error": null
}
```

Terminal `result` contains only `health_status`, `targets_requested`, `targets_failed`, and `items_published`. Raw items flow to Kafka only.

### 6.2 GET `/internal/polls/{poll_id}`

Returns the latest PollSnapshot. Unknown or evicted state returns `404 POLL_NOT_FOUND`. When Backend previously observed acceptance but can no longer retrieve the snapshot, it records the public run as `UNKNOWN` rather than inventing failure.

### 6.3 Scraper probes

`GET /healthz` reports process liveness. `GET /readyz` verifies the poll worker and Kafka publisher. These existing scraper responses remain outside the public Backend envelope.

## 7. Idempotency and State Rules

- At most one `QUEUED` or `RUNNING` run exists per source.
- Backend persists the run before dispatch and updates it from PollSnapshot without storing scraped data.
- A confirmed private-command rejection marks the persisted run `FAILED`. Backend retries an ambiguous submission only with the same command ID; if acceptance still cannot be confirmed, it marks the run `UNKNOWN`.
- A scraper restart may erase its bounded in-memory poll history. Backend preserves the run and marks it `UNKNOWN` when the final outcome cannot be confirmed.
- `COMPLETED` means execution reached a terminal result; `health_status` may still be `DEGRADED` or `DOWN`.
- A failed manual request is retried with the same idempotency key only when the caller intends the same logical run. A new intent uses a new key.
- Seed channels and keywords are deactivated, not deleted, so historical configuration references remain understandable.

## 8. Deferred Contracts

The following operations from the earlier draft are not governing contracts in this revision:

- Processor run creation, cancellation, progress events, and recovery.
- Topic, Trend, evidence-item, and metric queries.
- Topic-derived keyword creation.
- Scraper-run cancellation, retry, or SSE.

They require separate discussion after scraper-control Backend implementation.

## 9. Required Cross-Document Follow-up

Before Backend implementation is considered complete:

1. Add `UNKNOWN` to `scraper_runs.status` and add nullable `health_status` to the MongoDB schema.
2. Upgrade the shared scraper PollCommand from configured target names to the complete `targets[]` and optional `options` contract in §6.
3. Define the concrete Bearer-token validation mechanism before exposing `/api/v1` outside the trusted deployment boundary.
