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
- Authentication above is the intended access policy, not implemented middleware. The current User/Admin dashboard is for trusted internal deployment, has no login, and its workspace tabs do not enforce permissions.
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
| `SCRAPER_RUN_ALREADY_ACTIVE` | 409 | The source already has an unfinished run, including paused or pending-control states. | Poll the current run. |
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
    "interval_minutes": 30,
    "target_scope": "ALL"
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
- `target_scope` (`ALL`, `SEEDS`, `KEYWORDS`) selects the active targets each scheduled run polls, like a manual run. It is optional in requests (omitted or `null` means `ALL`); responses always carry it, and configs stored before it existed report `ALL`. News rejects `KEYWORDS` with `422 VALIDATION_FAILED` on `schedule.target_scope`.
- Root `is_enabled=false` blocks scheduled and manual dispatch. `schedule.is_enabled=false` blocks only automatic dispatch.

Every runtime override is optional. An absent override uses the scraper's environment default. Credentials, Kafka settings, file paths, session paths, headless mode, and browser-profile settings are never accepted.

| Source | Allowed optional runtime overrides |
| :--- | :--- |
| Threads | `seed_item_limit`, `keyword_item_limit`, `seed_timeout_seconds`, `keyword_timeout_seconds`, `poll_timeout_seconds`, `target_delay_seconds`, `download_images` |
| TikTok | `seed_item_limit`, `keyword_item_limit`, `seed_timeout_seconds`, `keyword_timeout_seconds`, `poll_timeout_seconds`, `target_delay_min_seconds`, `target_delay_max_seconds`, `download_images`, `fetch_transcript` |
| YouTube | `seed_item_limit`, `keyword_item_limit`, `seed_timeout_seconds`, `keyword_timeout_seconds`, `poll_timeout_seconds`, `request_timeout_seconds`, `target_delay_seconds`, `download_images`, `fetch_transcript` |
| News | `request_timeout_seconds`, `worker_count`, `item_limit_per_feed` |

Item limits and worker count are positive integers. Timeouts are positive finite numbers. Delays are nonnegative finite numbers, and a minimum delay cannot exceed its maximum.

`download_images` and `fetch_transcript` are strict optional booleans. Explicit `false` must be persisted and dispatched; omission inherits the startup environment (`MEDIA_ARCHIVE_ENABLED` or the source's `*_TRANSCRIPT_ENABLED`). For example, `runtime_overrides: {"download_images": false, "fetch_transcript": true}` is valid for YouTube. Clear either field to inherit again. Existing runs keep their accepted snapshot.

`download_images=false` skips downloading/storing images; existing remote image links and references remain in raw metadata. `true` archives them through configured S3/MinIO; a scraper without configured storage rejects the command before queue acceptance (`422 INVALID_TARGET` privately). `fetch_transcript=false` skips subtitle discovery/download entirely; `true` attempts existing subtitles without audio/video download. Missing subtitles remain an observed outcome, not a promise of coverage. News currently collects RSS text only, so both flags are unsupported; Threads supports only the image flag.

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
  "target_scope": "ALL",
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
- `target_scope` is `ALL`, `SEEDS`, or `KEYWORDS`; historical runs default to `ALL`.
- `status` is `QUEUED`, `RUNNING`, `PAUSE_REQUESTED`, `PAUSED`, `RESUME_REQUESTED`, `CANCEL_REQUESTED`, `COMPLETED`, `FAILED`, `CANCELLED`, `UNKNOWN`.
- `UNKNOWN` means the scraper accepted the command but its in-memory snapshot was lost or cannot be confirmed. It is not `FAILED`.
- `health_status` is `HEALTHY`, `DEGRADED`, `DOWN`, or `null`; it describes terminal collection coverage and is independent of execution status.
- `error`, when present, contains only `{code, message}` with sanitized bounded strings.
- A run contains aggregate counts only. Scraped items never appear in the run resource.

## 4. Public Endpoint Inventory

| Method | Path | Purpose |
| :---: | :--- | :--- |
| GET | `/api/v1/scrapers` | List source summaries, readiness, and latest runs. |
| GET | `/api/v1/scrapers/{source}/config` | Read one scraper configuration. |
| GET | `/api/v1/scrapers/{source}/runtime-config` | Read safe startup defaults from the scraper. |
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
| POST | `/api/v1/scrapers/runs/{run_id}/pause` | Request cooperative pause. |
| POST | `/api/v1/scrapers/runs/{run_id}/resume` | Resume a confirmed paused run. |
| POST | `/api/v1/scrapers/runs/{run_id}/cancel` | Cancel collection and flush completed items. |
| GET | `/healthz` | Report Backend process liveness. |
| GET | `/readyz` | Report readiness of Backend-owned dependencies. |

## 5. Public Endpoint Contracts

### 5.1 Scraper configuration

#### GET `/api/v1/scrapers`

Returns exactly four summary objects in Threads, TikTok, YouTube, News order. Each contains `source`, `is_configured`, `is_enabled`, `schedule`, `revision`, `service_status`, and `last_run`.

- `is_configured` is `false` if the source has no config document; `is_enabled`, `schedule`, and `revision` are then `null`. The entry remains present, readiness is still probed, and existing run history is retained. No default config is written.
- `service_status` is `READY`, `NOT_READY`, or `UNREACHABLE`, based on a bounded private probe. Failure of one scraper does not fail the whole response.
- Private `/readyz` probes run concurrently with the configured scraper request timeout. Service readiness is independent from the last run's `health_status`.
- `last_run` is the latest ScraperRun for the source or `null`.
- The endpoint accepts no query parameters or body. Success: `200` with an array. Invalid query: `400 INVALID_QUERY_PARAMETER`; unexpected body: `400 MALFORMED_REQUEST`; MongoDB failure: `503 DATABASE_UNAVAILABLE`.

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
    "interval_minutes": 30,
    "target_scope": "ALL"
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

- Success: `200` with ScraperConfig. A real change increments `revision` and updates `updated_at`; a semantic no-op preserves both. `null` and an empty runtime override object both mean inheritance. Explicit overrides remain distinct from inheritance, even when equal to today's defaults.
- The expected revision is checked before no-op comparison. A stale request still returns `409`, even if its values match the current configuration.
- Failures: `404 SCRAPER_NOT_FOUND`; `409 CONFIG_REVISION_CONFLICT`; `422 VALIDATION_FAILED`; `503 DATABASE_UNAVAILABLE`.

#### GET `/api/v1/scrapers/{source}/runtime-config`

Read-only admin control operation under the shared access policy. Required path `source` uses the source enum. No query parameters or body are accepted. The Backend calls the source's private `/internal/runtime-config` with its configured request timeout; MongoDB configuration is not required or modified.

Success: `200`, `Cache-Control: no-store`, with the project success envelope:

```json
{
  "success": true,
  "data": {
    "source": "news",
    "defaults": {"request_timeout_seconds": 20, "worker_count": 8, "item_limit_per_feed": 0},
    "observed_at": "2026-11-01T10:00:00Z"
  }
}
```

`defaults` contains exactly the option names allowed for this source in §3.1, with numbers for budgets and booleans for collection flags. Values come from the running scraper's validated startup environment, not hardcoded Backend defaults. News may report `item_limit_per_feed=0` for its inherited unlimited setting; explicit overrides still require a positive limit. `observed_at` is the Backend read time in UTC.

The UI combines saved overrides with these defaults to display next-run effective settings. Existing active runs retain their accepted settings snapshot. Clearing overrides means inheritance; resetting a form discards unsaved changes without issuing a PUT.

Failures: `400 MALFORMED_REQUEST` for body/query inputs; `404 SCRAPER_NOT_FOUND` for unsupported sources; `503 SCRAPER_UNAVAILABLE` for an unreachable/old scraper, a non-200 private response, or an incomplete/invalid projection. Failures never become guessed defaults or a demo fallback. Credentials, broker addresses, session paths, and browser settings are excluded.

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

The following dispatch endpoints share validation and response behavior:

| Endpoint suffix | `target_scope` | Selected active targets |
| :--- | :--- | :--- |
| `/runs` | `ALL` | Seeds and supported keywords. |
| `/runs/seeds` | `SEEDS` | Seeds only. |
| `/runs/keywords` | `KEYWORDS` | Keywords only; News returns `422 SOURCE_CAPABILITY_UNSUPPORTED`. |

- Requires `Idempotency-Key` UUIDv7 and no request body.
- Backend selects only the requested target groups. An empty selected group returns `409 NO_ACTIVE_TARGETS`; it never falls back to another group.
- Backend creates ScraperRun, then submits one complete private poll command. It never returns or stores scraped content through this endpoint.
- The same key, source, and target scope returns the original run with `200`, even after targets/config change. Reusing the key for another source or scope returns `409 IDEMPOTENCY_KEY_REUSED`. A new accepted run returns `202` with ScraperRun and `Location: /api/v1/scrapers/runs/{id}`.
- ScraperRun includes `target_scope`; historical runs without the stored field are returned as `ALL`. The frozen private target payload is unchanged and remains internal.
- Other failures: `400 MALFORMED_REQUEST`; `404 SCRAPER_NOT_FOUND`; `409 SCRAPER_DISABLED`, `NO_ACTIVE_TARGETS`, `SCRAPER_RUN_ALREADY_ACTIVE`, or `IDEMPOTENCY_KEY_REUSED`; `503 DATABASE_UNAVAILABLE` or `SCRAPER_UNAVAILABLE`.

Scheduled dispatch is deferred. Its planned behavior is to generate its own UUIDv7 command ID and record `trigger=SCHEDULED`. A disabled schedule creates no run.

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

The four scraper services expose the same routes on the private Docker network. Browser clients cannot call them. Service authentication is not implemented yet; deployment Bearer-token integration remains pending.

### GET `/internal/runtime-config`

Returns `200` with `{"source":"news","defaults":{"request_timeout_seconds":20,"worker_count":8,"item_limit_per_feed":0}}`, using the operational field mapping in §3.1 for each source. There is no request payload. Settings are projected from the immutable startup settings object through an allowlist, never by serializing the whole object. Process state or unavailable startup defaults return `503`; browser/Kafka readiness is not required to inspect defaults. This endpoint does not reload env files, change process settings, read MongoDB, or alter accepted commands.

### 6.1 POST `/internal/polls`

The implemented request replaces file-backed target-name selection; API startup does not read seed or keyword files:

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
- Effective options are frozen when accepted and do not change process defaults or the next poll. For TikTok, delay bounds are checked after merging overrides with environment defaults. News retains its environment convention `NEWS_LIMIT_PER_FEED=0` for unlimited work when the override is omitted; an explicit `item_limit_per_feed` must be positive.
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

Terminal `result` contains `health_status`, `targets_requested`, `targets_failed`, `items_published`, and nullable media counters. Raw items flow to Kafka only; image bytes are stored through S3 under [ADR-0009](adr/0009-s3-image-archive.md).

`PollSnapshot.progress` is null before a scraper reports progress, or an object containing `items_published` and the media counters while running. It does not imply terminal health. The backend copies non-regressing progress into public run `counts` without changing `targets_requested`; final `result` remains authoritative. Existing scrapers may omit `progress`.

The public run `counts` and terminal private `result` add these fields, each a nonnegative integer or null (legacy/unreported), never a fabricated zero:

| Field | Meaning |
| --- | --- |
| `media_discovered` | Observed image references, distinct by item/role/position within one poll. |
| `media_stored` | References backed by a confirmed object, including reuse. |
| `media_failed` | References whose download/archive failed after bounded retry. |
| `media_bytes_stored` | Bytes newly uploaded during this run; reused objects contribute zero. |
| `items_media_incomplete` | Items whose attachment observation is PARTIAL or UNKNOWN. |

`media_stored + media_failed <= media_discovered`. Image-only failures/incomplete observation yield `DEGRADED` while preserving items and do not inflate `targets_failed`. Archival is currently enabled for Threads, TikTok and YouTube; News media counters remain null. No OCR or separate media-retry API is exposed.

`FAILED` may include both `result` and `error`: interruption does not discard confirmed progress. `items_published` counts acknowledged raw events only, excluding pending delivery and health events. If raw publication succeeds but health publication fails, the result retains all acknowledged raw counts and execution fails with `PUBLISH_FAILED`. When raw delivery is uncertain, the count is the confirmed lower bound at failure, not a claim that no other records reached Kafka.

For News, a valid empty feed counts as collected. No successfully collected feeds means `DOWN`; a mix of success and failure means `DEGRADED`. `targets_failed` counts publishers with no successful feed, including discovery failures.

### 6.2 GET `/internal/polls/{poll_id}`

Returns the latest PollSnapshot. Unknown or evicted state returns `404 POLL_NOT_FOUND`. When Backend previously observed acceptance but can no longer retrieve the snapshot, it records the public run as `UNKNOWN` rather than inventing failure.

### 6.3 Scraper probes

`GET /healthz` reports process liveness. `GET /readyz` verifies the poll worker and Kafka publisher. These existing scraper responses remain outside the public Backend envelope.

## 7. Idempotency and State Rules

- At most one unfinished run exists per source, including paused and pending-control states.
- Backend persists the run before dispatch and updates it from PollSnapshot without storing scraped data.
- A confirmed private-command rejection marks the persisted run `FAILED`. Backend retries an ambiguous submission only with the same command ID; if acceptance still cannot be confirmed, it marks the run `UNKNOWN`.
- A scraper restart may erase its bounded in-memory poll history. Backend preserves the run and marks it `UNKNOWN` when the final outcome cannot be confirmed.
- `COMPLETED` means execution reached a terminal result; `health_status` may still be `DEGRADED` or `DOWN`.
- `FAILED` does not imply zero Kafka output. Backend preserves any returned result alongside the execution error.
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

Manual run persistence, dispatch, history, and background tracking are implemented. The Backend freezes targets and supplied overrides before dispatch, retries an ambiguous submission once with the same command, and reconciles persisted active runs after restart. Missing polls or prolonged loss of contact become `UNKNOWN`; transient polling failures retain the last confirmed state. `SCRAPER_REQUEST_TIMEOUT`, `SCRAPER_POLL_INTERVAL`, and `SCRAPER_UNAVAILABLE_TIMEOUT` configure these bounds.

Verified on 2026-11-01 with a real News RSS crawl: Backend POST returned `202`, the run completed `HEALTHY` with two new validated `raw-news` records and one `source-health` record in an isolated Kafka broker, and replay returned `200` with the original run. Other sources have automated contract tests; their authenticated live crawls were not repeated for this change.

Scheduling and Bearer-token validation remain pending. Processor and analytical APIs remain deferred.


## Điều khiển run — bổ sung 2026-11-09

Contract public/private, bảng trạng thái, acknowledgment và lỗi được quy định tại [scraper-run-control.md](scraper-run-control.md). Mỗi public action nhận body đóng `{"expected_control_revision":0}` và trả `202` cùng snapshot. `SCRAPER_CONTROL_CONFLICT` là lỗi `409` khi state/revision đã thay đổi. Run thêm `control_revision`, `control_action`, `control_requested_at`, `acknowledged_control_revision`; private snapshot thêm `snapshot_revision`, `control_revision`.

Private `PUT /internal/polls/{poll_id}/control` nhận `{"action":"pause","control_revision":1}`. `PAUSED` và `CANCELLED` chỉ xuất hiện sau xác nhận của execution; disable config không dừng run hiện tại. Cancellation không tự tạo source health và không đổi raw event schema.

## Backtest Series Configuration — added 2026-12-03

`POST /api/v1/admin/pipeline/backtests` creates a series in dev mode. The existing `parameters` object accepts flat overrides validated against the fields returned by `GET /api/v1/admin/pipeline/config`.

```json
{
  "name": "nov-seed-only",
  "from": "2026-11-01T00:00:00Z",
  "to": "2026-11-04T00:00:00Z",
  "step_hours": 6,
  "parameters": {
    "analysis_mode": "none",
    "data_sources": ["news", "facebook"],
    "discovery_scope": "seed_only",
    "min_cluster_size": 50,
    "detection.z_threshold": 6
  }
}
```

| Field inside `parameters` | Accepted values | Omitted value |
| --- | --- | --- |
| `analysis_mode` | `none`, `topics_only`, `full` | Inherit the current Processing configuration; older configuration defaults to `full`. |
| `data_sources` | A nonempty list of distinct source names: `threads`, `tiktok`, `youtube`, `news`, `facebook` | Inherit the current Processing configuration; absent source filtering means all sources. |
| `discovery_scope` | `all`, `seed_only` | Inherit the current Processing configuration; older configuration defaults to `all`. |

The dashboard sends explicit analysis and data selections, defaulting new series to `none`, all sources and `all` discovery. The mode controls LLM calls only: `topics_only` still computes trends, while skipping trend LLM briefings; `none` also ignores stored LLM topic judgements during detection. Explicit user controls remain effective.

`seed_only` requires seed discovery evidence in the stored corpus. An item with both seed and expanded discovery qualifies; missing seed provenance does not. Source and discovery filters apply before embedding/clustering and to the population used by trend calculations. Historical windows continue to use `published_at`, including backfilled posts collected later; this is not causal replay.

Creation returns `201` in the standard success envelope. Series responses retain `parameter_overrides` and add `parameters` (the complete effective Processing snapshot), `config_revision`, and `overrides` (before/after differences). Every run copies this snapshot and its provenance. Live config changes, pause/resume and server restarts do not change it. Legacy series without a snapshot pin one once when continued, preferring the last prior run's parameters.

Config field metadata supports `kind: "multiselect"` for `data_sources`; `options` enumerates valid source names and config values contain arrays. Invalid modes, sources, empty/duplicate source lists and invalid numeric overrides return `422 VALIDATION_FAILED`. Production rejects backtest routes with `403 DEV_MODE_REQUIRED`.

The snapshot fixes Processing parameters, not the input corpus or the worker environment. Warm-up and cached-only embedding execution are deferred.

### Processing run cluster map

`GET /api/v1/admin/pipeline/runs/{run_id}/cluster-map` uses the existing pipeline route authorization and success/error envelopes. It is read-only; a canonical UUID is required.

- `200`: `data` contains `run_id`, `clustering_method`, `projection`, optional `projections`, `created_at`, `total_documents`, `sampled_documents`, `max_points`, `lineage_available`, `points`, `clusters`, and `macro_clusters`. Read-time metadata includes `metadata_basis="run"`, `evaluated_at`, `matching_status`, `analysis_status`, and `trends_status`.
- Points contain `document_id`, finite `x`/`y` in `[-1,1]`, final `label`, `source`, preview of at most 120 characters, and optional `coarse_label`/`carved` lineage. Coordinates are display-only and identical between stage views.
- New maps prefer `projection="umap_2d"`; `projections` lists available layouts. Each point's optional `positions` maps `pca_2d` and `umap_2d` to `{x,y}`. Both layouts use identical sampled documents and labels. The Dashboard switches locally, defaults to UMAP, and uses PCA with an explanation if UMAP is unavailable. Legacy single-layout artifacts retain their original `x`/`y` behavior. UMAP failures preserve PCA rather than failing clustering.
- Cluster statistics describe the complete population; `sampled_size` describes only displayed points. `coarse_labels` preserves all origins after fragment merges. `coarse_label` is null when the cluster has several origins or historical lineage is unavailable.
- `topics` lists actual post-matching owners with `topic_id`, historical `topic_name`, member count `size`, and optional open `trend_id`/`trend_state`. Names/coherence/scope come from the latest `topic_analyses` record at or before the run evaluation time and recorded no later than the run finish; reused analyses retain their original `analysis_run_id`. Current Topic names, analyses and manual overrides are never substituted into a historical view. Missing history uses this run's cluster keywords and `name_source="keywords"`. Trend state comes from `trend_observations` of this exact run. Incomplete matching/analysis/evaluation phases do not expose later-phase metadata. A single owner is also exposed in the cluster's corresponding convenience fields. A split cluster never claims one owner.
- `404 CLUSTER_MAP_NOT_FOUND`: no saved map, including historical runs before backfill; Dashboard presents a quiet empty state.
- Invalid identifiers and storage errors use the existing pipeline `400`/`503` mappings.

Maps retain at most 2,500 points. Clusters with at most 80 members are retained completely when their combined population fits the budget; otherwise the budget is allocated proportionally within this priority tier. Remaining capacity is allocated proportionally among large clusters and outliers. Sampling uses the run seed and is reproducible. Historical backfill without replay exposes final membership only. `--replay-stages` must reproduce the exact stored partition (up to a bijective renumbering, including identical outliers) before writing lineage.


## Analytics list and detail reads (v0.9.12)

All routes below retain admin authorization and dev-only backtest namespace access. Collections are `topics` or `trends`.

| Method | Route | Result |
|---|---|---|
| GET | `/api/v1/admin/analytics/{collection}` | Summary rows for one DB-filtered page; no detail/evidence/history |
| GET | `/api/v1/admin/analytics/{collection}/{id}` | ID-scoped `{topics, trends, items, updated_at}` detail, independent of list navigation |
| GET | `/api/v1/admin/analytics/insights` | Global lifecycle/post/source/day counts, six largest topics, eight open trends and one rising highlight |

List query: `page[number]` (one-based, default 1), `page[size]` (10/25/50/100, default 25), `q`, `source`, `sort`, `domain`, optional dev `namespace`; topics also use `tab`, `activity` and open-trend `status`; trends use `status`, `risk`, `sentiment`, `label`, `from`, `to`. Calendar bounds use UTC+7. Unsupported/duplicate fields and invalid page arithmetic produce `VALIDATION_FAILED`. Sorting has a stable ID tie-breaker, but multiple requests are not a frozen database snapshot.

Response: `{success:true,data:[...summaryRows],meta:{request_id,page:{number,size,total_items,total_pages},counts:{EVENT,GENERAL,NOISE,UNANALYZED,HIDDEN}}}`. Topic tab counts apply the current filters except the selected category tab. Empty/out-of-range pages retain the matching total. Detail accepts only optional `namespace`; missing or cross-namespace records return `TOPIC_NOT_FOUND` (404). Read dependency failures return `DATABASE_UNAVAILABLE` (503). These authenticated endpoints use `Cache-Control: no-store`; service-side Redis caching is independent of HTTP shared caching.

The legacy `/analytics/snapshot` remains for the item-sample browser during migration; topic/trend lists and detail routes no longer call it. Insights uses a dedicated summary read. Mutations keep their current route contracts and invalidate related API cache results after successful persistence.
