# Existing subtitle experiment

For resumable JSONL enrichment using the production adapters, see
[the backfill script](README.backfill.md). The historical experiment below remains unchanged.

Probe Vietnamese subtitle text from existing TikTok and YouTube videos, without
fetching audio/video files, running speech recognition, or changing production
scrapers. The experiment uses Python's standard library and an existing Docker
image; it installs no packages and reads no `.env` or saved login credentials.

## Input and selection

The default experiment used the existing 2,000-record Kafka-export sample. It
selected 10 unique videos per platform with seed 42, including five seed-channel
and five keyword-search discoveries where available. This is a small technical
feasibility sample, not a population-wide availability estimate.

## How it works

- TikTok: read `video.subtitleInfos` from the public video detail page, then select
  an advertised Vietnamese subtitle track. Both `vi` and `vie-VN` are recognized.
- YouTube: read the public client metadata key embedded in the watch page, request
  player caption metadata, and fetch one Vietnamese track. The public player
  client interface follows the approach in
  [youtube-transcript-api](https://github.com/jdepoix/youtube-transcript-api/blob/master/youtube_transcript_api/_transcripts.py)
  and its
  [client settings](https://github.com/jdepoix/youtube-transcript-api/blob/master/youtube_transcript_api/_settings.py).
  This is an unofficial web interface, not the YouTube Data API or a guaranteed
  stable service. The library itself is not installed or vendored.
- TikTok track discovery was checked against
  [yt-dlp's extractor](https://github.com/yt-dlp/yt-dlp/blob/master/yt_dlp/extractor/tiktok.py#L308-L359).
- Prefer an explicitly manual YouTube track when both manual and automatic tracks
  are available. TikTok's automatic/manual origin remains null if not observed.
  Do not translate absent languages automatically.
- Parse JSON3, utterance JSON, timed-text XML, WebVTT, or SRT into text and timings.
  Preserve original track language, provenance and item identity. Consecutive
  identical cue text is omitted from the combined text, not the stored segments.
- Fetch HTML and subtitle text only. Known audio/video URL extensions and media
  MIME types are rejected. TikTok was observed advertising a WebVTT track with
  `video/mp4` MIME: only an explicitly declared WebVTT track may receive a bounded
  64-byte inspection; continue only if those bytes identify `WEBVTT`. An actual
  binary resource stops after that inspection and is never saved.
- Bound HTML/player metadata to 5 MiB and subtitle text to 2 MiB per response.
  Page bodies, signed caption URLs, cookies and API client keys are not persisted.
- Stop a source on explicit access rejection, login requirement or challenge; stop
  after three consecutive inconclusive metadata/network outcomes. No proxy
  rotation, CAPTCHA solving, media download, or automatic login is implemented.

## Run

From the repository root, use a new output directory each time:

```bash
docker run --rm --network bridge --read-only \
  --user "$(id -u):$(id -g)" --cpus 1 --memory 256m \
  --tmpfs /tmp:rw,size=64m,mode=1777 \
  --mount type=bind,src="$PWD/experiments/transcripts",dst=/work \
  --mount type=bind,src="$PWD/experiments/bertopic/data/samples",dst=/data,readonly \
  -w /work -e PYTHONDONTWRITEBYTECODE=1 python:3.14-slim \
  python main.py --input /data/raw-posts.sample-2000.jsonl \
  --output /work/output/manual-run-1 --per-source 10 --delay 3
```

Use `--sources tiktok` or `--sources youtube` for a single source. Existing output
is never overwritten. Results are written after each video, including failures
and items not attempted after a source stops. A normal process exit means the
experiment completed, not that every video yielded text.

Test without network:

```bash
docker run --rm --network none --read-only \
  --user "$(id -u):$(id -g)" --tmpfs /tmp:rw,size=64m,mode=1777 \
  --mount type=bind,src="$PWD/experiments/transcripts",dst=/work,readonly \
  -w /work -e PYTHONDONTWRITEBYTECODE=1 python:3.14-slim \
  python -m unittest discover -s tests -v
```

## Artifacts

Each ignored `output/<run>/` directory contains:

- `inputs.jsonl`: frozen video identities, URLs, original title/caption and discovery.
- `results.jsonl`: per-video status/evidence, subtitle provenance, text and timings.
- `summary.json`: attempts, outcomes, input SHA-256 and elapsed time.

Only `success` means subtitle text was actually downloaded and parsed. Missing
metadata, an empty HTTP-200 caption response, or a challenge does not prove that
no transcript exists. Language `vi` does not prove the original video is spoken
in Vietnamese, and subtitle text is not a verified account of real events.

## Observed results on 2026-11-05

19 unit tests passed in Docker. The final combined run is
`output/http-20261105-v3` and took 56.61 seconds:

| Platform | Selected | Attempted | Text retrieved | Other outcomes |
| --- | ---: | ---: | ---: | --- |
| YouTube | 10 | 10 | 10 | None |
| TikTok | 10 | 1 | 0 | One challenge; nine not attempted |

YouTube yielded 80,501 characters. The final run's three JSON artifacts total
358,291 bytes, including original captions, transcripts and cue timings.

After a pause, a single TikTok smoke test succeeded. The final TikTok-only run
`output/tiktok-final-20261105` then retried the same 10 selected videos:

| Platform | Selected | Attempted | Text retrieved | Other outcomes |
| --- | ---: | ---: | ---: | --- |
| TikTok | 10 | 8 | 7 | One challenge; two not attempted |

It yielded 11,929 characters in 38.91 seconds, including captions of 302–7,554
bytes per successful video. The verified combined outcome is therefore 10/10
YouTube and 7/10 selected TikTok videos, not 100% access or caption coverage.
`output/REVIEW-20261105.md` contains original-caption and transcript excerpts for
manual inspection. The output remains small text files; no media is archived.

Earlier diagnostic runs are retained:

- `http-20261105-v1`: all 10 YouTube watch-page caption URLs returned HTTP 200 with
  empty bodies. Nine TikTok pages exposed `vie-VN` subtitle links; one exposed no
  tracks. The first language matcher did not recognize the three-letter code;
  that classification bug was corrected and is covered by a regression test.
- `tiktok-20261105-v2`: eight caption requests were rejected by the initial strict
  MIME guard, one page had unavailable metadata, and one had no observed track.
  HEAD inspection confirmed a WebVTT metadata entry had a 5,490-byte response
  advertised as `video/mp4`; the signature-validated path is implemented/tested,
  and the later TikTok-only run verified that this path retrieves actual text.
- `youtube-player-diagnostic-20261105.json`: requesting the normal player metadata
  interface yielded real Vietnamese caption text, unlike the watch-page URL.
- `tiktok-browser-diagnostic-20261105.json`: ordinary isolated Chromium with
  fetch/XHR, images and media blocked returned no usable video metadata. This
  restricted browser diagnostic does not prove a normal logged-in browser would
  fail. No CAPTCHA was solved or existing browser session opened.

Conclusion: existing captions from both platforms are feasible in this sample
with little storage. TikTok access was intermittent and stopped on a challenge;
two videos remain unattempted in the final run. Neither source should
be made a mandatory prerequisite for accepting an item based on this experiment.
Long/mixed-topic transcripts need a separate text-selection or chunking experiment
before feeding the current MiniLM encoder's 128-token input.
