# Threads scraper

The Threads scraper collects configured profiles through an authenticated persistent Playwright browser. It reuses the profile-card DOM extraction, compact counter parsing, exact-author validation, and delayed-scroll approach from `apps/experiments/threads/threads_experiment.py`.

## Configuration

Fill `THREADS_USERNAME` and `THREADS_PASSWORD` in `deploy/.env`; `deploy/compose.yaml` passes them to this service only and application code never opens a dotenv file. Quote values containing `$` or `#` with single quotes so Compose preserves the password literally. Do not send credentials through HTTP, CLI arguments, logs, or source control.

`.env.example` documents the defaults. For the standalone CLI, `seeds.json` contains verified profile handles and `keywords.json` contains configured search queries. `THREADS_KEYWORDS_PATH` selects that CLI file and `THREADS_SEARCH_SORT` selects `recent` (default) or `top`, matching the experiment's search tabs. The API receives targets directly from the backend. Collection defaults come from the process environment, injected from `.env` by Compose; approved API options override them for one poll:

| Variable | Default | Scope |
| --- | --- | --- |
| `THREADS_SEED_LIMIT` | `100` | Maximum distinct posts per seed profile |
| `THREADS_KEYWORD_LIMIT` | `100` | Maximum distinct posts per keyword query |
| `THREADS_MAX_AGE_HOURS` | `168` | Seeds skip posts older than this; 5 consecutive old cards stop the seed (`OLDER_THAN_SINCE`). `0` disables |
| `THREADS_RELEVANCE_WINDOW` | `30` | A keyword stops after this many consecutive new posts without the query's subject words (`RELEVANCE_EXHAUSTED`). `0` disables |
| `THREADS_SEED_TIMEOUT_SECONDS` | `180` | Navigation, loading, and collection for one seed |
| `THREADS_KEYWORD_TIMEOUT_SECONDS` | `300` | Navigation, loading, and collection for one query |
| `THREADS_POLL_TIMEOUT_SECONDS` | `3600` | Browser startup/authentication, all targets, and inter-target delays |
| `THREADS_TARGET_IDLE_SECONDS` | `12` | A seed or keyword stops after waiting this long without a new post ID |
| `THREADS_NO_PROGRESS_CHECKS` | `20` | The feed stops after this many full scroll waits without a new post ID; also caps the seed/keyword idle time |
| `THREADS_SCROLL_WAIT_SECONDS` | `1.5` | Longest loading wait after each scroll; it ends as soon as new cards are rendered and settled |
| `THREADS_FEED_INTERVAL_MINUTES` | `0` | Minimum time between two For You feed runs; `0` reads the feed in every poll |
| `THREADS_BROWSER_RESTART_TARGETS` | `15` | Close and reopen Chromium after this many consecutive non-feed targets (`0` disables chunking; feed targets always run in their own fresh browser session) |

The old `THREADS_LIMIT_PER_TARGET` and `THREADS_MAX_SCROLLS` variables are ignored, including when present in an existing environment file. There is no total-scroll ceiling; item limits, the seed age cutoff, the keyword relevance stop, inactivity checks, and time budgets bound collection instead. Subject words are the query's words of at least 5 letters after removing accents ("đêm diễn bigbang" -> `bigbang`); a query with none is matched as a whole phrase. The old CLI `--limit-per-target` option has been removed so seed and keyword budgets cannot be accidentally coupled.

Monotonic deadlines bound browser navigation, waits, and collection loops to the earlier target/poll deadline. There is no detached crawl task left running after a timeout. `TARGET_TIMEOUT` retains partial observations, marks the target failed, and allows the remaining targets to proceed within the global budget. `POLL_TIMEOUT` stops further targets, exits the browser context, mirrors/publishes partial data with DOWN or DEGRADED health, and raises an actionable command failure. Browser cleanup, diagnostic file writes, and final Kafka delivery happen after collection stops; Kafka acknowledgment retains its separate `KAFKA_DELIVERY_TIMEOUT_SECONDS` setting. These are cooperative browser-operation deadlines, not an OS process watchdog for a broken/hung browser runtime.

Waits follow the page: after a navigation (up to 2.5 seconds) or a scroll, the collector looks every 0.25 seconds and reads the cards once their list has changed and the page text stopped changing, so late counters are not read as zero. Cards that turn up at the very end of a wait get up to 0.5 seconds more.

The For You feed runs once per poll. With the v0.9.22 queue that means after every small batch, about 84% of the Threads time and 89% of its unique posts. Raising the interval loses posts in proportion to the time saved, because consecutive runs repeat only about 10%; see `experiments/threads-crawl-time/REPORT.md`. The last start is kept in memory, so a restart runs the feed once more.

The feed keeps only posts with a distinctive Vietnamese letter, so a Vietnamese post typed without marks is dropped. Every feed run logs `posts_skipped` twice with the count in `item_count`: `NOT_VIETNAMESE` for this filter and `OLDER_THAN_SINCE` for the age cutoff.

The inactivity threshold tolerates delayed loading; any newly observed ID resets it. Structured logs distinguish `ITEM_LIMIT_REACHED`, `NO_NEW_POSTS_OBSERVED`, `OLDER_THAN_SINCE`, `RELEVANCE_EXHAUSTED`, `TARGET_TIMEOUT`, and `POLL_TIMEOUT`. Neither an item cap nor inactivity proves complete source coverage. Existing navigation/login timeouts, access/challenge checks, and randomized waits between targets (`THREADS_DELAY_SECONDS` to 1.5 times that) remain. Records are buffered until the poll finishes, so Kafka receives raw observations at the end, not after each scroll.

The seed list currently contains 18 profiles. Six additions were discovered in prior experiment search output and verified live on 2026-10-24: `topcomments.vn`, `vietlinkernews`, `trendradarvn`, `rfi_vi`, `elly_tran0208`, and `hanh.le.official`. Each exposed three parseable posts in a bounded verification run, including posts dated 2026-10-23 or 2026-10-24. This verifies access, not editorial reliability or permanent availability. The original profiles remain configured, including some with old content; a successful crawl is not evidence of recent activity.

`BIGBANG` is the initial configured query. It was selected manually from a fresh 429-item crawl of the original 12 profiles, then corroborated in two added profiles. No automatic topic-discovery algorithm or processor logic is embedded in this scraper.

## Authentication

The browser profile is mounted from `.session/` to `/app/session` and is excluded from Git and Docker build context. Each poll opens, uses, and closes Playwright in the same worker thread.

The collector checks a live authenticated account indicator. It reuses a valid session; otherwise it attempts username/password login once. A failed login exposes `AUTH_REQUIRED`; a detected security checkpoint exposes `CHALLENGE_REQUIRED`; HTTP 429 exposes `RATE_LIMITED` and stops further profile requests. Browser diagnostics are sanitized because Playwright fill errors can include credential values. The implementation does not solve security challenges.

Credential entry is restricted to HTTPS on the explicitly allowed Threads/Instagram login hosts, using the default HTTPS port. The origin is checked before entering credentials and again before entering the password and submitting the form. This is a guard against unexpected redirects, not a guarantee against a compromised browser or platform.

Keep `.env` owner-readable only (`600`) and `.session/` owner-accessible only (`700`). Both are excluded from Git and the Docker build context. The environment file and browser profile are not encrypted at rest; host administrators and users with Docker access can still retrieve runtime credentials or session cookies. Do not share them, container environment dumps, or browser-profile archives.

On 2026-10-24, a bounded live CLI poll completed for one configured profile with three posts. Kafka offsets increased from 0 to 3 on `raw-threads` and from 4 to 5 on `source-health`; the diagnostic mirror contained the same record counts. This verifies one successful login and poll, not long-term session reliability. A local confirmation marker only assists configuration readiness; it does not prove that the platform still accepts the session.

## Private control API

```text
POST /internal/polls
GET  /internal/polls/{poll_id}
GET  /healthz
GET  /readyz
```

Command shape:

```json
{"command_id":"01900000-0000-7000-8000-000000000001","targets":[{"kind":"SEED","target_key":"theanh28entertainment","display_name":"The Anh 28","channel_config":null},{"kind":"KEYWORD","query":"bigbang"}],"options":{"seed_item_limit":100,"keyword_item_limit":100}}
```

`targets` must contain complete `SEED`/`KEYWORD` objects; omitted, empty, or name-only selections are rejected. The API does not read seed/keyword files and accepts valid backend targets without a restart. Optional `options` override only the current poll; omitted fields retain environment defaults. Only the approved operational fields from `docs/04-api.md` are accepted.

The shared bounded queue freezes effective inputs at acceptance. The same command ID and effective payload return the original snapshot; changed targets or options return `409 COMMAND_ID_REUSED`. History is in RAM and restart loses pending commands and idempotency state. Use one Uvicorn process per scraper container. The CLI still reads `seeds.json`/`keywords.json` for standalone diagnostics.

Keyword results use `discovery.method=keyword_search`, `scope=expanded`, and retain the exact query. Each card supplies its own author; the collector does not copy profile follower counts or display names from the search page. Profile observations retain `scope=seed`. A poll deduplicates by `external_id`, preserving the first discovery path; default execution visits profiles before keywords. A search observation is not proof that the author is outside the configured seed set, and a search result count is not evidence of a trend.

The DOM extractor requires a matching post-card structure before parsing a permalink. Embedded quoted links cannot inherit a different enclosing post's timestamp or counters. Missing source values remain null; the collector does not fabricate publication dates. Broad queries can return multilingual results, and this scraper does not infer or filter the language yet.

Deduplication is limited to one poll. Separate seed and keyword polls may observe the same post; the scraper keeps both observations. Cross-poll consolidation, trend counting, and selection of metric snapshots belong to the Processor, not to scraper storage or state.

Health checks do not open a browser or perform a login. Readiness checks configuration availability, worker state, and Kafka metadata; the poll itself verifies session validity. With blank credentials and no confirmed profile, readiness and command acceptance return 503.

## Layout

```text
src/threads_scraper/
├── __init__.py
├── __main__.py
├── main.py
├── config.py
├── browser.py
├── collector.py
├── parser.py
├── service.py
├── errors.py
├── timeouts.py
├── scripts/profile_cards.js
└── api/
    ├── __init__.py
    ├── app.py
    ├── routes.py
    ├── schemas.py
    └── worker.py
```

`browser.py` owns browser lifetime and login, `collector.py` owns navigation and scrolling, and `parser.py` constructs `RawPostEvent`. `errors.py` defines actionable safe failures. The DOM script is packaged separately so browser extraction is readable and can be exercised on offline HTML. API wrappers retain the same file names as News while delegating common behavior to shared.

## Docker tests

Run from the repository root:

```bash
docker build -f apps/scraper/threads/Dockerfile -t thesis-threads-scraper:test .
docker run --rm --network none --entrypoint python -v "$PWD/apps/scraper/threads/tests:/workspace/apps/scraper/threads/tests:ro" -w /workspace/apps/scraper/threads thesis-threads-scraper:test -m unittest discover -s tests -v
```

Tests use fake credentials, fake source pages, and offline HTML in real Chromium. They never read the real `.env`, reuse experiment sessions, log in to Threads, or publish real Kafka messages.

## Start after credentials are configured

```bash
mkdir -p apps/scraper/threads/.session apps/scraper/threads/tmp
docker compose -f deploy/compose.yaml -f deploy/compose.override.yaml -f deploy/compose.dev.yaml --profile scrapers up -d --build threads-scraper
```

The API is reachable only on the Compose network at `http://threads-scraper:8000`. It waits for a command; startup does not crawl.

Environment changes require a new/recreated container. Unpausing an existing container retains its original code and environment; it does not apply new limits. Do not start a second browser against a persistent session still owned by a paused container.

A CLI poll with the configured limits/timeouts and a diagnostic mirror:

```bash
docker compose -f deploy/compose.yaml -f deploy/compose.override.yaml -f deploy/compose.dev.yaml --profile scrapers run --rm --entrypoint python threads-scraper -m threads_scraper --target theanh28entertainment --output-dir /app/tmp
```

Raw observations are acknowledged in `raw-threads`; the final health observation is acknowledged in `source-health`. Diagnostic JSONL lives under ignored `tmp/<poll_id>/`. Authentication failures emit a DOWN health observation and expose the corresponding command failure; partial successful data may already be published before a later source failure.

The CLI also accepts repeated `--keyword` arguments, including ad-hoc queries not saved in `keywords.json`. With explicit `--target` or `--keyword` arguments, only those selections run. Without either argument, all configured profiles and queries run. A combined invocation adds `--keyword BIGBANG` to the CLI command above. To inspect seed output before choosing a query, run one command with every configured profile selected explicitly, then run a separate keyword-only command. Keyword selection is manual/configured here; automatic topic detection belongs outside this scraper.

## Limit and timeout verification, 2026-10-25

The revised image passed 60 Threads tests and 10 shared tests in Docker without a source overlay. Coverage includes independent environment limits, per-poll deduplication, partial observations on seed/query timeout, global timeout during inter-target delay, browser cleanup, sanitized timeout diagnostics, HTTP `POLL_TIMEOUT`, and acceptance of a subsequent command. A real offline Chromium test verifies that a slow loopback HTTP navigation is interrupted by its target deadline. Compose also resolved all seven collection settings to the documented defaults from the real runtime environment; only non-sensitive numeric settings were printed.

No new live Threads crawl was started for this configuration change. The earlier unlimited seed container remains paused at the user's request, retaining its old code/environment and in-memory observations. Applying the new settings requires a new container after resolving ownership of the existing persistent browser session; unpausing the old process does not apply them.

## Live seed-to-keyword verification, 2026-10-24

| Run | Bound | Result |
| --- | --- | --- |
| Original 12 seed profiles | 40 items/profile, 12 scrolls | 429 raw observations; HEALTHY |
| Six additional observed profiles | 3 items/profile, 2 scrolls | 18 raw observations; HEALTHY |
| Final combined poll | One profile plus `BIGBANG`, 100 items/target, 30 scrolls | 100 seed + 83 search observations; 183 distinct post IDs; HEALTHY |

The seed evidence contained 46 observations mentioning BIGBANG or its members across four accounts: Theanh28 (8), Kenh14 (36), TrendradarVN (1), and Elly Tran (1). These are post observations, not 46 independent stories or a validated trend classification.

The final search returned 83 post IDs absent from the earlier 447 seed observations, from 57 authors outside the configured 18 profiles. All final search records exposed source timestamps; the observed range was 2026-10-24T13:28:10Z through 2026-10-24T14:42:03Z. The 100-item ceiling was not reached within the scroll budget. Results included multiple languages; no claim of Vietnamese-only or complete search coverage is made.

The final mirror is `tmp/01a16e60-01c8-774b-b749-c88560826a57/`. A Kafka consumer audit confirmed all 183 raw `event_id` values and the final health record were present in the broker. The final poll occupies `raw-threads` partition 0 offsets 626–808. Earlier debug observations remain in Kafka and ignored `tmp/`; none were deleted. One earlier search run preceded the stricter embedded-card check, so use the final poll for reviewing the hardened extractor. Repeated posts across separate polls are expected observations, not global deduplication.

Verification passed 46 Threads tests plus 10 shared tests in Docker. The hardened final package was built and reinstalled offline on the previously successful image using its existing dependency cache, then tested without a source overlay and tagged for Compose. A separate full rebuild was canceled because PyPI downloads were slow; the canonical Dockerfile remains the clean-build recipe. No dependency was added for keyword search. These were one-shot CLI runs; no persistent Threads API service was started during this verification.


### Runtime defaults

`GET /internal/runtime-config` exposes only allowlisted numeric startup defaults to the Backend. It does not expose credentials, broker settings, or paths and does not change active runs. The public proxy and no-op update rules are defined in `docs/04-api.md`. Existing containers must be rebuilt to expose this route.
