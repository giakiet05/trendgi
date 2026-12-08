# Scraping and run control

Reviewed against the v0.9.13 source on 2026-12-08. This is an implementation guide, not a report of a new live crawl. Source-specific collection behavior is in [sources](sources.md); deployment commands are in [the deployment guide](../deploy/README.md).

## Ownership and data flow

The Go Backend owns source configuration, seeds, keywords, schedules and durable run history. Five Python services collect Threads, TikTok, YouTube, News and Facebook content. A scraper receives complete targets for one poll; it does not query MongoDB or own the long-lived schedule.

```mermaid
flowchart LR
    Admin[Admin web] -->|REST commands| Server[Go Backend]
    Server -->|Private HTTP commands and status| Scrapers[Python scrapers]
    Server -->|Configuration and run history| Mongo[(MongoDB)]
    Scrapers -->|Raw events and source health| Kafka[(Kafka)]
    Kafka --> Processor[Processor worker]
    Server -->|SSE change notifications| Admin
```

1. A manual request or a due schedule creates a durable run in MongoDB. The Backend snapshots targets and effective options before dispatch.
2. The Backend submits `POST /internal/polls` with a UUIDv7 command ID. New commands return `202`; identical effective replays return the existing poll. Reusing an ID for changed input conflicts.
3. The source collector parses posts, applies its collection limits and optional enrichment, and publishes raw events through the shared Kafka publisher.
4. The Backend tracker reads `GET /internal/polls/{poll_id}` and persists monotonic progress snapshots. The scraper's poll state and unpublished buffer are in memory.
5. The admin web refetches data on Backend SSE change notifications, with fallback polling. SSE is between web and Backend; scraper-to-Backend status remains private HTTP polling.

There is at most one active run per source; a paused run still holds that source's slot. Other sources can run independently. `202` acknowledges a command, not completed collection or persisted content.

## Publication and counters

Threads, TikTok, YouTube and Facebook use the shared `PollBatches` implementation. It flushes bounded buffers at collector-defined boundaries; the default batch ceiling is 50 items. A partial buffer can be flushed before it reaches that ceiling. News publishes each completed feed instead of buffering the whole run.

Each raw event is one Kafka message on `raw-{source}`. Image bytes belong in S3-compatible storage; events carry references and enrichment outcomes. Transcript, image and comment options are source-specific and can be disabled independently where supported.

`items_published` counts Kafka delivery acknowledgments. Parsing an item or calling `produce` does not increment a confirmed count. On a partial publication failure, the acknowledged lower bound is retained. An ambiguous failed batch is not blindly resent. A crash can lose unpublished in-memory work; this is not an exactly-once guarantee across restarts.

Deduplication within a poll does not prevent later polls from creating another observation of the same item. A terminal `source-health` event describes the observed poll outcome; it is not the progress transport. A cancelled poll does not imply that the source is down.

## Pause, resume and cancel

```text
RUNNING -> PAUSE_REQUESTED -> PAUSED -> RESUME_REQUESTED -> RUNNING
active state -> CANCEL_REQUESTED -> CANCELLED
```

- Pause is cooperative. The collector finishes the current safe operation before acknowledging `PAUSED`; it retains its execution, dedup state and buffers. Confirmed paused time is excluded from applicable run/target budgets.
- Resume continues the same execution. Disabling a source blocks new runs, not resumption of an existing paused run.
- Cancel stops new collection and attempts to flush completed work. A publish failure can end the run as `FAILED`; already acknowledged Kafka messages cannot be withdrawn. A cancelled run cannot resume.
- Scraper restart loses its in-memory poll. The Backend records an unknown/unavailable execution instead of silently starting another crawl. Backend restart can reconcile persisted runs with still-running scrapers.

Admin control routes are `POST /api/v1/admin/scrapers/runs/{run_id}/pause`, `/resume` and `/cancel`, with `expected_control_revision`. The Backend persists intent with compare-and-swap before forwarding it. A stale conflicting revision returns `409 SCRAPER_CONTROL_CONFLICT`.

Private control is `PUT /internal/polls/{poll_id}/control` with an action and monotonic `control_revision`. Snapshots have their own `snapshot_revision`. The Backend rejects older snapshots and does not confuse receipt of a control command with its effect: `PAUSED` or `CANCELLED` confirms the transition.

## Schedules and runtime configuration

Source schedules are implemented in the Backend. A due slot uses the same durable dispatch path and active-run protection as a manual request. Do not infer a successful crawl from an enabled schedule.

The Backend proxies `GET /internal/runtime-config` through the source-scoped admin API. Only allowlisted operational defaults are exposed. Missing defaults remain unavailable; secrets, browser profiles and infrastructure addresses do not become public configuration. Saved overrides affect new polls, not the running execution.

Production API targets live in MongoDB. The `seeds.json` and `keywords.json` files next to scraper code are CLI/reference inputs and do not describe the current deployment's active target set.

## Verification and recovery

Use each scraper's Docker test commands and the server's control integration tests. HTTP doubles verify command behavior; they do not prove that a platform will allow a future crawl. A useful live verification reconciles the final run state, acknowledged counters and actual Kafka records.

For an installation predating run-control revisions, the index bootstrap supports `MIGRATE_RUN_CONTROL_INDEX=1`. It requires a maintenance window with no active scraper runs and Backend writes stopped. This is an explicit upgrade operation, not a routine startup step. Persistent profiles must not be shared by competing browser processes.

## Implementation references

- [Shared buffering and enrichment](../apps/scraper/shared/src/scraper_shared/batches.py), [Kafka publisher](../apps/scraper/shared/src/scraper_shared/kafka.py).
- [Shared private API and control](../apps/scraper/shared/src/scraper_shared).
- [Backend run tracker](../apps/server/internal/scraper/service/run_service.go), [scheduler](../apps/server/internal/scraper/service/schedule_service.go).
- [Admin run view](../apps/admin-web/src/features/scrapers/runs.tsx), [API contract](04-api.md).
