# TikTok CAPTCHA: solver never ran on rotate v2 (05/12/2026)

Branch `fix/tiktok-captcha-settle`. Files: `apps/scraper/tiktok/src/tiktok_scraper/captcha.py`, `challenge_observation.py`, tests in `apps/scraper/tiktok/tests/`.

## Symptom

Kiệt reported that the production TikTok scraper keeps hitting the rotate v2 CAPTCHA and that it is not solved automatically.

## Evidence (read-only, homeserver `run_logs`, `source=tiktok`)

| Day | `captcha_solved` | solver attempts | `captcha_layout_unknown` | manual waits |
|---|---|---|---|---|
| 26/11 | 10 (rotate_v2) | 12 | 8 | 3 |
| 04/12 | 0 | 0 | 9 | 15 |
| 05/12 (until 12:00 VN run) | 0 | 0 | 2+ | 7+ |

- Production runs `v0.9.3`, `TIKTOK_CAPTCHA_SOLVER=local`, Patchright + Chrome, headed, manual wait 600 s.
- No `captcha_attempt_failed`, `captcha_answer_rejected` or `captcha_solved` since 04/12: the in-page solver never got an image. Every challenge stopped at layout identification and fell back to the manual wait, then the target timed out.
- The rotate v2 selectors have not changed since 25/11. A bounded probe on 04/12 15:18 VN observed the rotate v2 identifier with the existing selectors, but single DOM calls took up to 916 ms (host was swapping: load average 75-85, swap 4/4 GB).
- Scheduled run `01a24492-edf9-7075-955f-a76c5ca60d03` (05/12 12:00 VN): detector found no layout at 05:00:54, and the passive observation 2 s later found a known layout (`captcha_layout_observation_changed`).

## Root cause

`solve_challenge` identified the layout exactly once, right after `page_has_challenge` reported a challenge, with a 250 ms visibility wait per layout. The challenge container and its text appear before the rotate images render; when identification missed, the solver returned `False` immediately and never looked again. On 26/11 this race already lost about a third of challenges; with the host under memory pressure from 04/12 it lost all of them.

A second, unverified possibility was that some challenges render inside an iframe, which `identify_captcha` never searched (the detector does match `iframe[src*=captcha]`).

## Change

1. **Settle wait:** `settle_captcha` polls `locate_captcha` every 0.5 s for up to `LAYOUT_SETTLE_SECONDS` (10 s), bounded by the target budget, and stops early when the challenge disappears. When it had to wait, `captcha_layout_settled` logs the wait time.
2. **Frame-aware:** `locate_captcha` searches the page and every child frame, returning the scope that holds the challenge. Image reads, rotation feedback, refresh and submit run in that scope; the mouse stays on the page (boxes are main-viewport coordinates). Solver logs carry `in_frame`.
3. **Diagnostics:** `captcha_layout_unknown` and related events now include `page_skeleton` and per-frame `{host, skeleton}`: tag names, sanitized class/id tokens, sizes, image `complete`/natural size, draggable flag. No text, attributes, URLs or image data are read.

4. **Measure the located layout:** the local solver used to re-locate the challenge to measure the ring and disc, and that second lookup could miss on a slow page (`CAPTCHA_KIND_UNSUPPORTED`, which wasted one attempt and refreshed the challenge; seen on 26/11 and in probe 2 below). `answer_challenge` now binds the sizes of the layout it already located (`InPageSolver.with_sizes`).
5. **Stdout logs:** `scraper_shared.logging.JsonFormatter` now emits `settle_seconds` and `in_frame` (run logs already kept every extra field).

The solving algorithm, drag path, detector selectors and manual-wait policy are unchanged.

## Tests

Docker, image `ghcr.io/giakiet05/thesis-tiktok-scraper:main`, `--network none`, read-only source, 2 CPU / 2 GiB.

- Full TikTok suite: **188/188 passed** (includes the Patchright + Google Chrome re-run of the solver fixtures). Shared suite: 114 passed, 3 skipped.
- New tests: rotate images rendered 1.5 s late are waited for and solved (and the stdout JSON carries `settle_seconds`/`in_frame`); rotate challenge inside a `srcdoc` iframe is located, read, dragged and solved; the local solver measures the located layout even when re-location would fail; unknown layout logs a skeleton without page text or image data.
- Regression proof: the three new solver tests **fail against the previous `captcha.py`**.
- Ruff 0.17.5: clean. `git diff --check`: clean.
- Adjusted tests: `test_headless_challenge_never_attempts_manual_wait_or_solution` patches the settle time to 0 (its mock page returns from waits instantly); the observation test checks the first evaluate call's 250 ms timeout.

## Local live probe

Image built from the branch (`thesis-tiktok-scraper:captcha-settle`), local profile `apps/scraper/tiktok/.session`, headed on Xvfb, solver `local`, manual wait 0, in-memory publisher (nothing sent to Kafka or the database), script `probe.py`.

- Targets `vtv24news`, `linhbarbie`, `dangthuhaf`, 5 links each: poll `01a244c1-a9e5-7428-af31-7c0baea175ae` **HEALTHY**, 3/3 targets, 8 items, 0 failures.
- TikTok did not challenge the local session, so this only shows that normal collection is unaffected.

## Homeserver live probes

Production profile volume `hqozrlpj0xfklizvjajzc8lc_tiktok-session`, same release image `v0.9.3` with only the changed files copied over (SHA-256 checked against the branch), headed on Xvfb, solver `local`, **manual wait 0** (nobody touched the viewer), in-memory publisher, image downloads and transcripts off. Preflight: no active scraper run on any source; the next scheduled TikTok run was 18:00 VN. Script `/tmp/tiktok-captcha-settle/run-probe.sh` stops the original container, runs the probe and always restarts the original (verified `running healthy` on `v0.9.3` after every probe).

| Probe (UTC, 05/12) | Code | Targets (limit 10) | Challenge handling | Result |
|---|---|---|---|---|
| 1, 05:54-05:59, poll `01a244c4-f6b7-7312-a1b3-15115692bd1d` | settle + frames + diagnostics | odaycotrendbymznews, odaycosaobymznews, saigonodaybymznews | rotate v2 identified after ~4 s; attempt 1 rejected, **attempt 2 solved** | HEALTHY, 3/3 targets, 21 items |
| 2, 06:02-06:08, poll `01a244cc-25b6-73cb-aee5-385fd9a60a5a` | + stdout fields | kienkhongngu_official, odayconhacbymznews, odayxemgibymznews, saostarofficial, tiin.vn | settled after **3.94 s**, page (not frame); attempt 1 `CAPTCHA_KIND_UNSUPPORTED` (re-location miss), **attempt 2 solved** | HEALTHY, 5/5 targets, 36 items |
| 3, 06:11-06:14, poll `01a244d4-1475-75e3-b733-615774c82be6` | final (+ measure located layout) | odaycotrendbymznews, odaycosaobymznews, saigonodaybymznews | settled after **5.8 s**, page; **attempt 1 solved** | HEALTHY, 3/3 targets, 21 items |

The previous code would have given up on all three challenges: it looked for the layout once (about 1.5 s in total) and the layout needed 3.9-5.8 s to render. No challenge was rendered inside a frame, so hypothesis B was not observed; frame support stays as a cheap safeguard.

Evidence on the homeserver: `/tmp/tiktok-captcha-settle/out-20261205T055432Z/`, `out-20261205T060230Z/`, `out-20261205T061109Z/` (`probe.log`, `summary.txt`). Temporary image `thesis-tiktok-scraper:captcha-settle-probe` is still on the host.

## Caveats

- Three challenges solved out of three challenges seen, on one day. The rotate answer itself can still be rejected (probe 1), which the existing three attempts with refresh cover.
- The homeserver still swaps heavily (3.6/4 GB swap used); this is what made the render slow and is a separate resource issue.
- Production keeps running `v0.9.3` until this branch is released.
