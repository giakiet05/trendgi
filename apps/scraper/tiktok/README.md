# TikTok scraper

Production packaging informed by the validated experiment paths in `experiments/tiktok/`:

- `tiktok_browser_search.py`: persistent browser, public profile/search URLs, exact video-link deduplication, creator ownership filtering, and pointer placement inside the scrollable results panel.
- Network diagnostics: profile pages load complete video items from `/api/post/item_list/`. Keyword collection defaults to Top (`/search`, `/api/search/general/full/`); an explicit Video-tab option uses `/search/video` and `/api/search/item/full/`. The collector captures the selected page's browser responses and cross-checks them against DOM video links instead of navigating directly to each detail document.

The creator oEmbed is not a silent fallback: the experiment only observed approximately 13 cards there. A CAPTCHA does not mean a source has no videos. No private API, Apify, proxy, automatic password login, new SDK, MongoDB client, or language classifier is introduced.

## Layout and responsibilities

```text
src/tiktok_scraper/
├── main.py          # One-poll CLI and explicit manual session setup
├── config.py        # Process environment and JSON seed/query validation
├── browser.py       # Service-lifetime BrowserRuntime, profile lock and human verification
├── browsing.py      # Bounded pauses, allowlisted navigation and owned-tab recycling
├── discovery.py     # Profile/search scrolling and exact video references
├── collector.py     # Response-item mapping and partial observation retention
├── responses.py     # Exact profile/search endpoint capture and denial detection
├── parser.py        # Experiment-derived metadata/metric mapping
├── service.py       # Poll-local dedup, raw/health publication and JSONL mirrors
├── errors.py        # Safe, actionable source failure codes
├── timeouts.py      # Monotonic target/poll budgets and bounded browser requests
└── api/             # Dependency composition and thin shared HTTP contract exports
```

`scraper_shared` owns Kafka publication, structured stdout logs, validators, the background worker, and HTTP schemas/routes. `trend_contracts` owns payload models/enums, schema versions, and topic names. Processor owns language detection, Vietnamese filtering, cross-poll consolidation, and trend processing.

## Configuration

The ignored `.env` and committed `.env.example` contain all runtime controls. The service reads process environment only; Docker injects the file. Public collection does not require username/password. When TikTok requires login or verification, the owner recovers the dedicated session manually.

- `TIKTOK_SEED_LIMIT=100`, `TIKTOK_KEYWORD_LIMIT=100`: independent per-target ceilings aligned with the other social scrapers, not guaranteed collection sizes.
- `TIKTOK_MAX_AGE_HOURS=168`: seed videos published earlier are dropped before transcript enrichment (`0` disables). Keyword results are kept regardless of age.
- `TIKTOK_KEYWORD_SEARCH_SURFACE=top`: select Top results and publish only response items matching canonical `/video/` links. Account and photo cards are excluded. Events record `search_top_web` and `search_general_full_api`; Top ordering/coverage differs from Video. Set `video` explicitly for the older route and provenance; there is no silent surface fallback.
- `TIKTOK_SEED_TIMEOUT_SECONDS=180`, `TIKTOK_KEYWORD_TIMEOUT_SECONDS=300`, `TIKTOK_POLL_TIMEOUT_SECONDS=3600`: discovery and response capture share each target's budget; the earlier global/target deadline wins.
- `TIKTOK_BROWSER_TIMEOUT_SECONDS=30`: cap individual browser waits/navigation by remaining budget.
- `TIKTOK_MAX_SCROLLS=200`, `TIKTOK_NO_PROGRESS_CHECKS=6`: bounded discovery stopping conditions.
- `TIKTOK_INITIAL_WAIT_MIN_SECONDS`/`MAX`, `TIKTOK_SCROLL_WAIT_MIN_SECONDS`/`MAX`, and `TIKTOK_TARGET_DELAY_MIN_SECONDS`/`MAX`: controlled jitter ranges. The lower bound must not exceed the upper bound.
- `TIKTOK_SCROLL_DELTA_MIN=700`, `TIKTOK_SCROLL_DELTA_MAX=1400`: bounded scroll-distance range.
- `TIKTOK_HEADLESS=true`, `TIKTOK_CHALLENGE_WAIT_SECONDS=0`: default unattended runs fail explicitly when human verification is needed.
- `TIKTOK_DISABLE_GPU=false`: optional Chromium rendering workaround, not an access or CAPTCHA bypass. The desktop override enables it after a black-window incident; normal headless configuration is unchanged.
- `TIKTOK_SESSION_SETUP_TIMEOUT_SECONDS=300`: maximum explicit manual setup-window duration.
- Session/config paths and Kafka settings are listed in `.env.example`.

The CLI seed set retains the experiment's `vtv24news` and `linhbarbie`, then adds eight category-diverse Vietnamese creators listed by TikTok's 2026 awards announcement. A live all-seed poll is still the access/activity check; inclusion is not an editorial endorsement or a guarantee of permanent availability. `keywords.json` starts empty. Rebuild the image to update its CLI seed/query files; API targets arrive from the backend in each command.

The expanded 10-seed set was live-verified in poll `01a176f5-4574-7105-88f2-adb3c2ff2f02`: 975 unique items, all 10 profiles accessible, nine profiles at the 100-item ceiling, `vtv24news` stopping naturally at 75, and HEALTHY status. A subsequent `iPhone Duo` search with the 1,000-item ceiling stopped naturally at 341 unique results from 286 authors and also reported HEALTHY. Full selection evidence and broker offsets are recorded in `docs/sources.md`.

Only video URLs are currently collected. Photo-post extraction is not implemented. Collection has no publication-age or language filter; metadata is not inferred, unavailable fields stay null, and observed zero remains zero.

## Build, test, and start

Run from the repository root:

```bash
docker build -f apps/scraper/tiktok/Dockerfile -t thesis-tiktok-scraper:test .
docker run --rm --network none --entrypoint python -v "$PWD/apps/scraper/tiktok/tests:/tests:ro" thesis-tiktok-scraper:test -m unittest discover -s /tests -v
mkdir -p apps/scraper/tiktok/.session apps/scraper/tiktok/tmp
docker compose -f deploy/compose.yaml -f deploy/compose.override.yaml -f deploy/compose.dev.yaml --profile scrapers up -d --build tiktok-scraper
```

The default process is an internal API at `http://tiktok-scraper:8000`. It launches one persistent Chromium context at service startup but does not navigate to TikTok or crawl until a command arrives. The same context, cookies, storage, cache, and browser process are reused across independent seed and keyword polls until service shutdown; the runtime-owned page may be replaced at policy boundaries or during bounded recovery. Do not scale this process against a shared browser profile. One poll runs at a time, one additional command may wait, and later commands receive the shared busy response. The filesystem lock remains held for the service lifetime and rejects a separate CLI/browser process using the same dedicated profile.

| Endpoint | Purpose |
| --- | --- |
| `POST /internal/polls` | Accept UUIDv7 command with complete backend targets and optional poll overrides; return 202 |
| `GET /internal/polls/{poll_id}` | Poll execution state, final counters, or safe failure code |
| `GET /healthz` | Process liveness |
| `GET /readyz` | Worker/config/Kafka readiness, not a live TikTok session guarantee |

The shared API retains idempotent command replay and validation/conflict/busy responses. Browser work runs outside the request handler in the common worker. There are no schedule, log, login, or CAPTCHA HTTP endpoints. Schedules belong to the Go backend.

The API does not read `seeds.json` or `keywords.json`; those files remain CLI inputs. Each command requires a nonempty array of complete targets, for example:

```json
{"command_id":"01900000-0000-7000-8000-000000000001","targets":[{"kind":"SEED","target_key":"vtv24news","display_name":"VTV24","channel_config":null},{"kind":"KEYWORD","query":"iphone duo"}],"options":{"seed_item_limit":100,"target_delay_min_seconds":10,"target_delay_max_seconds":30}}
```

Omitted override fields retain environment defaults. Delay bounds are checked after merging, and settings are copied for each poll without changing the persistent browser or subsequent polls. Reusing a command ID with changed targets or effective options returns `409 COMMAND_ID_REUSED`.

A small live combined seed/search poll, without changing `.env` defaults:

```bash
docker compose -f deploy/compose.yaml -f deploy/compose.override.yaml -f deploy/compose.dev.yaml --profile scrapers run --rm --no-deps --entrypoint python -e TIKTOK_SEED_LIMIT=3 -e TIKTOK_KEYWORD_LIMIT=3 tiktok-scraper -m tiktok_scraper --target vtv24news --keyword 'iphone duo' --output-dir /app/tmp
```

With explicit targets/queries, only those selections run. Without them, all configured seeds and keywords run. Raw-item JSONL mirrors remain optional and CLI-only. Every poll writes a small target-attempt report to `TIKTOK_REPORT_ROOT/<poll_id>/target-outcomes.jsonl`; API polls do not mirror raw posts. Kafbat at `http://localhost:8081` exposes `raw-tiktok` and `source-health`.

## Manual recovery on a local Linux desktop

Use the optional `deploy/compose.tiktok-ui.yaml` override only on the local desktop where `DISPLAY` and `XAUTHORITY` are set. It mounts the X11 socket and Xauthority file read-only; it never prints or copies the authorization cookie. Do not grant broad `xhost +` access. The normal Compose service does not mount desktop access.

Do not run a second manual browser against the profile while the API service is alive. In visible mode, complete verification directly in the service-owned Chromium window; a challenge timeout fails only that poll and deliberately leaves the browser/page open for manual recovery and a later poll. The standalone setup command is only for periods when the API service is stopped:

```bash
docker compose -f deploy/compose.yaml -f deploy/compose.override.yaml -f deploy/compose.dev.yaml -f deploy/compose.tiktok-ui.yaml --profile scrapers run --rm --no-deps --entrypoint python tiktok-scraper -m tiktok_scraper --setup-session
```

Log in or verify manually if requested; close the setup browser when finished, or let its configured timer expire. The scraper does not assert authentication merely because a profile directory exists. Reusing one live context reduces browser restarts but does not guarantee that a later navigation will avoid CAPTCHA.

To resolve verification during API operation, start the service with both Compose files and send normal private poll commands. The UI override uses a 120-second human-verification wait, still bounded by each target's deadline. With a solver configured (below), the human wait is only the fallback.

## Automated CAPTCHA solving (ADR-0023)

The browser runs Patchright with Google Chrome by default (`TIKTOK_BROWSER_ENGINE=patchright`, `TIKTOK_BROWSER_CHANNEL=chrome`), which removes the automation signals that made TikTok show the slider on a fresh profile's first visit. A challenge that still appears is solved by `captcha.py`. The default `TIKTOK_CAPTCHA_SOLVER=local` answers rotate challenges inside the browser with a canvas edge match (no key, nothing leaves the machine) and, on rotate v2 where both layers turn, drags until the rendered relative rotation reaches the answer. With `TIKTOK_CAPTCHA_SOLVER` set to `eulerstream` or `sadcaptcha` and `TIKTOK_CAPTCHA_API_KEY` set, it reads the challenge images in the page, asks the provider (Euler Stream: multipart upload to `/tiktok/captchas/*` with an `x-api-key` header; SadCaptcha: base64 JSON with a `licenseKey` query) and drags or clicks the answer. `TIKTOK_CAPTCHA_API_URL` overrides the provider host and defaults per provider. Up to `TIKTOK_CAPTCHA_MAX_ATTEMPTS` challenges are answered, refreshing between failures; a provider 4xx stops at once. When they all fail, the page is reloaded for a new challenge with as many new attempts, `TIKTOK_CAPTCHA_RELOAD_ROUNDS` times (1 by default, 0 turns it off, editable per source on the admin web as `captcha_reload_rounds`). A challenge that seems to vanish while it renders is looked for again until its 20-second settle time ends; `captcha_settle_ended` logs why a wait ended. A panel that ran out of time (a message and two buttons, no picture) is logged as `captcha_expired`: the solver presses its refresh button and, when it stays expired, closes it and reloads the page, for at most two rounds; closing it never counts as solved. Logs record `captcha_solved`, `captcha_answer_rejected`, `captcha_attempt_failed` and `captcha_layout_unknown` with the challenge kind and attempt (plus the provider's short error message on rejected requests), never images, URLs or the key. Only when solving fails does the manual wait below apply.

## Remote CAPTCHA viewer on the server

The deployed service runs with `TIKTOK_REMOTE_DISPLAY=true` (ADR-0017): `docker/entrypoint.sh` starts Xvfb, x11vnc bound to localhost and a noVNC client on port 6080 before the API, and Chromium runs visibly on that virtual display. Open the viewer domain (behind Cloudflare Access), enter `TIKTOK_VNC_PASSWORD`, and complete any verification the solver could not clear in the scraper's own window. Locally `compose.dev.yaml` keeps this off.

## Failure behavior and verification

- `CHALLENGE_REQUIRED`: owner verification is needed; do not retry aggressively.
- `AUTH_REQUIRED`: manually recover login if the platform actually requires it.
- `CONTENT_UNAVAILABLE`: the profile page says the account is gone or private, or TikTok returned its videos under another handle. Check the seed, then rename or disable it.
- `SESSION_IN_USE`: another process owns the profile; do not delete its lock/profile.
- A 429 on a list request never discards the items received before it. The target completes when those items reach the age cutoff or the item limit, or when the page's own retry succeeded; `rate_limit_absorbed` logs it and the poll pauses for half of `TIKTOK_RATE_LIMIT_PAUSE_SECONDS=120`. A 429 on the next target too causes the full rest, which is the same length every time. After a full rest the tab is replaced without checking it, because a challenge left on it has expired by then. The pause counts in `rate_limit_pauses`, so the server also lengthens the delay of the next batch.
- `RATE_LIMITED`: the list ended in a 429 before that point; items already received are kept. Stop requests, honor `Retry-After` (seconds or HTTP date), and retry the same target at most once. If the server wait cannot fit the poll deadline or the retry is also limited, fail the poll without an early request.
- `ACCESS_DENIED_HTTP_403`: stop the entire poll on the first explicit document or item-response denial.
- `ACCESS_DENIED_HTTP_RESPONSE_FAILURE`: Chromium rejected a document before exposing its HTTP status; stop the entire poll rather than retrying.
- Target/item failures retain earlier parsed events and report DEGRADED/DOWN as appropriate. A fatal challenge/global timeout is reflected as a failed command, even if some raw events were preserved in Kafka.
- A missing response item is not silently converted to zero metrics. A mismatched video ID or creator is rejected.
- A managed target timeout may finish the command as COMPLETED with source health DOWN/DEGRADED. The backend must inspect `result.health_status` and counters, not treat every COMPLETED command as successful collection.
- Browser errors are sanitized; session cookies, passwords, HTML, and raw Playwright diagnostics are not logged.

Offline verification passed 59 tests in Docker, including response capture, explicit item-endpoint 403/429 handling, partial-item retention, a real loopback Chromium navigation timeout, bounded DOM/link probes, and opt-in rendering configuration. Do not describe the module as fully unattended or live-data verified until a real artifact and broker audit confirm collection after owner verification.

Real private HTTP smoke checks returned 200 for both probes, 202 for a new command, 200 for identical command replay, and 422 for an unknown target. Poll `01a17146-fa28-72bb-91e3-747d7df35972` reached COMPLETED with health DOWN, one failed target, zero items, and a logged TARGET_TIMEOUT under a 15-second seed budget. A read-only broker audit confirmed both live DOWN events at source-health offsets 19–20 and zero raw-tiktok observations. The temporary HTTP server and visible browser were stopped after verification. Details are in ignored `tmp/verification-report.md`.

Earlier owner-assisted polling discovered three seed links and three keyword links, but direct detail navigation failed and published zero raw observations. Isolation tests later showed that a manual click and a Playwright DOM click succeed while `page.goto()` to the same detail URL fails. The production collector therefore no longer performs detail-document navigation; it captures complete items from the profile/search responses already requested by the page.

The response-driven implementation was subsequently live-verified with two bounded visible polls. Poll `01a176ee-c6fc-77a5-9cbc-c570aaead431` produced three `linhbarbie` profile items and HEALTHY source status. Poll `01a176f0-3ae4-71b4-ae26-872121167bfc` produced three `iphone duo` search items and HEALTHY source status. Both JSONL mirrors contain the expected response-surface provenance, and Kafka `raw-tiktok` reached end offset 6 after the two polls. This proves the bounded profile/search path under the observed session; it does not guarantee future unattended operation or endpoint stability.

A larger combined poll, `01a176f2-29fe-7055-8673-d15b19b1a552`, then produced 25 profile items and 25 search items with 50 unique video IDs, complete metrics/publication timestamps, and HEALTHY status. Kafka `raw-tiktok` advanced by exactly 50 messages from end offset 6 to 56. This remains a bounded smoke test, not a sustained load test or a guarantee against future platform changes.

The service-lifetime BrowserRuntime passed 62 offline Docker tests. A visible API verification retained Chromium PID `517144` across a challenge timeout, manual recovery, seed poll `01a17722-2354-7652-8cef-76f8fb3a92c6`, and later keyword poll `01a17723-14c1-7460-a548-868e1528da94`. Both later polls independently published three items with HEALTHY status; Kafka `raw-tiktok` advanced from 1,372 to 1,378. The diagnostic service was then shut down normally, which is the intended point at which Chromium closes.

### Bounded long-running collection

Source-local policy is configured only through the process environment; no Backend or dashboard fields were added. All controls and defaults are listed in `.env.example`:

- `TIKTOK_PACING_ENABLED=true`: between targets, use the larger of command delay and a policy sample from `TIKTOK_PAUSE_MIN_SECONDS=30` to `MAX=60`. Scroll wait bounds are the larger of existing bounds and `TIKTOK_PACING_SCROLL_WAIT_MIN_SECONDS=3` / `MAX=6`. Setting pacing false disables these floors and scheduled batch rests, not error detection/recovery.
- `TIKTOK_BATCH_TARGET_COUNT=5` or `TIKTOK_BATCH_ACTIVE_SECONDS=900`: at the next target boundary, rest for `TIKTOK_BATCH_PAUSE_MIN_SECONDS=180` to `MAX=300` and replace only the runtime-owned tab when `TIKTOK_RECYCLE_TABS=true`. The profile/context and poll deduplication survive; user-opened tabs are untouched.
- `TIKTOK_BROWSING_ENABLED=true`: after scheduled replacement and the normal initial hydration wait, perform 1–2 allowlisted Home/Explore navigation actions with 1–3 scrolls and 3–8-second waits, within `TIKTOK_BROWSING_BUDGET_SECONDS=45`. Home accepts `/` and `/foryou`; only those visible links may be clicked, and missing links or links opening a new window are skipped. Logs distinguish actual navigation/scroll counts from a phase that skipped all links. No item collectors are attached during this phase, and no likes, follows or comments are generated. Recovery probes the failed target directly instead of adding feed traffic.
- After a solved or manual CAPTCHA, pacing waits `TIKTOK_CHALLENGE_PAUSE_MIN_SECONDS=60` to `MAX=120`, then checks access again (solving once more if needed), within the active deadline.
- The screenshot-observed Vietnamese empty-search panel is matched against the current query and confirmed twice, `TIKTOK_EMPTY_CONFIRM_SECONDS=1` apart. A stable visible panel with no video references yields `EMPTY_RESULTS_OBSERVED` and stops scrolling. Hidden/caption text, another query, and the ordinary sidebar login button do not identify empty results or an auth wall.
- Empty observations are not proof of missing videos or HTTP 429. After `TIKTOK_EMPTY_TARGET_THRESHOLD=3` consecutive empty/unobserved targets, rest `TIKTOK_RECOVERY_PAUSE_MIN_SECONDS=300` to `MAX=600`, replace the tab and retry suspects in order, once each. If the first retry remains unsuccessful, or the chain recurs after recovery, fail with `SEARCH_RESULTS_UNVERIFIED`. A valid item resets the chain. A profile that is itself broken neither extends nor resets it: one that failed with `CONTENT_UNAVAILABLE`, or one that failed with `TARGET_UNAVAILABLE` in an earlier poll in which another profile was collected afterwards (kept in memory until the profile works again or the service restarts). Challenges and HTTP 429 are handled separately and are not affected. The entire poll shares one automatic recovery budget with HTTP 429 recovery.
- Target reports distinguish `COMPLETE`, `EMPTY_UNVERIFIED`, `PARTIAL`, `FAILED` and `NOT_ATTEMPTED` and retain both attempts. These are diagnostics, not automatic restart-resume state. Explicit 403/login/CAPTCHA failures never rotate tabs to retry; only an expired CAPTCHA panel reloads its page. Already acknowledged items and media counters remain in the failed result.
- Item requests already in flight must finish within the browser/target deadline before another scroll. Structured logs retain only counts, numeric HTTP/application status and named outcomes; URLs, cookies, request parameters and raw response bodies are excluded.

These are experimental load-management and page-lifecycle controls, not a guarantee of avoiding CAPTCHA or source restrictions. Empty-result recovery in a fresh tab also includes a rest, so success cannot isolate which change helped.

Offline verification on 2026-11-04 passed 110 TikTok tests in Docker, including real Chromium Top mixed-card/route fixtures, empty-panel/Home-click fixtures, owner-thread page recycling, bounded navigation, ordered retries, Retry-After, partial-item retention and failed HTTP snapshots with confirmed counters. Shared verification passed 44 tests; the two isolated Kafka/S3 integration tests were not rerun in this change. A live smoke observed HTTP 200/application code 2483 for two keyword pages showing the screenshot's empty-results panel, while a seed published one item with one hash-verified S3 image. The application code is retained as evidence, not mapped to an undocumented rate-limit meaning. The smoke also exposed an earlier malformed response followed by valid data after CAPTCHA; final-response tracking now prevents that recovered response from falsely marking the seed partial.

A subsequent six-target observation (`01a1a4ca-6574-7015-8be0-bfe21c9fc7df`) completed five seeds, published five distinct Kafka items and stored five images whose bytes, sizes and SHA-256 were read back and verified. `raw-tiktok` advanced from offset 8005 to 8010. After target five, the real batch rest lasted about 275 seconds and the runtime replaced its owned page without losing progress. The available navigation link was skipped during that observation; the final update adds hydration wait, Home alias matching and actual-action counters, with a real DOM click/scroll fixture. The final keyword still showed the empty panel after rest, tab replacement and manual CAPTCHA, giving COMPLETED/DEGRADED with one `EMPTY_UNVERIFIED` target. This verifies lifecycle and preservation, not removal of TikTok search restrictions. Both bounded verification commands used the private API because the unchanged Backend run API cannot select a small subset without changing saved targets. No saved seed/keyword/config was changed, and no full 34-keyword rerun was launched.

The deployed Top path was then verified in poll `01a1a4e0-8b5c-71c5-a1c7-bde539421983`: `phòng gym california` published three video records with `search_top_web`/`search_general_full_api` provenance and three hash-verified MinIO images; Kafka advanced 8010 → 8013. `giá vàng` displayed video links but its general response returned code 203 without item data, producing `DETAILS_INCOMPLETE` and overall DEGRADED health. One separate retry reproduced that failure with no publication. Further attempts stopped; page hydration or another response source remains an unverified diagnostic direction. Top collection works for the successful target, but recovery of every keyword and sustained operation remain unproven.

### Runtime defaults contract

`GET /internal/runtime-config` exposes only allowlisted numeric startup defaults to the Backend. It does not expose credentials, broker settings, or paths and does not change active runs. The public proxy and no-op update rules are defined in `docs/04-api.md`. Existing containers must be rebuilt to expose this route.

The later read-only comparison found both California and gold-price Top searches returning code 0 with response items matching rendered video IDs. No candidate items were found in the inspected hydration JSON, and code 203 was not reproduced. `response_candidate_count` now counts candidates in the latest decoded response before application-code rejection (null for unavailable JSON), while `response_item_count` remains the cumulative accepted-item count. Nonzero application codes remain rejected; this diagnostic improvement does not assert their meaning or resolve every transient failure.

Final deployed-image verification `01a1a54a-9c2d-735c-9bf1-b6e6fa8ae589` completed HEALTHY with three gold-price videos and three California videos, six stored images, and zero failed targets. Kafka advanced 8013 → 8019; all six records passed contract/Top provenance checks and all six MinIO images passed byte-size/SHA-256 checks. Code 203 did not recur, so its underlying cause remains unresolved. No full keyword rerun was started.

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

Captured `video.subtitleInfos` is reused first. If that field was not exposed,
one bounded public detail-page request may discover it, without navigating the
active Chromium page. Public HTTP subtitle access does not inherit the browser's
login. A subtitle-side challenge stops optional enrichment for that poll; browser
discovery retains its existing manual-CAPTCHA flow. No verification is solved.

Transcript deployment settings are read and validated once during API/CLI startup,
before Kafka/browser initialization. Each poll receives independent state with the
same frozen configuration. Invalid configuration fails startup with variable names,
without printing values. Update process environment and recreate/restart the scraper
to apply changes; no code rebuild is needed for configuration changes.

All controls use the `TIKTOK_TRANSCRIPT_` prefix. See [.env.example](.env.example)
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
A denial, rate limit, login requirement or challenge stops optional requests for
the rest of the poll; the configured consecutive-failure threshold does the same (default 3). A new poll
gets fresh state. This never discards base items or changes discovery health.
Inspect per-item outcomes in Kafka/JSONL; green crawl health does not imply that
every video has a transcript.

Default limits are 5 MiB for HTML/player responses, 2 MiB for subtitles, and
512 KiB for enriched events before image archival; each is configurable. Oversize enrichment is reported
as `FAILED/EVENT_TOO_LARGE`, without silently truncating text or dropping the
base item. Signed subtitle URLs, player client keys and page bodies are never
stored in events or logs.

Legacy experimental events containing `segments` remain readable; new events omit it.
The parser uses cues transiently to combine text, without persisting duplicate cue text.

`TIKTOK_TRANSCRIPT_DETAIL_FALLBACK_ENABLED=false` disables the extra public
detail-page request when captured metadata does not expose subtitleInfos. Captured
tracks still work; absent metadata is reported as inconclusive, not caption absence.
