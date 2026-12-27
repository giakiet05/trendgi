# YouTube scraper

Adapted from `experiments/youtube/youtube_experiment.py`, not rewritten as a browser collector. The module retains its original five seed channels alongside additional verified creators, uploads-playlist lookup/pagination, 50-ID detail batches, channel ownership check, duration conversion, thumbnail preference, and null-versus-zero counter semantics. Video details are hydrated per page so later failures can retain earlier observations. Production additions are keyword discovery, Kafka/JSONL output, the common private API, and environment budgets. No new SDK or third-party dependency is introduced; HTTP remains standard-library urllib.

## Layout

```text
youtube/
├── .env.example
├── pyproject.toml
├── Dockerfile
├── seeds.json
├── keywords.json
├── src/youtube_scraper/
│   ├── __init__.py
│   ├── __main__.py
│   ├── main.py
│   ├── config.py
│   ├── api_client.py
│   ├── collector.py
│   ├── parser.py
│   ├── service.py
│   ├── errors.py
│   ├── timeouts.py
│   └── api/
│       ├── __init__.py
│       ├── app.py
│       ├── routes.py
│       ├── schemas.py
│       └── worker.py
└── tests/
```

Responsibilities match News/Threads. `api_client.py` replaces Threads' browser dependency; `collector.py` discovers/hydrates videos, `parser.py` maps `trend_contracts`, and `service.py` owns a poll and publishing. The `api/` wrappers reuse `scraper_shared.api` queue/status/idempotency. The standalone image does not depend on News, Threads, or Playwright.

## Environment

Configure the ignored local `.env` as documented by `.env.example`. Compose injects it; application code does not open dotenv files. Keep `YOUTUBE_API_KEY` there, not in CLI arguments, HTTP requests, logs, or Git. Keep the file mode `600`. Docker's allowlist excludes environment files, tests, and collected data. HTTP errors are sanitized because their URLs can contain the key; redirects are blocked.

| Setting | Default | Meaning |
| --- | --- | --- |
| `YOUTUBE_SEED_LIMIT` | `100` | Maximum distinct candidate video IDs per channel |
| `YOUTUBE_KEYWORD_LIMIT` | `100` | Maximum distinct candidate video IDs per query; a search reads one page, so values above 50 act as 50 |
| `YOUTUBE_MAX_AGE_HOURS` | `168` | Seeds skip older uploads and stop paging (`OLDER_THAN_SINCE`); keyword search sends `publishedAfter`. `0` disables |
| `YOUTUBE_SEED_TIMEOUT_SECONDS` | `180` | Per-channel collection budget |
| `YOUTUBE_KEYWORD_TIMEOUT_SECONDS` | `300` | Per-query collection budget |
| `YOUTUBE_POLL_TIMEOUT_SECONDS` | `3600` | Global collection/inter-target-delay budget |
| `YOUTUBE_REQUEST_TIMEOUT_SECONDS` | `30` | Socket timeout, capped by remaining budget at request start |
| `YOUTUBE_DELAY_SECONDS` | `1` | Wait between targets |
| `YOUTUBE_SEARCH_ORDER` | `date` | Also supports relevance, viewCount, rating |
| `YOUTUBE_SEARCH_REGION` | `VN` | Optional search region parameter |
| `YOUTUBE_SEARCH_LANGUAGE` | `vi` | Optional search relevance-language parameter |

Limits are ceilings, not guarantees. Deleted/private/unavailable details can reduce the count. There is no age filter, persistent checkpoint, or local scheduler; Go owns scheduling. Environment changes require container recreation.

Monotonic budgets are checked across pages, videos, and response chunks. `TARGET_TIMEOUT` retains partial data, fails that target, and permits the next target within the global budget. Global timeout, invalid key, forbidden access, rate limit, and exhausted quota stop further targets. Partial observations are published before a fatal source error is re-raised. Health is DOWN or DEGRADED for failed coverage; only HEALTHY carries `last_success_at`. These are cooperative HTTP deadlines, not an OS watchdog. File writes and final Kafka delivery follow collection; Kafka has its own acknowledgment timeout.

## Collection and ownership

Seeds use `channels.list → playlistItems.list → videos.list`, as in the experiment. Keyword collection uses `search.list` with `type=video`, then the same detail mapper; search snippets are not treated as metric snapshots. Playlist pagination follows the response cursor even after an empty page, and rejects repeated cursors instead of looping. See the official [search reference](https://developers.google.com/youtube/data/reference/rest/v3/search/list) and [uploads reference](https://developers.google.com/youtube/data/reference/rest/v3/playlistItems/list).

Search has its own quota budget (100 `search.list` calls a day by default), so each keyword reads one page and a `429` is not retried. The server counts one call per keyword and stops at 90 a day ([ADR-0057](../../../docs/adr/0057-per-target-crawl-queue.md)). Check the effective project limits in Google Cloud. The scraper does not rotate keys, change collection methods silently, or retry quota failures indefinitely. Language is a relevance hint, not a Vietnamese-only guarantee or evidence of a trend.

`seeds.json` contains ten channels: the five experiment channels plus these creators. Channel IDs and accessible uploads were checked through the official YouTube Data API on 2026-10-25; each added channel had an upload within the preceding week. Groups are editable curation labels, not ownership identities or evidence of independent publishers.

| Added creator | Group | Public channel |
| --- | --- | --- |
| ACN | commentary | https://www.youtube.com/@acn2511 |
| Dương Dê | technology | https://www.youtube.com/@duongde_official |
| Ngô Đức Duy (Duy Thẩm) | technology | https://www.youtube.com/@duyyy.real.channel |
| Giang Ơi | lifestyle | https://www.youtube.com/@giangoi |
| The Present Writer | education | https://www.youtube.com/@thepresentwriter |

This is an initial curated sample, not representative coverage of Vietnamese social media. Keep cross-platform posts as distinct items; shared ownership or copied content does not constitute independent spread merely because platform/channel IDs differ. Processor-side consolidation remains outside this scraper.

`keywords.json` starts empty: configure queries there for backend commands or supply ad-hoc CLI queries. Topic selection stays outside the scraper.

A poll deduplicates by video ID across selected seeds/queries. Separate polls retain separate observations; Processor owns cross-poll consolidation and trend counting. Original publication time does not change on recrawl. Missing counters remain null, observed zero remains zero, and an all-missing metric set becomes a null snapshot. No MongoDB access is introduced.

Language identification and Vietnamese-only filtering belong to Processor, not this scraper. Region/language search parameters are discovery preferences, not proof that every raw record is Vietnamese. Report raw observations separately from language-qualified analysis items.

Raw observations go to `raw-youtube`, observed source outcomes to `source-health`. Optional mirrors are atomically written under ignored `tmp/<poll_id>/raw-youtube.jsonl` and `source-health.jsonl`. Records are buffered until collection ends; Kafka does not receive per-page progress.

## Private API

```text
POST /internal/polls
GET  /internal/polls/{poll_id}
GET  /healthz
GET  /readyz
```

```json
{"command_id":"01900000-0000-7000-8000-000000000001","targets":[{"kind":"SEED","target_key":"UCabsTV34JwALXKGMqHpvUiA","display_name":"VTV24","channel_config":{"group":"news"}}],"options":{"seed_item_limit":100,"request_timeout_seconds":30}}
```

Targets are complete `SEED` objects with exact channel IDs or `KEYWORD` objects with a query. A nonempty target array is required; the API never reads development target files. Optional per-poll `options` retain environment defaults for omitted fields, including the request timeout. Overrides do not change later polls. POST returns `202`; poll GET for status. The common implementation permits one running poll and one queued poll, rejects changed effective payloads for the same command ID, and retains bounded in-memory history. Use one Uvicorn process; restart loses queue/history. Internal REST is not public dashboard access and currently has no service-to-service authentication.

Probes/startup do not call YouTube or spend quota. Missing key blocks readiness/acceptance with 503. Nonempty key plus broker readiness does not prove Google will accept the key or grant quota; collection checks that.

## Docker build, test, and start

From the repository root:

```bash
docker build -f apps/scraper/youtube/Dockerfile -t thesis-youtube-scraper:test .
docker run --rm --network none --entrypoint python -v "$PWD/apps/scraper/youtube/tests:/tests:ro" thesis-youtube-scraper:test -m unittest discover -s /tests -v
mkdir -p apps/scraper/youtube/tmp
docker compose -f deploy/compose.yaml -f deploy/compose.override.yaml -f deploy/compose.dev.yaml --profile scrapers up -d --build youtube-scraper
```

Startup waits for commands; it does not crawl. The API is internal at `http://youtube-scraper:8000`. Kafbat at `http://localhost:8081` shows `raw-youtube` records. Offline tests use fake keys, API fixtures, and loopback HTTP only; they do not read `.env` or contact Google.

A small real smoke poll, without changing `.env` defaults:

```bash
docker compose -f deploy/compose.yaml -f deploy/compose.override.yaml -f deploy/compose.dev.yaml --profile scrapers run --rm --no-deps --entrypoint python -e YOUTUBE_SEED_LIMIT=3 -e YOUTUBE_KEYWORD_LIMIT=3 youtube-scraper -m youtube_scraper --target UCabsTV34JwALXKGMqHpvUiA --keyword 'trí tuệ nhân tạo' --output-dir /app/tmp
```

With explicit CLI `--target`/`--keyword`, only those selections run; without them, every configured seed/query runs. CLI queries can be saved in `keywords.json`; the API receives its targets directly from the backend and does not require these files. Automatic topic discovery remains outside the scraper.

## Verification, 2026-10-25

The canonical standalone Dockerfile built successfully. All 38 YouTube tests passed in Docker, including real loopback socket timeout/redirect behavior, pagination beyond one 50-item page, partial outcomes, credential-safe errors, private HTTP commands, and startup without consuming API quota. Regression passed 18 News tests, 60 Threads tests, and 10 shared tests: 126 total, zero failures.

Real source/broker smoke results:

| Poll | Scope | Acknowledged observations |
| --- | --- | --- |
| `01a17115-8620-73fd-ae9d-9ef020a005c2` | One seed plus one ad-hoc query, three videos each | 6 |
| `01a17117-6042-7652-b403-e9e15ee03533` | Actual HTTP command, one seed video | 1 |
| `01a17118-9dc2-76ce-aded-c5da84820fe2` | All five experiment seeds, three videos each | 15 |

All three polls were HEALTHY. HTTP probes returned 200, POST returned 202, GET reached COMPLETED, and replay returned the same poll with HTTP 200 without duplicate execution. These are bounded smoke runs, not full-volume benchmarks at the default 100/1,000 ceilings or evidence of a trend.

A consumer audit without offset commits validated all 22 `raw-youtube` observations and all source-health records in the broker, including the three YouTube health events. The two CLI JSONL mirrors contained 21 event IDs, all confirmed in Kafka; the remaining observation came from the HTTP poll. Raw records occupy partition 0 offsets 0–21 and represent 18 distinct videos. Repeated IDs across polls are intentional snapshots, not inflated distinct-video counts.

CLI mirrors/logs and the detailed report are under ignored `tmp/`. The temporary YouTube HTTP smoke server was stopped after verification; no persistent YouTube API service was left running. The earlier Threads crawl remains paused and was not resumed. The API key is stored only in the ignored runtime `.env`, not in Git, image layers, output records, or this report.

After expanding the seed list from five to ten channels on the same date, the Docker image was rebuilt and all 38 YouTube tests passed again. Poll `01a17123-7b68-74c2-930c-6f721ebc8182` collected one video from each of the ten seeds, returned HEALTHY, and wrote ten additional observations at `raw-youtube` partition 0 offsets 22–31. A read-only consumer audit confirmed every mirror event ID in Kafka without committing offsets. The mirror is `tmp/01a17123-7b68-74c2-930c-6f721ebc8182/raw-youtube.jsonl`. Default environment limits were not changed, and no persistent API server was started for this smoke run.

A subsequent bounded full run collected 1,000 seed observations (100 per channel), followed by 597 keyword observations for `iphone duo`; search stopped at NO_NEXT_PAGE. Both polls were HEALTHY. A read-only Kafka audit confirmed all 1,597 raw events and two health events; there were 1,586 distinct video IDs and 11 overlapping IDs between polls. Search includes non-Vietnamese content and is not a Vietnamese-qualified dataset. Detailed mirrors and statistics remain ignored under `tmp/full-20261025-uxevAj/`.

### Runtime defaults

`GET /internal/runtime-config` exposes only allowlisted numeric startup defaults to the Backend. It does not expose credentials, broker settings, or paths and does not change active runs. The public proxy and no-op update rules are defined in `docs/04-api.md`. Existing containers must be rebuilt to expose this route.

## Existing video subtitles

CLI and private-API polls enrich each new video before publishing it. Original
caption/description, discovery and metrics remain unchanged. `content.transcript`
is an additive optional raw-v2 field: status, observed language, nullable
`is_generated`, provenance, UTC `observed_at`, combined `text`,
and nullable `error_code`. Cue arrays and timings are not published or stored.
Older records and the other sources need no new field.

Only existing subtitles matching the configured language are fetched (Vietnamese by default). No audio/video download, ASR,
automatic translation or OCR is performed. Shared `transcripts/` owns text-only
HTTP, subtitle parsing, validation and optional-enrichment policy; the local
`transcripts.py` owns platform track discovery. Production imports no experiments.

Official Data API collection stays unchanged. Caption discovery uses a separate,
unofficial public player interface based on the transcript experiment; it can
change independently of Data API availability. An explicitly manual Vietnamese
track is preferred over unknown or automatic tracks.

Transcript deployment settings are read and validated once during API/CLI startup,
before Kafka/browser initialization. Each poll receives independent state with the
same frozen configuration. Invalid configuration fails startup with variable names,
without printing values. Update process environment and recreate/restart the scraper
to apply changes; no code rebuild is needed for configuration changes.

All controls use the `YOUTUBE_TRANSCRIPT_` prefix. See [.env.example](.env.example)
for the complete list and [configuration reference](../../../docs/03-architecture.md)
for units and validation. Enable, language, subtitle/socket timeout, publication
reserve, failure threshold, page/caption/event/cue/chunk limits, request headers,
allowed domains, manual-track preference and preferred format are configurable.
Defaults retain the previous behavior: Vietnamese, 20-second work budget,
15-second socket timeout and one-second publication reserve. Target/poll deadlines
still cap optional work. HTTP does not auto-retry.

`SUCCESS` requires actual parsed text. `NO_TRACKS_OBSERVED` describes observed
metadata, not proof that subtitles do not exist. `LANGUAGE_UNAVAILABLE` means
observed tracks did not match the configured language. `FAILED` retains a safe error code;
`SKIPPED` describes disabled, duplicate, exhausted-budget or circuit-open work.
A denial, rate limit, HTTP authentication failure or challenge stops optional requests for
the rest of the poll; the configured consecutive-failure threshold does the same (default 3). A new poll
gets fresh state. This never discards base items or changes discovery health.
An explicitly private video becomes `VIDEO_PRIVATE`: like `VIDEO_UNAVAILABLE`,
it skips only that video and does not count toward the source failure threshold.
An unexplained player-level `LOGIN_REQUIRED` becomes `VIDEO_LOGIN_REQUIRED`:
it does not stop the source immediately, but repeated failures still reach the threshold.
Neither is evidence that all public YouTube collection needs an account.
Inspect per-item outcomes in Kafka/JSONL; green crawl health does not imply that
every video has a transcript.

Default limits are 5 MiB for HTML/player responses, 2 MiB for subtitles, and
512 KiB for enriched events before image archival; each is configurable. Oversize enrichment is reported
as `FAILED/EVENT_TOO_LARGE`, without silently truncating text or dropping the
base item. Signed subtitle URLs, player client keys and page bodies are never
stored in events or logs.

Legacy experimental events containing `segments` remain readable; new events omit it.
The parser uses cues transiently to combine text, without persisting duplicate cue text.

YouTube also exposes `YOUTUBE_TRANSCRIPT_CLIENT_NAME`, `YOUTUBE_TRANSCRIPT_CLIENT_VERSION`,
`YOUTUBE_TRANSCRIPT_WATCH_URL` and `YOUTUBE_TRANSCRIPT_PLAYER_URL`. Endpoint URLs must be HTTPS, contain no
credentials/query/fragment, and match `ALLOWED_DOMAINS`. Provenance records the
configured player client, such as `youtube_player_android_caption_tracks`.

Each Data API batch (up to 50 videos) is enriched with `YOUTUBE_TRANSCRIPT_WORKERS`
concurrent fetches (default 4, maximum 16); items are still published in API order. Lower it if
polls start reporting `CHALLENGE` or `RATE_LIMITED`. The public player key is read from one watch
page and cached for the process lifetime; a player `HTTP_ERROR`/`ACCESS_DENIED` with a cached key
refetches it once.
