# TikTok scraper

Production packaging informed by the validated experiment paths in `apps/experiments/tiktok/`:

- `tiktok_browser_search.py`: persistent browser, public profile/search URLs, exact video-link deduplication, creator ownership filtering, and pointer placement inside the scrollable results panel.
- Network diagnostics: profile/search pages already load complete video items from `/api/post/item_list/` and `/api/search/item/full/`. The collector captures those browser responses and cross-checks them against DOM video links instead of navigating directly to each detail document.

The creator oEmbed is not a silent fallback: the experiment only observed approximately 13 cards there. A CAPTCHA does not mean a source has no videos. No private API, Apify, proxy, CAPTCHA solver, automatic password login, new SDK, MongoDB client, or language classifier is introduced.

## Layout and responsibilities

```text
src/tiktok_scraper/
├── main.py          # One-poll CLI and explicit manual session setup
├── config.py        # Process environment and JSON seed/query validation
├── browser.py       # Service-lifetime BrowserRuntime, profile lock and human verification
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

- `TIKTOK_SEED_LIMIT=100`, `TIKTOK_KEYWORD_LIMIT=1000`: independent per-target ceilings aligned with the other social scrapers, not guaranteed collection sizes.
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

The expanded 10-seed set was live-verified in poll `01a176f5-4574-7105-88f2-adb3c2ff2f02`: 975 unique items, all 10 profiles accessible, nine profiles at the 100-item ceiling, `vtv24news` stopping naturally at 75, and HEALTHY status. A subsequent `iPhone Duo` search with the 1,000-item ceiling stopped naturally at 341 unique results from 286 authors and also reported HEALTHY. Full selection evidence and broker offsets are recorded in `docs/tiktok-automation-signals.md`.

Only video URLs are currently collected. Photo-post extraction is not implemented. Collection has no publication-age or language filter; metadata is not inferred, unavailable fields stay null, and observed zero remains zero.

## Build, test, and start

Run from the repository root:

```bash
docker build -f apps/scraper/tiktok/Dockerfile -t thesis-tiktok-scraper:test .
docker run --rm --network none --entrypoint python -v "$PWD/apps/scraper/tiktok/tests:/tests:ro" thesis-tiktok-scraper:test -m unittest discover -s /tests -v
mkdir -p apps/scraper/tiktok/.session apps/scraper/tiktok/tmp
docker compose -f deploy/docker-compose.yml --profile scrapers up -d --build tiktok-scraper
```

The default process is an internal API at `http://tiktok-scraper:8000`. It launches one persistent Chromium context at service startup but does not navigate to TikTok or crawl until a command arrives. The same context, page, cookies, storage, cache, and browser process are reused across independent seed and keyword polls until service shutdown. Do not scale this process against a shared browser profile. One poll runs at a time, one additional command may wait, and later commands receive the shared busy response. The filesystem lock remains held for the service lifetime and rejects a separate CLI/browser process using the same dedicated profile.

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
docker compose -f deploy/docker-compose.yml --profile scrapers run --rm --no-deps --entrypoint python -e TIKTOK_SEED_LIMIT=3 -e TIKTOK_KEYWORD_LIMIT=3 tiktok-scraper -m tiktok_scraper --target vtv24news --keyword 'iphone duo' --output-dir /app/tmp
```

With explicit targets/queries, only those selections run. Without them, all configured seeds and keywords run. JSONL mirrors are optional and CLI-only; API polls publish to Kafka without automatically mirroring files. Kafbat at `http://localhost:8081` exposes `raw-tiktok` and `source-health`.

## Manual recovery on a local Linux desktop

Use the optional `deploy/docker-compose.tiktok-ui.yml` override only on the local desktop where `DISPLAY` and `XAUTHORITY` are set. It mounts the X11 socket and Xauthority file read-only; it never prints or copies the authorization cookie. Do not grant broad `xhost +` access. The normal Compose service does not mount desktop access.

Do not run a second manual browser against the profile while the API service is alive. In visible mode, complete verification directly in the service-owned Chromium window; a challenge timeout fails only that poll and deliberately leaves the browser/page open for manual recovery and a later poll. The standalone setup command is only for periods when the API service is stopped:

```bash
docker compose -f deploy/docker-compose.yml -f deploy/docker-compose.tiktok-ui.yml --profile scrapers run --rm --no-deps --entrypoint python tiktok-scraper -m tiktok_scraper --setup-session
```

Log in or verify manually if requested; close the setup browser when finished, or let its configured timer expire. The scraper does not assert authentication merely because a profile directory exists. Reusing one live context reduces browser restarts but does not guarantee that a later navigation will avoid CAPTCHA.

To resolve verification during API operation, start the service with both Compose files and send normal private poll commands. The UI override uses a 120-second human-verification wait, still bounded by each target's deadline. No automated slider interaction occurs.

## Failure behavior and verification

- `CHALLENGE_REQUIRED`: owner verification is needed; do not retry aggressively.
- `AUTH_REQUIRED`: manually recover login if the platform actually requires it.
- `SESSION_IN_USE`: another process owns the profile; do not delete its lock/profile.
- `RATE_LIMITED`: stop the poll rather than hammer the source.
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

### Runtime defaults

`GET /internal/runtime-config` exposes only allowlisted numeric startup defaults to the Backend. It does not expose credentials, broker settings, or paths and does not change active runs. The public proxy and no-op update rules are defined in `docs/04-api.md`. Existing containers must be rebuilt to expose this route.
