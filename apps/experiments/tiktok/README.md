# TikTok public collection experiment

This bounded experiment collects video links exposed by TikTok's official creator oEmbed, then reads each public video page's embedded detail data. It does not use Apify, a TikTok login, a proxy, or a private API. The creator embed exposes a small set of cards; scrolling it did not load more cards in the initial test. A fresh headless browser may show a slider challenge on profile and keyword-search pages even when the creator embed and individual video pages load.

Run from the repository root using the already available Playwright experiment image:

```bash
docker run --rm -i --ipc=host --user "$(id -u):$(id -g)" \
  -v "$PWD/apps/experiments/tiktok:/app" -w /app \
  --entrypoint python thesis-threads-experiment \
  tiktok_experiment.py --username vtv24news --limit 20
```

Every saved JSONL line uses the common event schema in `docs/trend-data.md`. Missing fields remain `null`, and an observed zero remains `0`. The output is a snapshot of exposed cards, not a complete account history or a reliable schedule for continuous collection. Inspect the reported discovery and failure counts after each run.

On 2026-10-21 (Vietnam time), `@vtv24news` and `@linhbarbie` each exposed 13 video cards and all 26 video detail pages were mapped successfully. Every record contained a publication time, caption, stable author ID, duration, and view/like/comment/share/save snapshot. One `@linhbarbie` card led to a video from 2023, so age filtering is required downstream. Direct profile pages showed a slider challenge, while the official creator embed exposed only 13 cards per tested profile even after scrolling. This does not demonstrate a complete or sustainable collector.

## Keyword-search experiment

The fresh headless browser showed a slider challenge for `bạo loạn pháp` and `nuôi mèo`, yielding no search links. A normal Chrome session that visibly showed **Log in** nevertheless loaded the `bạo loạn pháp` Videos tab. Scrolling reached 63 unique video links and then the page showed **No more results**. The same signed-out browser showed more than 100 unique video links on the `@vtv24news` profile, so the 13-card result above is a limitation of the creator embed surface, not an observed account-wide limit or a demonstrated login requirement.

For this test, browser-observed search URLs were saved in `output/20261021-bao-loan-phap-links.txt`. The CLI validates and deduplicates those URLs, then reads each public video page:

```bash
docker run --rm -i --ipc=host --user "$(id -u):$(id -g)" \
  -v "$PWD/apps/experiments/tiktok:/app" -w /app \
  --entrypoint python thesis-threads-experiment \
  tiktok_experiment.py --keyword "bạo loạn pháp" \
  --links-file output/20261021-bao-loan-phap-links.txt --limit 100
```

All 63 video pages mapped successfully in this run; all had a publication time, caption, stable author ID, follower count, and view/like/comment/share/save snapshot. The 63 videos came from 54 author IDs and were published from 2026-10-17 to 2026-10-20 UTC. Search discovery in the normal browser and detail extraction in Docker were separate steps. This is not yet an unattended keyword scraper; a login may or may not improve automation reliability and has not been tested.

## Visible persistent-browser discovery experiment

Search link discovery now runs in a visible Playwright browser with a dedicated, Git-ignored `.browser-profile/` directory. Run it on a desktop session with a display; the existing Threads experiment virtual environment already contains Playwright:

```bash
apps/experiments/threads/.venv/bin/python \
  apps/experiments/tiktok/tiktok_browser_search.py \
  --keyword "bạo loạn pháp" --limit 100 --max-scrolls 30
```

The same browser can scroll a seed profile and keep only URLs belonging to that creator:

```bash
apps/experiments/threads/.venv/bin/python \
  apps/experiments/tiktok/tiktok_browser_search.py \
  --username vtv24news --limit 100 --max-scrolls 30
```

Pass its reported link file to the detail reader with `--username vtv24news --links-file <path>`. These records retain `discovery.method=target_account`, `discovery.scope=seed`, and `source_specific.tiktok.discovery_surface=profile_web`. Without a link file, `--username` still uses the 13-card creator embed. A browser challenge can prevent profile discovery; a zero-link challenge result does not mean the account has no videos.

On 2026-10-21, the first profile run stopped at a slider challenge with zero links. After manual verification in the visible browser, the same script collected 100 distinct `@vtv24news` links and stopped at the configured limit. The link file is `output/20261021T035811618398Z-profile-vtv24news-links.txt`. The Docker detail reader saved all 100 records with zero failures to `output/20261021T040122392595Z-vtv24news.jsonl`. All 100 records have distinct video IDs, the requested author, publication timestamps, captions, author IDs and follower counts, plus view/like/comment/share/save counters. Their publication timestamps span 2026-10-12 to 2026-10-21 UTC. This confirms that profile scrolling exceeds the creator embed's 13-card limit in this session. The 100-item cap does not establish a complete account history, and the slider still prevents fully unattended collection.

A later run met another slider challenge. After manual verification, profile scrolling reached the raised limit of 300 distinct links (`output/20261021T041816033985Z-profile-vtv24news-links.txt`). All 100 earlier links were present, leaving 200 new links. The detail reader processed those in two 100-video batches with 200/200 saved and zero failures. The combined file `output/20261021-vtv24news-300.jsonl` contains 300 distinct videos from `@vtv24news`, all with publication timestamps and view counters; publication spans 2026-10-05 to 2026-10-21 UTC. This is a capped observation, not proof that 300 is the end of the profile. The challenge recurred on the next browser launch, so manual intervention remains a real operational limit.

It exits with status 2 and `stop_reason=challenge` when TikTok requires verification. To keep the visible window open for one manual verification during a diagnostic run, add `--challenge-wait-seconds 180`. This does not solve challenges unattended. Keep the dedicated profile out of version control because it may contain session data. Only one browser process should use it at a time.

On 2026-10-21, a fresh profile met a slider challenge and found zero links. After one manual verification, repeat searches loaded without another challenge. The first script found 24 links because the mouse wheel was outside TikTok's scrollable results panel. Moving the pointer into the panel and scrolling yielded 86 unique links for `bạo loạn pháp` without another manual action. These are observed search results, not a guarantee of complete coverage or future unattended access. The links were saved at `output/20261020T230012805941Z-search-links.txt` (UTC timestamp).

The detail reader saved 85 of these 86 videos to `output/20261020T230251873648Z-keyword.jsonl`. One URL returned embedded detail with a different video ID and was rejected rather than mislabeled. All 85 saved records have distinct IDs, publication timestamps, captions, and view counts.

After signing into a separate TikTok test account on 2026-10-21, the first automated search still showed a slider challenge and returned zero links. A later manual verification let the same persistent profile collect 100 unique links, the configured limit. The next run collected 100 unique links without manual action; 98 video IDs overlapped between these two signed-in runs. The earlier signed-out run collected 86 links, but search results changed over time and the signed-in runs hit the configured cap, so these counts do not establish that login improves coverage or removes challenges. The signed-in link files are `output/20261021T024010155693Z-search-links.txt` and `output/20261021T024116214519Z-search-links.txt`.

The existing Docker detail reader can consume the emitted link file:

```bash
docker run --rm -i --ipc=host --user "$(id -u):$(id -g)" \
  -v "$PWD/apps/experiments/tiktok:/app" -w /app \
  --entrypoint python thesis-threads-experiment \
  tiktok_experiment.py --keyword "bạo loạn pháp" \
  --links-file output/20261020T230012805941Z-search-links.txt --limit 100
```

Run the unit tests in the same image:

```bash
docker run --rm --user "$(id -u):$(id -g)" \
  -v "$PWD/apps/experiments/tiktok:/app" -w /app \
  --entrypoint python thesis-threads-experiment -m unittest -v \
  test_tiktok_experiment.py test_tiktok_browser_search.py
```
