# Server

The Go/Gin Backend is a modular monolith implementing five-source scraper control and scheduling,
pipeline orchestration, analytics/publication APIs, OIDC/access roles, SSE updates and backup control.
See the current [architecture](../../docs/03-architecture.md), [API reference](../../docs/04-api.md)
and [documentation index](../../docs/README.md).

The dated delivery/test notes below record historical baselines. Their old feature exclusions,
source counts and `/tmp` evidence paths are not the current feature matrix or fresh verification.
Use the current guides for behavior and `deploy/README.md` for the release's Compose service names.

## Local configuration

Copy the names from `.env.example` into the process environment. The Go binary
does not load `.env` files directly.

## Docker verification

```sh
docker build --target test -t thesis-server-test .
docker build -t thesis-server .
```

The model and service packages can be checked independently of HTTP/MongoDB.
From this directory, after building the test image:

```sh
docker run --rm --network none thesis-server-test \
  sh -c 'go test -count=1 ./internal/scraper/model ./internal/scraper/service && go vet ./internal/scraper/model ./internal/scraper/service'
```

For all integration tests, use a disposable MongoDB instance and pass
`MONGODB_TEST_URI` into the Go test container. Each test creates and drops its own
database. From this directory, after building `thesis-server-test`:

```sh
docker run --rm -d --name thesis-server-mongo-test mongo:7.0
docker run --rm --network container:thesis-server-mongo-test \
  -e MONGODB_TEST_URI=mongodb://127.0.0.1:27017 \
  thesis-server-test go test -count=1 -cover ./...
docker stop thesis-server-mongo-test
```

The repository tests cover BSON mapping, missing configs, stale revisions,
atomic revision increments, clearing runtime overrides, concurrent optimistic
updates, and database-unavailable classification.

Verified on 2026-10-31 with Go 1.27 and MongoDB 7 in Docker: all package tests
passed, all four MongoDB repository integration tests passed, `go vet ./...`
passed, and the production image built successfully. The integration tests use
an isolated database per case and include two concurrent writers competing on
the same expected revision. A production-image smoke test also returned `200`
from `/healthz` and `503` from `/readyz` while MongoDB was intentionally
unavailable.

## Seed channels

The implemented routes are GET/POST `/api/v1/admin/scrapers/:source/seed-channels`
and PUT `/api/v1/admin/scrapers/:source/seed-channels/:seed_channel_id`. Requests and
responses follow `docs/04-api.md`. List queries support active filtering,
pagination, and stable sorting. PUT preserves ID, source, and creation time;
`is_active=false` disables a seed without deleting it.

Before accepting seed writes, run the index bootstrap with the same MongoDB
environment as the server. Both containers must be on a network that can reach
the hostname configured in `MONGODB_URI`; the Compose network is normally
`deploy_backend`, where MongoDB is reachable as `mongodb:27017`:

```sh
cd deploy && docker compose run --rm server-bootstrap
```

This creates the seed, keyword, and run indexes idempotently, including unique
command IDs and one active run per source. Existing
duplicates make bootstrap fail; records are never deleted or auto-seeded.

Verified after the package refactor on 2026-11-01 in Docker with MongoDB 7:
56 top-level tests and 207 subtests passed with no skips using
`go test -race -count=1 -coverpkg=./... -coverprofile=... -json ./...`;
`go vet ./...` and `go build ./cmd/server ./cmd/bootstrap` also passed.
The race run used the cached Go 1.27.1/GCC
image plus the existing dependency cache, with module downloads disabled.
Statement coverage was 95.3% for the seed service, 96.9% for its DTO, 92.5% for
its handler, and 86.1% for its MongoDB repository. Tests cover all source config
shapes, strict query/body validation, normalization, immutable ownership/time,
concurrent duplicate inserts, index reruns and dirty-data failure, outages,
caller cancellation, and the production `app.New()` HTTP-to-MongoDB flow.

The production image built successfully. Its `/app/bootstrap` binary created
the index, POST returned `201` with a normalized target and `Location`, and GET
read the same seed back with page metadata. Temporary test containers were
stopped after verification. Authentication remains pending, including for the
new routes.

## Keywords

GET/POST `/api/v1/admin/scrapers/:source/keywords` and PUT
`/api/v1/admin/scrapers/:source/keywords/:keyword_id` implement the keyword contract.
Queries are trimmed, whitespace-collapsed, lowercased, and limited to 1–200 Unicode
characters. Each source owns its keywords; News returns
`422 SOURCE_CAPABILITY_UNSUPPORTED`. Inactive keywords still reserve their query.

POST assigns `origin.type=USER` and an explicit null `origin.topic_id`. PUT changes
only the query and activation state, preserving provenance even for stored Topic
keywords. Topic-derived creation remains part of the future Processor integration.
Lists support activation/origin filters, pagination, and stable sorting. Run the
bootstrap command above before accepting keyword writes.

Verified on 2026-11-01 in Docker with MongoDB 7: all 74 top-level tests and
253 subtests passed with no skips using `go test -race -count=1 -coverpkg=./...
-coverprofile=/results/coverage.out -json ./...`. `go vet ./...` and
`CGO_ENABLED=0 go build ./cmd/server ./cmd/bootstrap` passed. Keyword statement
coverage is 100% for model/service/DTO/routes, 96.2% for the handler, and 94.4%
for the MongoDB repository. Tests include normalized duplicate queries across
sources, racing inserts, immutable Topic provenance, filters/pagination, News
capability rejection, cancellation/outages, index reruns, dirty-data preservation,
and the production HTTP-to-MongoDB flow. Temporary test containers were stopped.

## Module structure

`internal/app` owns the shared MongoDB client and HTTP lifecycle. It calls
`scraper.NewModule()` and mounts the module once at `/api/v1/admin/scrapers`. Scraper
repository/service/handler construction lives in `internal/scraper/module.go`.
`Module.RegisterRoutes()` creates the `/:source` subgroup and aggregates resource
registration from the config, seed-channel, and keyword files in `http/router`.
Those files declare only their resource-relative routes; public URLs are unchanged.
The resource-route split was reverified with the same 56 top-level tests and
207 subtests, race detection, `go vet ./...`, and a `CGO_ENABLED=0` build of both
entry points in Docker with MongoDB 7; there were no failures or skipped tests.

Domain values and business errors live in `scraper/model`; services and their
repository interfaces share the corresponding service files in `scraper/service`;
persistence adapters live in `scraper/mongo`. HTTP is split into
`scraper/http/dto`, `handler`, and `router`.
Services call `github.com/google/uuid v1.6.0` directly for generation and parsing,
enforcing canonical lowercase UUIDv7 input and wrapping generation errors locally.
Resource timestamps remain service-owned; UUID generation uses the library clock.
After removing the UUID wrapper, all 74 top-level tests and 253 subtests passed in Docker with
MongoDB, race detection, vet, and both entry-point builds. `go mod verify` passed.

The child packages do not import the scraper composition root. Tests stay
beside the corresponding code. Module tests verify all twelve routes and reject
incomplete modules before registering any routes. See `docs/03-architecture.md`
for reading order.

## Run

### Manual scraper runs

- POST `/api/v1/admin/scrapers/:source/runs`: empty body and canonical UUIDv7
  `Idempotency-Key`; selects every active target, persists a frozen command, then
  submits to the scraper. New acceptance returns `202`; replay returns `200`.
- POST `/api/v1/admin/scrapers/:source/runs/seeds` and `/runs/keywords`: same headers
  and response, restricted to the selected active group. News rejects keyword
  dispatch with `422 SOURCE_CAPABILITY_UNSUPPORTED`. Empty selected groups never
  fall back to another group. `target_scope` is immutable run metadata and part
  of idempotency identity; legacy records without it read as `ALL`.
- GET `/api/v1/admin/scrapers/runs`: filtered, sorted, paginated history.
- GET `/api/v1/admin/scrapers/runs/:run_id`: execution detail with aggregate counters.
- GET `/api/v1/admin/scrapers/runs/:run_id/logs`: captured log lines of the run, pulled from the scraper poll on each tracker pass (ADR-0021). Same query as the pipeline logs endpoint, filter by `target`.

`internal/scraper/service/run_service.go` owns dispatch and reconciliation;
`remote/client.go` implements the private HTTP client. `Application.Run` starts the
tracker and stops it before disconnecting MongoDB. On restart it resumes active
runs from their stored command snapshots. Scraped content never enters MongoDB
through this service. Run bootstrap before accepting writes; four source configs
must be provisioned explicitly, as there is no config POST or automatic seeding.

Configure `SCRAPER_{THREADS,TIKTOK,YOUTUBE,NEWS}_URL`,
`SCRAPER_REQUEST_TIMEOUT=5s`, `SCRAPER_POLL_INTERVAL=2s`, and
`SCRAPER_UNAVAILABLE_TIMEOUT=2m` through environment variables. The last setting
measures loss of confirmed contact, not total crawl duration. Ambiguous submission
is retried once with the same payload, then stored as `UNKNOWN`; a missing private
poll or an expired loss-of-contact window also becomes `UNKNOWN`.

Verified on 2026-11-01 in Docker with MongoDB 7 and Go race detection: 92
top-level tests and 291 subtests passed with zero skips; total statement coverage
was 89.1% with `-coverpkg=./...`. Vet, production binary builds, and the Dockerfile
production image build passed. The new image returned ready status and read the
completed run with matching counters in a runtime smoke test.
The public HTTP integration test includes background completion without client
polling, immutable replay, target selection, active-run exclusion, and run history.
Separate tests cover concurrent commands, CAS, more than 100 targets, outages,
lost polls, confirmed rejection, and ambiguous retries.

Failed private snapshots may include a result. The server preserves acknowledged
raw counts and observed health alongside the failure, including timeout after
partial collection or a failed health publication. Publication counts exclude
unconfirmed records and may be a lower bound when delivery is uncertain.

A separate real integration run used the current server binary, current News
scraper source, disposable MongoDB and Kafka containers, and VnExpress RSS.
POST returned `202`, the run reached `COMPLETED / HEALTHY`, and Kafka contained
two new schema-valid `raw-news` records at offsets `0..1` plus one `source-health`
record at offset `0`. The run reported two published items; replay returned `200`
with the original run ID. Authenticated live crawls of other platforms were not
repeated. Test containers were stopped after verification.

### Start server

```sh
cd deploy && docker compose up -d server
```

Configuration comes from `deploy/.env` through `deploy/compose.yaml`; the server never reads a dotenv file.

The deployment probes are available at `/healthz` and `/readyz`.

## Scoped dispatch and interrupted-poll verification (2026-11-02)

Docker verification passed 105 top-level tests and 304 subtests with no skips,
race detection, vet, and both entry-point builds; total statement coverage was
89.3%. Public HTTP-to-MongoDB tests cover all three target scopes, scope-bound
idempotency, durable replay, News capability rejection, and failed snapshots
retaining published counts and health. Source groups not selected are never read.
Python verification passed 214 tests across shared code and the four scrapers,
including partial delivery, failed health publication, fatal collection outcomes,
and News feed coverage.

The local stack was updated after confirming no active polls. Server, dashboard,
News, TikTok, and YouTube images used their normal Dockerfiles. The Threads local
image reuses the previously running runtime and copies only current shared/Threads
source to avoid re-downloading unchanged browser dependencies; its temporary recipe
is `/tmp/thesis-run-scope-20261102/Threads.Dockerfile`. The normal Threads Dockerfile
is unchanged. Backend and four scraper readiness checks passed after rollout.

## Runtime configuration and unchanged writes

GET `/api/v1/admin/scrapers/:source/runtime-config` reads safe numeric/boolean startup defaults
from the corresponding scraper through a bounded private request. It needs no
configuration document and does not write MongoDB. An unavailable/older scraper
returns `503 SCRAPER_UNAVAILABLE`; credentials and process settings are never
forwarded. Scrapers and the server need rebuilding to expose the new route.

Collection overrides are `download_images` for Threads/TikTok/YouTube and
`fetch_transcript` for TikTok/YouTube. Explicit `false` persists and disables that
optional IO for the next command; clearing the field inherits env again. Image
links remain available when downloads are off. A configured storage adapter is
required to enable image downloads. News currently collects RSS text only.

PUT config still checks the expected revision. A semantic no-op preserves both
revision and update time; null and empty overrides both mean inheritance. Changes
still use an atomic revision filter and increment once. Stale no-ops conflict.

Docker verification passed 101 top-level Go tests and 301 subtests with race
detection and no skipped test cases, plus vet/build. Public router → service →
private HTTP tests cover invalid/missing defaults and unavailable sources. A
separate disposable Go/News/MongoDB HTTP smoke test read actual News process env
values (7-second timeout, 17 workers, unlimited inherited feed limit), preserved
revision 1 on no-op, incremented to 2 for a real change, and rejected stale no-op
with 409. This check did not start a scrape or write Kafka events.

## Dashboard summary verification

GET `/api/v1/admin/scrapers` has bounded parallel readiness checks. A missing config
stays in the four-source response with `is_configured=false` and null config
fields; one unavailable scraper does not fail the response. Database and caller
context failures remain explicit errors. Tests cover these cases through both the
service and public HTTP wiring.

After this endpoint was added, Docker verification on 2026-11-01 passed 96
top-level tests and 297 subtests with race detection, zero skips, and 89.0% total
statement coverage. Vet and production builds passed. The dashboard's separate
live browser test exercised config, seed, keyword, and News manual dispatch;
Kafka evidence and frontend checks are recorded in `../dashboard/README.md`.

## Cooperative run control (2026-11-09)

Existing runs accept revision-checked pause/resume/cancel through
`POST /api/v1/admin/scrapers/runs/{run_id}/{pause|resume|cancel}` with
`{"expected_control_revision":0}`. Durable intent precedes private delivery;
acknowledgment and ordered snapshots protect retries and concurrent tracker reads.
Paused and pending runs retain the source slot. Disabled sources can resume an
existing run. Cancellation flush failures remain `FAILED/PUBLISH_FAILED`.

See [the contract and offline migration runbook](../../docs/scraping.md).
`MIGRATE_RUN_CONTROL_INDEX=1` opts bootstrap into replacing the active-source
index only when there are no active runs and backend writes have been stopped.
Live rollout on 2026-11-09 migrated the index with no active runs and backend writes stopped. Backend, dashboard, Threads, YouTube and News were updated; all five containers are healthy. The 23-run history is retained. TikTok service startup is deferred by explicit user choice while its transcript job owns the browser profile; its new image is built.

Docker verification passed 114 top-level tests and 316 subtests with race
detection, real isolated MongoDB and no skips. Coverage includes public control
HTTP through MongoDB to private HTTP, competing intents, replay, offline index
migration, paused-source uniqueness, backend restart, missing scraper polls and
out-of-order snapshots. The final service check additionally rejects an
unversioned snapshot regressing a versioned run. `go vet ./...` and static builds
of server/bootstrap are part of this verification. Evidence is under
`/tmp/thesis-control-verification/`.

## Pipeline orchestration (2026-11-12, ADR-0011)

`internal/pipeline` owns `pipeline_runs` and orchestrates the Processor worker the same way the scraper module orchestrates scraper polls: the tracker (same `SCRAPER_POLL_INTERVAL`) records each job's `job_id` and input in MongoDB before `POST /internal/jobs`, reads `GET /internal/jobs/{id}`, dispatches the next step after a step completes and cancels through `PUT /internal/jobs/{id}/control`. It only reads the Processor-written data collections. `cmd/bootstrap` creates the run indexes (unique `command_id`, one unfinished run via a partial unique `lock` index).

| Endpoint | Purpose |
| --- | --- |
| `POST /api/v1/admin/pipeline/runs` | `Idempotency-Key` (UUIDv7) and closed body `{kind: INGEST\|REPROCESS, criteria?: {sources, last_seen_from, last_seen_until}}`. `202` new, `200` replay, `409 PIPELINE_RUN_ALREADY_ACTIVE`, `409 IDEMPOTENCY_KEY_REUSED` |
| `GET /api/v1/admin/pipeline/runs`, `/runs/{id}` | History (`filter[kind]`, `filter[status]`, paging) and one run with stages → steps → attempts, sealed input and control revision. `worked_ms` is how long its steps ran and `working_since` when the running one started; clients show their sum. Pauses and the time between a failure and its retry are not counted, so do not use `finished_at - started_at`. `GET /backtests` returns both summed over the runs of a series |
| `POST /api/v1/admin/pipeline/runs/{id}/pause\|resume\|cancel\|retry` | `{expected_control_revision}` compare-and-set; `409 PIPELINE_CONTROL_CONFLICT` on stale revisions or invalid transitions |
| `GET /api/v1/admin/pipeline/runs/{id}/logs` | Log lines the Processor stored for the run (ADR-0021): `after` (line id cursor), `step`, `level` (minimum: INFO, WARNING, ERROR), `limit` (1–1000, default 500); returns `{items, next}`. Lines expire after 14 days; a run keeps at most 5,000 INFO lines |
| `GET/PUT /api/v1/admin/pipeline/config`, `GET /api/v1/admin/pipeline/config/history` | Processing configuration new runs snapshot (v0.5 round 2): `fields` (editable keys, ranges), `values`, `revision`. `PUT {expected_revision, changes, note}` is compare-and-set (`409 CONFIG_REVISION_CONFLICT`); out-of-range values are `422`. **The first read seeds revision 1 from `PROCESSING_*`; after that the stored configuration wins and editing `PROCESSING_*` no longer changes new runs** (`PROCESSING_ENABLED` still switches the stage off). `POST /runs` accepts `parameters` to override keys for that run only |
| `GET/PUT /api/v1/admin/pipeline/schedule` | Automatic INGEST schedule (v0.6 round 0): `enabled`, `anchor_time`, `interval_minutes`, `timezone`, `revision`, `next_run_at` (null while disabled). `PUT {expected_revision, enabled, anchor_time, interval_minutes, timezone}` is compare-and-set (`409`); invalid values are `422`. The first read seeds revision 1 from `PIPELINE_INGEST_*` (empty interval seeds a disabled schedule). The scheduler reads it every 30 s, so changes apply without a restart; a slot due before the last change is skipped |
| `GET /api/v1/admin/pipeline/summary` | Observation/item counts, documents per version, latest and active run, and the Kafka ingest `backlog` |
| `GET /api/v1/admin/pipeline/documents`, `/documents/{id}` | Document list (`filter[source\|version\|flag\|run_id\|q]`) and detail with item and observation history |

Kafka offsets are not committed to a consumer group: each INGEST run seals its own half-open ranges and the next run continues from the last COMPLETED ingest run. The summary's `backlog` compares the worker's `GET /internal/watermarks` with those end offsets (same rules as SEAL_INPUT): `pending` events wait for the next run, `expired` events left retention before any run ingested them; `available: false` when the worker or Kafka cannot be read.

Rules: pause takes effect at the next step boundary; cancel stops the running job and ends the run; retry (`FAILED` or `UNKNOWN` runs) adds a new attempt to the step that did not complete, with the same sealed input; `CANCELLED` is final. A job the worker no longer knows becomes `UNKNOWN / JOB_LOST`; a worker that does not answer within `SCRAPER_UNAVAILABLE_TIMEOUT` makes it `UNKNOWN / WORKER_UNAVAILABLE`. Configuration: `PROCESSOR_URL` (default `http://processor:8000`), `PROCESSOR_REQUEST_TIMEOUT` (default `5s`).

Verified on 2026-11-12 in Docker with MongoDB 7: `go vet` and `go test -race -count=1 ./...` pass, including service tests (dispatch order, pause at boundary, resume, cancel running and paused runs, failure and retry, lost job, worker outage and busy worker, stale snapshots, idempotent create, single active run), MongoDB repository integration tests and handler tests. End-to-end runs against the real worker on the 66,817-event dataset are recorded in the processor README.

## Processing stage and analytics (2026-11-12, ADR-0012)

- `PROCESSING_ENABLED=true` adds the Processing steps to INGEST and REPROCESS runs (see "Step split" below) and enables `kind: EVALUATE` (`POST /api/v1/admin/pipeline/runs {kind:"EVALUATE", evaluated_at}`). Every threshold has a default in the code; the stored processing configuration wins once it exists.
- Parameters are copied into each run (`parameters`) and sent with every Processing job; retries reuse the snapshot.
- EVALUATE rejects a future `evaluated_at` (`422`), a time earlier than the last completed evaluation (`409 PIPELINE_EVALUATION_OUT_OF_ORDER`) and runs while Processing is disabled (`409 PIPELINE_PROCESSING_NOT_CONFIGURED`).
- `GET /api/v1/admin/analytics/snapshot` returns `{topics, trends, items, updated_at}` in the dashboard contract shape: the 300 most recently seen topics with their latest 24 observations, their trends, and evidence items built from observations. Each topic also carries `sources` (members per source), `daily` (members per publication day in Asia/Ho_Chi_Minh, counted from `topic_assignments` of the topic's `last_run_id`) and `representative_ids`/`sample_ids` (items nearest the centre and random members, up to 3 and 10). The Backend never writes these collections.

Verified on 2026-11-12: `go vet` and `go test -count=1 ./...` pass in Docker with MongoDB 7 (including analytics and pipeline repository integration tests); `go test -race ./internal/...` passes on the host.

## Step split and step-name migration (2026-11-15, ADR-0013)

- Steps: PREPROCESSING `SEAL_INPUT → STORE_OBSERVATIONS → BUILD_DOCUMENTS` (REPROCESS: `SEAL_INPUT → BUILD_DOCUMENTS`; EVALUATE: `SEAL_INPUT`), then PROCESSING `SELECT_DOCUMENTS → EMBED_DOCUMENTS → FILTER_OFF_QUERY → CLUSTER_DOCUMENTS → MATCH_TOPICS → REVIEW_TOPICS → ANALYZE_TOPICS → DETECT_TRENDS → UPDATE_TRENDS`. The step formerly named `INGEST` is `STORE_OBSERVATIONS`; the run kind `INGEST` is unchanged. `DISCOVER_TOPICS`, `EVALUATE_TRENDS` and `ANALYZE_TRENDS` are retired and only appear in older runs.
- A run's stages and steps are rendered from the steps stored when it was created, so older runs still show `DISCOVER_TOPICS` and its attempts.
- Retrying a run whose unfinished step is no longer defined returns `409 PIPELINE_STEP_RETIRED` instead of dispatching a job the worker would reject.
- `MIGRATE_PIPELINE_STEP_NAMES=1` opts bootstrap into renaming stored `steps.name` `INGEST` → `STORE_OBSERVATIONS` in `pipeline_runs`. It refuses while any pipeline run is unfinished, so stop backend writes first; re-running it is a no-op and `DISCOVER_TOPICS` history is left untouched. Example: `docker compose -f deploy/compose.yaml -f deploy/compose.override.yaml -f deploy/compose.dev.yaml run --rm -e MIGRATE_PIPELINE_STEP_NAMES=1 server-bootstrap`.

## System mode, Kafka read-point resets and backtest series (2026-11-23, ADR-0020)

- `APP_MODE` (`dev` or `production`, default `production`) is the system mode, separate from `APP_ENV`. `APP_VERSION` (default `dev`; compose sets it from Coolify's `TAG`) is the release the deployment runs. `GET /api/v1/admin/system/info` returns `{mode, version}`. Development-only routes answer `403 DEV_MODE_REQUIRED` in production mode.
- Kafka read-point resets (both modes): `POST /api/v1/admin/pipeline/offset-resets/preview` and `POST /api/v1/admin/pipeline/offset-resets` take `{target: time|earliest|latest, at?, reason?}` and return the offset per partition before and after; `GET /api/v1/admin/pipeline/offset-resets` lists the last 20. The worker resolves `at` with Kafka `offsets_for_times` (`GET /internal/offsets?at=`); `at` is when events entered Kafka, not when posts were published. The next INGEST run reads from the newest reset made after the last completed INGEST run finished, and the summary backlog uses the same read point. Creating a reset during an INGEST run is `409 PIPELINE_INGEST_ACTIVE`.
- Backtest series (dev mode only): `POST /api/v1/admin/pipeline/backtests {name, from, to, step_hours?}` (`step_hours` divides 24, default 6, at most 200 runs), `GET /backtests`, `GET /backtests/{id}`, `POST /backtests/{id}/pause|resume|cancel`. The tracker creates the series' EVALUATE runs one at a time (`trigger: BACKTEST`, `parameters.topic_namespace` = series name); the evaluation-order rule applies per namespace. `GET /api/v1/admin/analytics/snapshot?namespace=<series>` reads a series (dev mode only); without it the snapshot reads live data only.
- `cmd/bootstrap` also creates the `kafka_offset_resets` and `backtest_series` indexes.

## Manual topic and trend actions (2026-11-23, v0.4 round 3)

Humans can hide topics, dismiss trends and label trends. Nothing is hard-deleted: every action changes a stored state that has an inverse, and every action (including `PATCH /topics/{id}/category`, recorded as `set_category`) is appended to `manual_actions` with the changed fields before and after. Routes under `/api/v1/admin/analytics`, closed JSON bodies, `note` optional and at most 500 characters:

| Route | Body | Effect |
| --- | --- | --- |
| `POST /topics/{id}/hide` | `{reason, note?}`, reason `SPAM`, `DUPLICATE`, `OUT_OF_SCOPE`, `OTHER` | sets `topics.hidden = {reason, note, at}` (a second hide replaces it) |
| `POST /topics/{id}/unhide` | none | removes `topics.hidden`; `409` when the topic is not hidden |
| `POST /trends/{id}/dismiss` | `{reason, note?}`, reason `FALSE_ALARM`, `NOT_AN_EVENT`, `DUPLICATE`, `OTHER` | sets `status: DISMISSED`, `dismissed_by: USER`, `dismissal = {reason, note, at, status_before}` and the topic's `trend_blocked_until` to now + 7 days; `409` when the trend is `ENDED`, `ARCHIVED` or already `DISMISSED` |
| `POST /trends/{id}/restore` | none | restores `status_before`, removes `dismissed_by`, `dismissal` and the topic's `trend_blocked_until`; `409` unless `dismissed_by` is `USER` |
| `PUT /trends/{id}/label` | `{value, note?}`, value `CONFIRMED`, `FALSE_ALARM` or `null` | sets `trends.label = {value, note, at}`, or `null` to clear |
| `GET /actions?subject_id=` | | newest 50 actions, optionally of one topic or trend: `{id, subject, subject_id, action, reason, note, before, after, at}` |
| `GET /trend-labels.csv` | | `text/csv`, one row per labelled trend of every namespace: `trend_id, topic_id, title, status, label, note, labelled_at, namespace` |

Errors: `404 TOPIC_NOT_FOUND` / `404 TREND_NOT_FOUND`, `409 ANALYTICS_ACTION_CONFLICT`, `422 VALIDATION_FAILED` for an unknown reason, label or an over-long note, `400 MALFORMED_REQUEST` for invalid JSON or unknown fields. The snapshot keeps returning hidden topics and dismissed trends (the dashboard filters them) and adds `hidden` on topics and `dismissed_by`, `dismissal`, `label` on trends. The Processor reads `topics.hidden`, `topics.category_override` and `topics.trend_blocked_until` and never overwrites trends with `dismissed_by: USER`. `cmd/bootstrap` creates the `manual_actions (subject_id, at)` index. Without a replica set there is no transaction: the state change is written first and a failed history insert is reported as an error.
