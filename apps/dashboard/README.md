# Socitrend dashboard

One internal React/TypeScript/Vite application, with User and Admin workspaces.
There is no login or authorization boundary between the workspaces.

The English-only interface uses compact navigation, explicit labelled action
buttons, blue primary actions, semantic status colors, and distinct chart/source
colors. Original posts, topic/trend titles, keywords, and user-entered records
retain their language. A Vietnamese interface mode is deferred. Quotes and
promotional taglines are not part of the layout.

Platform SVG marks are bundled from [Simple Icons](https://github.com/simple-icons/simple-icons/tree/develop/icons)
for Threads, TikTok, and YouTube; RSS uses Lucide. No extra icon package is needed.
The comparison with SocialTrend and the limits of similarly named metrics are
recorded in [dashboard-reference.md](../../docs/dashboard-reference.md).

The Socitrend UI revision passed typecheck, ESLint, 36 unit/component tests, the
production Docker build, and nine browser acceptance tests. Final copy changes
were rechecked with the branding/action and theme/mobile tests. Reports are in
`/tmp/socitrend-ui/report` and `/tmp/socitrend-ui/final-report`; current screenshots
are in `/tmp/socitrend-ui/final-browser`.

## Delivery boundary

| Area | Data and behavior |
| --- | --- |
| User overview, Trend, Topic, item | Explicitly labelled synthetic demo data; search, filters, pagination, observations, analysis, evidence, and deep links work. |
| Scraper management | Live Go API by default: summaries, configuration, source-specific seeds, keywords, manual commands, and run tracking. |
| Pipeline | Live Go API: start ingest or reprocess runs, pause between steps, resume, cancel and retry; CI-style view of stages, steps and attempts with counters and sealed input; analysis documents with provenance back to raw observations. Demo mode simulates the same rules. |
| System | Backend readiness, theme, explicit data mode, and namespaced demo reset. |

`hybrid` mode uses the live scraper and pipeline clients and the demo analytical provider.
`demo` mode uses synthetic data everywhere and needs no backend. The header and
section badges identify the provider. A failed live request never falls back to
demo. Browser-stored mode preferences override the public runtime default.

The demo store preserves IDs across reloads and shares related Topic, Trend,
evidence, and item identities. Reset affects only `thesis.dashboard.demo.v3`; retired `v1`/`v2` stores are removed automatically.
It never deletes backend records. Demo pipeline runs and documents use the live API shape; demo runs advance one step every 1.5 s and follow the Backend's pause, cancel and retry rules; demo documents are derived from the demo items.

Click a scraper/evidence card or a row in scraper runs, pipeline runs/documents,
Topic, Trend, or item lists to open its detail page. Seed and keyword rows open
their editor. Native links and buttons retain their own actions and keyboard
access; selecting text does not open a record. Records highlight on hover/focus.
Record titles are the native detail links; duplicate Manage/View details buttons
and detail-only Actions columns are omitted. Run, Edit, and Enable/Disable actions
and links to related records or external sources remain available.
Navigation verification in Docker passed typecheck, lint, production build, 55
unit/component tests, all 24 browser cases, and the read-only deployed smoke
test. Coverage includes title keyboard access, independent actions, and removal
of redundant detail controls. Evidence: `/tmp/thesis-record-actions-20261102`.

## Run standalone demo

From the repository root:

```sh
docker build -t thesis-dashboard apps/dashboard
docker run --rm -p 127.0.0.1:3000:3000 \
  -e APP_DATA_MODE=demo thesis-dashboard
```

Open `http://localhost:3000`. The production runtime is non-root Nginx on port
3000. It resolves the API upstream only when requested, so demo mode works with
no backend container. SPA deep links return the application; missing assets and
API failures do not fall back to HTML.

## Run with the real scraper API

In `deploy/.env`, provide the existing infrastructure variables. For an existing
local MongoDB deployment, explicitly provision a dedicated server user once:

```sh
umask 077
docker exec -i deploy-mongodb-1 mongosh --quiet --file /dev/stdin \
  < deploy/scripts/provision-server.js >> deploy/.env
```

This operator command creates a user restricted to `trend_detection` and inserts
only missing source configs: enabled scrapers, disabled schedules, no overrides,
no targets. It preserves existing configs. It refuses to replace an existing user.
Keep the appended lines of the gitignored `deploy/.env` private; never print them or put
its URI into dashboard env. Existing installations can instead supply their own
authenticated `SERVER_MONGODB_URI` and database.

```sh
docker compose -f deploy/compose.yaml -f deploy/compose.override.yaml -f deploy/compose.dev.yaml \
  --profile dashboard --profile processor up --build -d
```

The `processor` profile adds the pipeline worker; provision its MongoDB user first
(`deploy/scripts/provision-processor.js`, see `apps/processor/README.md`). Since 2026-11-14 this deploy
stack on `:3090` is the only stack: the processor dataset stack (`:3100`) is no longer kept running.

Open `http://localhost:3090`. `DASHBOARD_PORT` changes the published loopback port.
`server-bootstrap` creates indexes and does not seed configs or targets. Provision
the four source configs explicitly as above; a missing
config remains visible in summaries and receives an honest setup state in the UI.
Bring up the required scraper services separately; the dashboard profile does not
start authenticated browser scrapers implicitly. For example, News can be started
with `--profile scrapers up --build -d news-scraper` using the same Compose file.
Select **Live scrapers** in the header if this browser previously used demo mode.
All displayed timestamps include the year and use `Asia/Ho_Chi_Minh`.

### Local wiring verification (2026-11-01)

The persistent deployment on port 3090 now proxies to the Go server and all four
updated scraper APIs. Backend MongoDB readiness and four private scraper readiness
probes passed. Source configs were explicitly provisioned at revision 1; target
lists and run history are empty. No test seed files were imported or new crawls
started. Add a real seed/keyword before submitting a manual run. Readiness does
not prove that a future platform crawl will succeed.

Docker verification: typecheck, lint, 43 unit/component tests, production builds,
and all 12 distinct browser cases passed. One existing Processor browser case
initially raced demo-store initialization; the helper now waits for the fixture,
and the targeted rerun passed. `e2e/deployed.spec.ts` is an opt-in read-only smoke
test (`DASHBOARD_DEPLOYED=1`) for real API reads and the live/demo boundary. It
does not mutate this deployment. Browser evidence is under
`/tmp/socitrend-wiring/final-report` and `/tmp/socitrend-wiring/final-browser`.

Schedule fields can be saved, but there is no scheduler yet. Use manual dispatch.
Run now lets Threads, TikTok, and YouTube select seeds + keywords, seeds only,
or keywords only. News uses seeds only. The selected scope is shown in history
and details; retry keys remain separate per scope. Failed runs can still show
confirmed published items and collection health.
Verified on 2026-11-02 in Docker: typecheck, lint, 49 unit/component tests,
production build, and all 15 browser acceptance tests passed. Cases include all
three scopes, per-scope retry identities, News-only seeds, and failed runs with
published output. Evidence is under `/tmp/thesis-run-scope-20261102`.
The updated local stack also passed the read-only deployed browser smoke test,
including scope controls and all four live runtime-config reads. Backend readiness
and four private scraper readiness probes passed. No new crawl was triggered.
Config Save is disabled until mutable values change. Reset changes restores the
last saved form; Clear overrides removes explicit overrides and is an unsaved
edit until Save. Backend and demo no-op writes preserve revision and update time,
while stale revisions still conflict.

Runtime fields show actual scraper defaults from the Backend's source-scoped
`runtime-config` endpoint plus saved next-run effective values. Demo mode clearly
labels its synthetic defaults. An unavailable/older scraper produces an explicit
error and unknown defaults; it is never replaced with guessed live values.
The config revision passed 42 unit/component tests and 11 browser tests in Docker,
including no-op saves, reset, override inheritance, conflict reconciliation, and
Backend-supplied defaults. Artifacts are in `/tmp/socitrend-config`.
Seed and keyword activation replaces deletion. News has no keyword API. Empty
runtime override fields are omitted; they do not send a zero or guess defaults.

Optional content offers On / Off / Inherit default for image downloads on the
three social sources and video transcripts on TikTok/YouTube. Saved flags apply
to new runs; image links remain in raw metadata even when downloading is off.
News RSS currently collects text only. The controls preserve explicit false,
support reset/inheritance, and report unknown defaults when a scraper is stopped.
Collection-control verification: 59 unit/component tests plus typecheck/lint and
one read-only browser test against the live deployment passed in Docker. The
browser test changed/reset drafts without saving config or starting a crawl.

Public runtime settings:

| Variable | Default | Purpose |
| --- | --- | --- |
| `APP_DATA_MODE` | `hybrid` | Default mode before a browser preference is stored. |
| `API_UPSTREAM` | `http://server:8080` | Nginx proxy destination; no credentials or arbitrary config text. |

The browser always uses same-origin `/api/v1/admin` and `/backend/readyz`; it never sees
MongoDB/Kafka addresses or service credentials. `/healthz` is the dashboard's own
liveness probe. Backend readiness does not prove Kafka or Processor health.

## Code map

- `src/app`: router, lazy route modules, layout, query cache, and preferences.
- `src/components`: labelled fields, accessible dialogs, tables, states, and charts.
- `src/features`: user analytics and admin scraper/Processor/system flows.
- `src/data`: public scraper DTOs/client and independent demo contracts/store.
- `src/lib`: nullable formatting, local time boundaries, validation, URL filters.
- `e2e`: deployed-browser acceptance and optional live News integration.

TanStack Query cache keys include the provider. Active run polling is 2 seconds;
summary polling is 10 seconds. Polling stops on unmount/hidden documents and
terminal runs. Manual mutation retries are explicit and retain their UUIDv7
idempotency key. Config revision conflicts preserve the unsaved draft and require
explicit comparison before using the new revision.

The package lock pins the reviewed dependencies. The `minimatch` override selects
11.0.1 to address [GHSA-g3hv-75wg-m249](https://github.com/advisories/GHSA-g3hv-75wg-m249)
in development tooling. It is verified with the current lint/test/build commands.
Types for analytical/Processor screens are frontend read models, not finalized
backend endpoints or algorithm-step enums. ADR-0006 remains the governing SPA
decision; no historical ADR was rewritten.

## Verify in Docker

```sh
docker build -f apps/dashboard/Dockerfile --target test -t thesis-dashboard-test .
docker run --rm --network none thesis-dashboard-test
docker build -f apps/dashboard/Dockerfile.e2e \
  -t thesis-dashboard-e2e apps/dashboard
```

Run the browser image on the dashboard's Docker network and supply its URL:

```sh
docker run --rm --network deploy_backend \
  -e DASHBOARD_BASE_URL=http://dashboard:3000 \
  thesis-dashboard-e2e npm run test:e2e -- e2e/dashboard.spec.ts
```

`e2e/live.spec.ts` requires `DASHBOARD_LIVE=1` and a disposable stack with empty
targets and provisioned source configs at revision 1. It writes real seed/keyword
records, updates News config to revision 2, and triggers a real RSS crawl capped
at two items. Use it only with a disposable database/broker, then validate the new
`raw-news` and `source-health` records against the shared contracts and run counts.

## Verified delivery — 2026-11-01

All checks ran in Docker against the production build:

- TypeScript, ESLint, 35 unit/component tests, and the Vite production build passed.
- Eight browser acceptance tests passed: navigation/deep links, URL filters,
  missing data, demo mutations, Processor attempts/checkpoints, theme, keyboard
  focus, mobile overflow, polling lifecycle, and explicit live API failures.
- A separate live browser test updated News config, created a News seed and a
  Threads keyword, then dispatched News through the real Go API. The run reached
  `COMPLETED / HEALTHY`, with one UUIDv7-keyed submission and two published items.
- Kafka contained two schema-valid `raw-news` events (offsets 0–1) and one
  `source-health` event (offset 0), matching the run counters. This used disposable
  MongoDB/Kafka and public VnExpress RSS, without modifying the deployed database.
- The server suite passed 96 top-level tests and 297 subtests with race detection,
  zero skips, and 89.0% statement coverage. Vet and production image builds passed.
- Full npm audit reported zero vulnerabilities. Compose configuration validation
  passed with dummy environment values and without reading real env files.

The live run ID was `01a1966f-d54f-7c50-abe1-d9f5e73b5cdd`. Local verification
artifacts are in `/tmp/thesis-dashboard-results`: `final-report/index.html`,
`final-browser/`, `live-report/index.html`, `kafka-evidence.json`, and
`server-tests.json`. These temporary artifacts are not required at runtime.

Authentication, automatic scheduling, real analytical APIs, and Processor execution
remain outside this delivery. No authenticated live crawl of the other three
platforms was required or claimed.

## Pause, resume and cancel runs (2026-11-09)

Run details provide Pause/Resume/Cancel with server-confirmed state and a cancel
confirmation dialog. Paused/pending runs keep polling while visible. Source
configuration links to its active run and prevents starting another one.
Published item counters remain visible after cancellation; disabled source
configuration does not prevent resuming an existing execution.

Docker verification passed typecheck, lint, all 67 unit/component tests, the
production build and 16 Chromium acceptance cases. Browser tests use isolated
HTTP doubles and include pending acknowledgment, resume, cancel confirmation,
source/run navigation, visibility polling and backend failure boundaries.
The live dashboard and backend were redeployed on 2026-11-09 and verified healthy. Threads, YouTube and News report READY; TikTok remains unreachable while its transcript job keeps the shared browser profile, as explicitly requested by the user. Contract and migration:
[run-control guide](../../docs/scraper-run-control.md). Evidence:
`/tmp/thesis-control-verification/`.

## Pipeline tab (2026-11-12)

`/admin/pipeline` shows stored volumes, the Kafka backlog (pending and expired events per topic partition, a warning when events expired before ingestion), the active run and run history, with **Run ingest** and **Reprocess…** (window and sources). `/admin/pipeline/runs/:id` is a CI-style view: Preprocessing and Processing stages (Processing shows "Not configured" until it has steps), one box per step with status, attempt and duration; selecting a step shows its counters and attempt history. Controls use the run's control revision: pause (takes effect after the running step), resume, cancel (confirmed) and retry for failed or unknown runs. `/admin/pipeline/documents[/:id]` browse documents and their provenance. Old `/admin/processor` links redirect.

Verified in Docker: typecheck, lint and 72 unit/component tests; 24 demo-mode browser cases (including start, pause at the boundary, resume, cancel, retry and document provenance); and a hybrid walk-through against the real worker and Backend on the 66,817-event dataset without console errors.

## Processing and live analytics (2026-11-12)

- The Pipeline tab shows the Processing steps (Embed documents, Discover topics, Evaluate trends) and adds **Evaluate at…** to run only Processing at a chosen time T (backtests). Runs created while the server has Processing disabled keep an empty "Not configured" stage.
- In hybrid mode the user pages (Overview, Trends, Topics, Items) read `GET /api/v1/admin/analytics/snapshot` through `useAnalytics()` (`src/data/analytics-api.ts`); demo mode keeps the synthetic store. Trend analysis stays empty until an LLM step exists.

Verified on 2026-11-12 in Docker: typecheck, lint, 74 unit/component tests, and 26 browser tests (1 skipped) including the new evaluate scenario.

## Topic-centric user pages (2026-11-13)

- Topics are the centre of the user workspace: the list shows keywords, size, source mix and a daily sparkline (largest first); the detail page shows posts per day by source, keyword weights, representative posts and a random sample for judging coherence. Overview ranks the largest topics and explains an empty trend list instead of showing zeros.
- Live data is the default and carries no badge; demo mode is flagged once in the top bar (hidden on phones, where the page heading flags it) and the data mode is changed in System. The context bar and top-bar mode selector were removed.
- Posts without a title (TikTok, Threads) show the opening of their text; metrics that were never observed are hidden rather than shown as "Not available".
- Admin fixes: Evaluate runs are labelled as such (overview card and run input panel), the document list defaults to the current preprocessing version, and the overview counts only current-version documents.
- The stylesheet is formatted one declaration per line and its type scale starts at 11px. The demo store moved to `thesis.dashboard.demo.v4` (topics gained keywords, size, sources, daily activity and member IDs).

- Admin, shared components: `Stat` shows label and value only (explanations sit in an info tooltip, short context in `note`, missing values as a small dash); `Badge` pairs every status with an icon; `Time` shows relative time ("25 min ago") with the absolute UTC+7 time on hover.
- Admin, Operations overview and Scrapers: one tile per source with a single verdict (`sourceHealth`: configuration and reachability first, then an active run, then the latest outcome), the posts of the latest run and three signal icons (service, configuration, collection health). The latest pipeline run is a strip of step icons beside the Kafka backlog and current document count; recent scraper runs are one line each.

- Admin, Scraper runs: the source is the row title (identifiers are secondary), with health, posts, duration and relative time; the detail page leads with posts published, a target success bar and a requested → started → finished stepper. Image counters appear only when reported; identifiers sit in a collapsed "Technical identifiers" block with copy buttons.
- Admin, Pipeline: stored data reads as a flow (raw observations → items → documents), the Kafka backlog as per-source bars (offsets collapsed), runs show a kind icon, a one-line output and the duration, steps carry icons, and step counters render as a grid.
- Admin, scraper configuration: fields are grouped (Status, Schedule, Optional content, Limits, Timeouts, Pacing) with icons; the default is the placeholder and a hint ("Default 100 · saved 200") appears only for saved overrides. Seed/keyword edit actions are icon buttons; enable/disable buttons keep their action colors.

Verified on 2026-11-13 in Docker: typecheck, lint, 84 unit/component tests, and 26 browser tests (`dashboard.spec.ts`, `navigation.spec.ts`, `run-controls.spec.ts`); admin and user pages have no horizontal overflow at 375px.
