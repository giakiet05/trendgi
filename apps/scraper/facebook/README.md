# Facebook scraper

Collects public Facebook posts either **logged out** (default, [ADR-0025](../../../docs/adr/0025-facebook-logged-out-scraper.md)) or with **one account signed into its persistent profile** (`FACEBOOK_AUTH_MODE=session`, [ADR-0028](../../../docs/adr/0028-facebook-signed-in-session-and-images.md)). Evidence in [docs/facebook-feasibility.md](../../../docs/sources.md). It follows the same seed + keyword model, private HTTP API, Kafka output and health events as the other scrapers.

## How it collects

- **Seed (Page):** opens `https://www.facebook.com/<page>` in one persistent Chrome profile, reads the first post from the server-rendered JSON, closes the dismissable login dialog and scrolls. Further posts arrive in `ProfileCometTimelineFeedRefetchQuery` GraphQL responses. Facebook shows a logged-out visitor roughly 6–11 newest posts per visit, then a login wall without a close button; that wall is the normal stop (`LOGIN_WALL`). The last response often arrives together with the wall, so the collector waits up to 2 seconds for bodies still downloading. Posts older than `FACEBOOK_MAX_AGE_HOURS` (pinned posts) are dropped.
- **Seed (public Group, [ADR-0040](../../../docs/adr/0040-facebook-public-group-seeds.md)):** a seed key `groups/<id or vanity>` opens `https://www.facebook.com/groups/<id>/?sorting_setting=CHRONOLOGICAL` (newest first) and reads the SSR post plus `GroupsCometFeed…` GraphQL responses while scrolling, with the same limits, pacing and stops as a Page. Logged out a Group shows about 7 posts before the login wall (probed 2026-12-02); signed in it scrolls to `FACEBOOK_SEED_LIMIT`. Posts carry surface `group_feed`; personal posters keep only a pseudonym, Pages posting into the Group keep their name. A private Group shows no posts and fails as `NO_POSTS_OBSERVED`; the scraper never asks to join one.
- **Keyword:** Facebook search is unavailable logged out (HTTP 404) or throttled per IP, so the scraper searches `site:facebook.com <query>` on DuckDuckGo's HTML endpoint with a recency filter, keeps single-post permalinks (Page posts, public group posts, `permalink.php`, videos; reels are skipped), and opens each one logged out to read its server-rendered Story.
- **Reopened posts (logged out only):** a busy Page's post is usually visible for one visit, so its counters would stay at that value. After the targets of a poll, the scraper opens a few permalinks once more: posts 24–48 hours old, last read before they were 12 hours old, with at least 20 interactions, fastest growing first (`refresh.py`). At most `FACEBOOK_REFRESH_PER_POLL` per poll and `FACEBOOK_REFRESH_PER_DAY` in any 24 hours. The new observation keeps the seed as its target and has surface `permalink`. Reels and videos are left out: a reel URL opens a carousel, and a watch page shows no share count. The list is `refresh-ledger.json` in `FACEBOOK_REPORT_ROOT` (IDs, URLs and counters only).
- **Signed in (`session`):** Pages scroll past the logged-out wall up to `FACEBOOK_SEED_LIMIT`, and keywords use Facebook's posts search (`SearchCometResultsPaginatedResultsQuery`, relevance-ranked, so posts older than `FACEBOOK_MAX_AGE_HOURS` are dropped; `auto` falls back to DuckDuckGo when Facebook shows nothing). A missing `c_user` cookie, a login prompt, a login wall or a checkpoint stops the poll with `AUTH_REQUIRED` (`SESSION_MISSING` / `SESSION_EXPIRED`); the scraper never signs in by itself.
- **Images:** photos and albums become `attachment` media (largest rendition), video posters and link previews `thumbnail` media; text-only posts have `media=[]` (COMPLETE); an album declaring more photos than rendered is PARTIAL. With `MEDIA_ARCHIVE_ENABLED=true` the shared archiver stores them for OCR.
- **Parsing:** one parser maps `Story` nodes (`post_id`, `creation_time`, message, attachment title, `actors`, group, reaction/comment/share/view counts from the post's own summary) to `RawPostEvent`. Unobserved values stay null.
- **Personal data:** authors with a `delegate_page` (Pages) and seed Pages (not seed Groups) keep their name, vanity and ID. Personal accounts keep only a salted one-way pseudonym (`anon:<hash>`) so the processor can still count distinct authors; no name is stored. Group name and ID are kept.
- **Stops:** HTTP 429, a checkpoint or repeated refusals (all `FACEBOOK_THROTTLED`, the code the server backs off on) stop the poll without retry. One unserved page is not enough: it fails its target with `PAGE_NOT_SERVED`, the poll waits about a minute, and only a second one in a row counts as a block. No page of Facebook in between means no proof either way, so a search without results does not reset the count. The scraper never tries to get around a block; it waits. In session mode a checkpoint stays `AUTH_REQUIRED`. After a throttled poll the delays between targets double (up to 8 times) and ease by a fifth with every clean poll.
- **Refused searches:** a DuckDuckGo challenge or HTTP 202/403/429 fails the keyword with `SEARCH_BLOCKED`, and the remaining keywords fail with the same code without a request. Searches pause for 1 hour, then 2, 4 and at most 6 while refusals continue. Seeds go on.
- **Failures of one target:** a Page with no readable post (`NO_POSTS_OBSERVED`, also private Groups and personal profiles) or a keyword whose permalinks never yield a post (`DETAILS_UNAVAILABLE`) fail alone. See below for targets that need sign-in.

### Targets a logged-out visitor cannot see

| Code | Meaning | What to do |
|---|---|---|
| `NOT_PUBLIC` | Facebook answers "content unavailable": the target needs sign-in, was removed, is mistyped, or is withheld in Vietnam | Switch the seed off after three failures in a row |
| `LOGIN_REQUIRED` | Facebook redirects this target to its login page | Same |
| `PAGE_NOT_SERVED` | Facebook showed "This page isn't available right now" for this target only | Nothing; the target is crawled again later |
| `FACEBOOK_THROTTLED` | HTTP 429, a checkpoint, two unserved pages in a row or three login redirects in a row: the IP is gated, not the seeds | Nothing; the server rests the source for 45 minutes, then up to 6 hours, crawls fewer targets a day and resumes by itself |

Facebook serves the same page for a Page that needs sign-in and for one that does not exist (compared on 2026-12-26: same text, same JSON keys, same error route), so the scraper cannot tell them apart. A seed that worked in session mode and now reports `NOT_PUBLIC` most likely needs sign-in. In session mode the codes stay `CONTENT_UNAVAILABLE` and `AUTH_REQUIRED`.

## Layout

```text
src/facebook_scraper/
├── main.py       # One-poll CLI (--target, --page <name or groups/<id>>, --keyword, --output-dir)
├── config.py     # Environment settings and seed/keyword files
├── browser.py    # Persistent Chrome runtime, safe navigation, page-state classification
├── collector.py  # Page timeline and keyword collection with partial results on failure
├── search.py     # DuckDuckGo URL building and permalink normalization
├── refresh.py    # Which recent posts to open once more, within a daily budget
├── pacing.py     # Slower delays after a throttle, search pause after a refusal
├── parser.py     # SSR/GraphQL decoding and Story -> RawPostEvent mapping
├── service.py    # Poll orchestration, dedup, Kafka batches, health, JSONL mirrors
├── errors.py     # Stable error codes
├── timeouts.py   # Monotonic poll/target deadlines
└── api/          # Shared private HTTP API composition
```

## Configuration

All variables are optional; defaults in parentheses.

- `FACEBOOK_SEED_LIMIT` (30), `FACEBOOK_KEYWORD_LIMIT` (20): ceilings per target; a logged-out Page rarely exceeds ~11.
- `FACEBOOK_MAX_AGE_HOURS` (168): seed posts older than this are dropped; `0` disables. Keyword results rely on the search recency filter. The shorter window of the shared target ledger (`SCRAPER_REFRESH_HOURS`) applies in session mode only: logged out every visible post is kept.
- `FACEBOOK_REFRESH_PER_DAY` (50) and `FACEBOOK_REFRESH_PER_POLL` (5): posts opened once more for their counters; `0` disables.
- `FACEBOOK_SEARCH_FRESHNESS` (`d`): DuckDuckGo date filter `d`, `w`, `m` or empty. `FACEBOOK_SEARCH_PAGES` (2) result pages per keyword. `FACEBOOK_SEARCH_REGION` (`vn-vi`).
- Pacing ranges (min must not exceed max): `FACEBOOK_INITIAL_WAIT_*` (2–3 s), `FACEBOOK_SCROLL_WAIT_*` (1–2 s), `FACEBOOK_SCROLL_DELTA_*` (900–1500 px), `FACEBOOK_TARGET_DELAY_*` (2–5 s), `FACEBOOK_KEYWORD_DELAY_*` (8–15 s), `FACEBOOK_PERMALINK_DELAY_*` (1.5–3 s). After every `FACEBOOK_BATCH_COOLDOWN_EVERY` (20) targets a longer pause of `FACEBOOK_BATCH_COOLDOWN_*` (45–90 s).
- `FACEBOOK_MAX_SCROLLS` (60), `FACEBOOK_NO_PROGRESS_CHECKS` (3).
- Budgets: `FACEBOOK_SEED_TIMEOUT_SECONDS` (180), `FACEBOOK_KEYWORD_TIMEOUT_SECONDS` (600), `FACEBOOK_POLL_TIMEOUT_SECONDS` (3600), `FACEBOOK_BROWSER_TIMEOUT_SECONDS` (30).
- Browser: `FACEBOOK_HEADLESS` (`false`; the entrypoint starts Xvfb), `FACEBOOK_BROWSER_CHANNEL` (`chrome`), `FACEBOOK_TIMEZONE_ID` (`Asia/Ho_Chi_Minh`), `FACEBOOK_SESSION_DIR` (`/app/session`, keep it on a volume so the profile persists).
- `FACEBOOK_AUTH_MODE` (`logged_out`) or `session`; `FACEBOOK_KEYWORD_SEARCH` (`auto`), `facebook` (session only) or `duckduckgo`; `FACEBOOK_LOGIN_TIMEOUT_SECONDS` (900); `FACEBOOK_DISABLE_GPU` (`false`; set `true` when the login window renders black on a host display).
- `FACEBOOK_AUTHOR_HASH_SALT`: salt of personal-author pseudonyms; set a deployment-specific value.
- Kafka: `KAFKA_BOOTSTRAP_SERVERS`, `KAFKA_CLIENT_ID`, `KAFKA_DELIVERY_TIMEOUT_SECONDS`.

`seeds.json` holds the CLI Pages (news and community Pages verified live on 2026-11-26); `keywords.json` starts empty. API polls receive targets from the backend.

## Build, test, run

From the repository root:

```bash
docker build -f apps/scraper/facebook/Dockerfile -t thesis-facebook-scraper:dev .
```

```bash
docker run --rm --network none --entrypoint python -v "$PWD/apps/scraper/facebook/tests:/tests:ro" -v "$PWD/apps/scraper/facebook/seeds.json:/seeds.json:ro" -v "$PWD/apps/scraper/facebook/keywords.json:/keywords.json:ro" thesis-facebook-scraper:dev -m unittest discover -s /tests
```

One CLI poll (needs a reachable Kafka with `raw-facebook` and `source-health`):

```bash
docker run --rm --shm-size=1g -e KAFKA_BOOTSTRAP_SERVERS=kafka:9092 thesis-facebook-scraper:dev python -m facebook_scraper --page thanhnien --keyword "giá vàng" --output-dir /app/tmp
```

### Dialog classification and local verification

Visible login controls determine `LOGIN_PROMPT` or `WALLED`; a dialog alone is not a login wall.
Explicit restriction notices stop the poll with `ACCOUNT_RESTRICTED`, verification stops with
`CHALLENGE_REQUIRED`, and unrecognized dialogs stop the target with `DIALOG_BLOCKED`. The scraper
does not automatically dismiss any of these. Only recognized notification opt-ins with a visible
Close control are dismissed, within the active deadline, followed by another access check.

Real Chrome regression tests intercept every Facebook request using local fixtures, including the
production restriction notice, hidden controls, Page/search pagination, HTTP 403 and HTTP 429:

```bash
docker run --rm --network none --cpus=1 --memory=1200m --shm-size=256m --entrypoint python \
  -e PYTHONDONTWRITEBYTECODE=1 \
  -e PYTHONPATH=/workspace/apps/scraper/facebook/src:/workspace/apps/scraper/shared/src:/workspace/packages/contracts/src \
  -v "$PWD:/workspace:ro" -v "$PWD/apps/scraper/facebook/tests:/tests:ro" \
  thesis-facebook-scraper:dev -m unittest discover -s /tests/browser -v
```

With local Kafka already on `deploy_infra`, start only an isolated Facebook API on port 18085:

```bash
docker compose --env-file /dev/null -f deploy/compose.facebook-local.yaml up -d
curl --fail http://127.0.0.1:18085/readyz
```

`FACEBOOK_LOCAL_IMAGE` can select an existing compatible Facebook image. The worktree's Facebook,
shared and contract sources are mounted read-only, so this tests the current branch without installing
dependencies. This service uses a separate profile volume and does not register the production service
name, so the existing local server cannot dispatch scheduled work to it. It starts no processor,
additional scraper, MongoDB or media storage. Fixture success is not proof that a restricted live
Facebook account can collect posts.

## Signing in once (session mode)

The operator signs in by hand in the scraper's own Chrome; credentials never pass through the scraper, the repository or environment files. On a Linux desktop with the local stack (volume `deploy_facebook-session`):

```bash
docker stop deploy-facebook-scraper-1
```

```bash
xhost +si:localuser:$USER
```

```bash
docker run --rm -it --ipc=host --shm-size=1g -e DISPLAY=$DISPLAY -e FACEBOOK_HEADLESS=false -e FACEBOOK_DISABLE_GPU=true -v /tmp/.X11-unix:/tmp/.X11-unix -v deploy_facebook-session:/app/session thesis-facebook-scraper:dev python -m facebook_scraper --login
```

```bash
xhost -si:localuser:$USER
```

The command exits once the `c_user` cookie appears (`login_finished`) or after `FACEBOOK_LOGIN_TIMEOUT_SECONDS`. Then set `FACEBOOK_AUTH_MODE=session` and start the scraper again. When a poll reports `SESSION_EXPIRED`, repeat the sign-in. One account = one profile volume; more accounts would mean more profiles and scraper instances.

### Sign in on a headless server (noVNC)

A server without a desktop cannot run the `--login` window, and `--login` cannot open the profile while the service holds it. Instead the service opens the login page in its own Chrome window and an operator signs in through a noVNC viewer of that window, as TikTok does:

1. Set `FACEBOOK_REMOTE_DISPLAY=true` and `FACEBOOK_VNC_PASSWORD` (VNC checks only the first 8 characters), map a domain to the service's port 6080, and redeploy.
2. `POST /internal/session/login` (internal API, port 8000): the window shows `facebook.com/login/` and the service waits up to `FACEBOOK_LOGIN_TIMEOUT_SECONDS`. Polls queue behind the wait.
3. Open the viewer, enter the VNC password, sign in and clear any checkpoint in the window.
4. `GET /internal/session` returns `{"signed_in": true, "login": "signed_in"}`. Set `FACEBOOK_AUTH_MODE=session`, set `FACEBOOK_REMOTE_DISPLAY=false` (the window holds a signed-in account) and redeploy.

Test fixtures are trimmed captures of logged-out and signed-in responses; the signed-in account ID, personal names, profile URLs and image URLs were replaced and comments removed.
