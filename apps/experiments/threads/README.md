# Threads API + public web experiment

One command fetches posts from the Threads API, opens each public permalink in a browser, and writes records in the shared schema from `docs/trend-data.md`. Public engagement counters may be absent; unavailable values remain `null`. Each page's visible labels and text are saved in `output/evidence/` to inspect parser failures. Neither credentials nor browser cookies are saved there.

The experiment can also collect the post cards visible on a public profile without an account or access token. This mode makes one profile-page request per seed and does not open every permalink, which keeps the request volume bounded.

## Setup

Use a Threads User Access Token from Graph API Explorer. The token must include `threads_basic`; add `threads_manage_insights` to read official insights for your own posts, `threads_profile_discovery` for `--username`, or `threads_keyword_search` for `--keyword`. In the current development app, `--username threads` returned public posts on 2026-10-19, while keyword searches for `bạo loạn pháp` and `Threads` returned zero posts. This does not establish unrestricted public search coverage. Public account collection still depends on the app's access level; web enrichment cannot replace discovery when the API denies it.

Create a private token file without placing the token in shell history:

```bash
mkdir -p ~/.config/social-trend-detector; chmod 700 ~/.config/social-trend-detector; umask 077; read -rsp 'Threads token: ' THREADS_TOKEN; printf '%s\n' "$THREADS_TOKEN" > ~/.config/social-trend-detector/threads_access_token; unset THREADS_TOKEN; echo
```

Sync the experiment dependency with `uv`:

```bash
cd apps/experiments/threads
uv sync
```

Install Playwright's headless browser once with `uv run playwright install chromium-headless-shell`.

## Run

```bash
uv run threads_experiment.py --mine --limit 5
```

`me/threads` also returns repost facades, which have no own text. The CLI skips them by default so `--mine` lists authored posts and quote posts. Use `--include-reposts` to keep repost events as separate rows. Those rows include `source_specific.threads.reposted_post_id` and leave engagement counters `null`; the original post's counters must not be assigned to the repost event. `--limit` caps API posts per source before repost filtering, so the output may contain fewer rows. Use `--max-pages` to bound pagination when more posts are needed.

For a public profile permitted by `threads_profile_discovery`, use `--username threads`. Keyword search:

```bash
uv run threads_experiment.py --keyword Nothing --limit 5
```

Each run creates a timestamped JSONL file under `output/`, preserving prior metric snapshots. `--output` can set an exact new file path for a single source. Every line contains `source=threads`, a stable post ID, a nullable stable author ID from `owner.id`, original text, publication time, discovery path, and an observed metrics snapshot when at least one counter is available. For seed profiles, one `profile_lookup` request per username fills display name, follower count, and verified state when available. The API returned no stable profile ID for the tested public profile, so `author.external_id` remains `null`; the username is retained for later reconciliation. `source_specific.threads` keeps the source post type, metric methods, browser status, and evidence path. With `--mine`, the CLI requests official post insights and uses their values when available. Public web pages currently expose likes, comments, and reposts for some posts; quotes, shares, and views may remain `null`. A post embedded in another thread may not expose its own counters, so the scraper leaves them `null` instead of copying another post's numbers.

For multiple exact public usernames, save a JSON array such as `["account_one", "account_two"]` in a local seed file and run:

```bash
uv run threads_experiment.py --seeds-file seeds.json --limit 100 --max-pages 3
```

To test public collection without an account or token, run:

```bash
uv run threads_experiment.py --seeds-file seeds.vn.json \
  --public-only --limit 3 --delay-seconds 6
```

`--public-only` parses only the post cards that Threads exposes on each public profile page. It uses the post shortcode as `external_id`, keeps `author.external_id=null` when Threads does not expose a stable numeric profile ID, and preserves unavailable fields as `null`. The delay between profiles is randomized from the configured value up to 1.5 times that value. HTTP 429 and other HTTP failures are reported per seed instead of being treated as an empty profile.

Use `--max-scrolls` to bound attempts to load older cards. Threads may pause for several scrolls before showing more cards, so collection continues through the configured count unless `--limit` is reached. Anonymous profile pages may stop exposing older posts before `--limit` is reached, so the limit is a ceiling rather than an expected record count.

The candidate list in `seeds.vn.json` contains eight Vietnamese accounts whose public profile pages were observed on 2026-10-19. Their presence on Threads does not prove API access or consistent posting activity. Official API `profile_posts` access was denied for these seeds, while the anonymous public-profile experiment collected three visible posts from every seed on 2026-10-20:

| Handle | Coverage candidate | Anonymous public profile on 2026-10-20 |
| --- | --- | --- |
| [theanh28entertainment](https://www.threads.com/@theanh28entertainment) | General social and entertainment | 3 posts |
| [kenh14official](https://www.threads.com/@kenh14official) | Entertainment and social news | 3 posts |
| [znews.vn](https://www.threads.com/@znews.vn) | News | 3 posts |
| [vtcnews](https://www.threads.com/@vtcnews) | News | 3 posts |
| [cafef.vn](https://www.threads.com/@cafef.vn) | Economy and finance | 3 posts |
| [hoanghamobile](https://www.threads.com/@hoanghamobile) | Technology and consumer products | 3 posts |
| [dandan.mie](https://www.threads.com/@dandan.mie) | Individual creator | 3 posts |
| [giacatloi.official](https://www.threads.com/@giacatloi.official) | Finance | 3 posts |

Build the experiment image and run from the repository root:

```bash
docker build -t thesis-threads-experiment -f apps/experiments/threads/Dockerfile apps/experiments/threads
docker run --rm --user "$(id -u):$(id -g)" --ipc=host \
  -v "$PWD/apps/experiments/threads:/app" \
  -w /app thesis-threads-experiment \
  --seeds-file seeds.vn.json --public-only --limit 3 --delay-seconds 6
```

The seed file must be in `apps/experiments/threads/` for this command. No account, token, or browser cookie is used. The 2026-10-20 smoke test collected 24 unique posts from eight profiles. All records had text, publication time, display name, and follower count; 22 had at least one visible engagement counter and six exposed a verification state. Other values remained `null` because the public cards did not expose them. This short run demonstrates technical feasibility, not long-term resistance to rate limits or page changes.

A larger 2026-10-20 run tested 30 candidate handles with `--limit 100` and `--max-scrolls 20`. Twelve handles exposed public posts and produced 74 unique records; all 74 had text, publication time, and follower count, while 63 had at least one visible engagement counter. No HTTP 429 occurred. The valid handles from that run are retained in `seeds.verified.vn.json`; `seeds.large.vn.json` intentionally retains all tested candidates, including invalid or empty handles, as experiment input evidence.

## Authenticated browser experiment

Create a reusable browser profile without giving credentials to the collector. On a GNOME Wayland desktop, open a native terminal, start Chromium through the local `uv` environment, complete login and any two-factor prompt manually, then press Enter in the terminal:

```bash
cd apps/experiments/threads
uv run threads_experiment.py --login
```

The launcher detects `WAYLAND_DISPLAY` and starts Chromium with its native Ozone Wayland backend. `xhost`, `$DISPLAY`, and an X11 socket are not used. The local environment must already contain the locked Playwright dependency and browser installed during experiment setup.

The persistent browser data is stored under `.session-host/`, which is excluded from Git and must be treated like a credential. Reuse it for collection:

```bash
docker run --rm --user "$(id -u):$(id -g)" --ipc=host \
  -v "$PWD/apps/experiments/threads:/app" \
  -w /app thesis-threads-experiment \
  --seeds-file seeds.verified.vn.json --authenticated \
  --limit 100 --max-scrolls 50 --delay-seconds 4
```

Authenticated records use `discovery.method=authenticated_profile_web`. The session may expire or trigger a Threads checkpoint; rerun `--login` manually when that happens. Never commit or share `.session-host/`.

Authenticated keyword search uses the same saved session and keeps the search path separate from seed-profile collection:

```bash
docker run --rm --user "$(id -u):$(id -g)" --ipc=host \
  -v "$PWD/apps/experiments/threads:/app" -w /app thesis-threads-experiment \
  --keyword "bạo loạn pháp" --authenticated --limit 50 --max-scrolls 10
```

Search records use `discovery.method=keyword_search`, `discovery.scope=expanded`, and `metrics.method=authenticated_web`. The 2026-10-20 smoke test returned 24 unique posts from 19 authors; all had text, publication time, and a comment count, while 17 exposed a like count. Search cards did not expose follower counts, so those values remained `null`.

For the `Recent` tab, add `--search-sort recent`. A later run with `--limit 200 --max-scrolls 30` returned 115 unique records, including 99 absent from the earlier 24-record output. The previous collector stopped after three unchanged scrolls; a direct UI check showed that new cards can appear after six unchanged scrolls. Search result counts can also vary between runs, and the returned posts still need relevance and age filtering before trend analysis.

The authenticated smoke test on 2026-10-20 used the same twelve verified seeds, `--limit 100`, and `--max-scrolls 50`. It collected 771 unique records, compared with 74 from the anonymous run. All records had text, publication time, and follower count; 681 had at least one visible engagement counter. Five profiles reached the configured 100-post ceiling. The oldest exposed post was from 2023-07-06, so downstream `max_item_age` filtering remains necessary even when authenticated collection can load deep history.

`--skip-web` collects API posts without opening browser pages; unavailable public counters then remain `null`. Collection access to other profiles and keyword results still depends on the app's approved permissions. An HTTP 200 response alone does not establish unrestricted public search coverage. The script is a bounded experiment, not a continuously scheduled worker.

Run schema, pagination, and parsing tests inside Docker from the repository root:

```bash
docker run --rm --user "$(id -u):$(id -g)" -v "$PWD/apps/experiments/threads:/app" -w /app python:3.12-slim python -m unittest -v test_threads_experiment.py
```

## Long-lived token

A short-lived token is enough for a one-time run. For repeated runs, exchange it while still valid. Find the **Threads App Secret** in Meta App Dashboard → App settings → Basic. Save it locally without showing it in chat or shell history:

```bash
umask 077; read -rsp 'Threads App Secret: ' THREADS_APP_SECRET; printf '%s\n' "$THREADS_APP_SECRET" > /tmp/threads_app_secret; unset THREADS_APP_SECRET; echo
```

Exchange the token in place:

```bash
uv run token_tools.py exchange --app-secret-file /tmp/threads_app_secret
```

Meta returns `expires_in` in seconds; a typical long-lived token lasts 60 days. Refresh it before expiration:

```bash
uv run token_tools.py refresh
```

Do not send token or App Secret in chat or commit either file. Revoking a token requires generating a new one for later runs.
