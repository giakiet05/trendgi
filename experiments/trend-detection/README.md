# Trend detection evaluation (v0.3)

Benchmark and offline evaluation for the new trend detection (seasonal baseline + Poisson z-score),
see v0.3.0-plan.md (local reference: `docs/plans/v0.3.0-plan.md`) section 3.5. Everything here reads MongoDB only.

## Data available (checked 2026-11-19, read-only)

Observations in `trend_detection.item_observations` by collection day (UTC+7):

| Collected | Observations | Note |
| --- | --- | --- |
| 2026-11-03 | 45,712 | The 66k ground-truth crawl |
| 2026-11-04 | 21,105 | The 66k ground-truth crawl |
| 2026-11-07 | 6 | Scheduler test |
| 2026-11-10 | 877 | Manual news and Threads runs |

The Kafka backlog is 0 (every message is ingested), so Kafka's 30-day retention loses nothing.
There is **no continuous collection after 2026-11-04**: the "validation" period of the plan does
not exist yet. Validation has to come from new data (round 0 of the plan) or, until then, from
holding out events of the 66k crawl.

Documents by publication day grow from 372 (15/10) to 5,628 (03/11) across every source, news
included (153 to 2,631 per day). A one-off crawl sees recent days more completely than older ones,
so raw counts rise for every topic over time. This is the crawl bias A8; gold and stock topics
follow the same curve. The evaluation therefore compares a raw-count baseline with a
volume-normalised one (expected count = baseline share of the topic times the current total).

## Benchmark

[`events.json`](events.json): six events with an onset (organ donation draft law, iPhone Duo,
BIGBANG concert, California Fitness closures, Halloween, Olympia final) and four ongoing controls
(France unrest, gold, stocks, crypto) that should not be detected. Start times were read from
6-hour counts of documents matching each rule and still need Kiet's review. A topic matches an event
when at least 30% of its members match the rule (0.5 missed topics that mix an event with related
chatter, e.g. gym posts around the California Fitness closures).

Metrics, per detector and parameter set:

- Recall: events whose topic is detected in any run from 24 hours before to 48 hours after the start.
- Delay: hours from the event start to the first such detection (negative when early).
- False alarms per day: onsets (newly detected topics) matching no event, plus onsets of controls.
  Unmatched topics include real news outside the benchmark, so this is an upper bound.

## How to reproduce

All commands run the processor image of this branch (`TAG=trend-detection`) on the deploy stack's
`deploy_backend` network against the disposable `lab-mongo`. The scoring container is capped at 3 GB:
an uncapped first attempt kept every document text in memory and pushed the host into OOM.

1. `lab build --base-run 01a1d95c-0899-72d8-bd8e-cb88bd660935 --version v3 --since 2026-10-14T00:00:00+00:00`
   (37,171 v3 documents).
2. `lab run --base-run 01a1d95c-... --name detect-series-v3 --version v3 --allow-embed
   --set 'coverage_start="2026-10-14T17:00:00+00:00"' --from 2026-10-21T00:00:00+07:00
   --to 2026-11-04T00:00:00+07:00 --step-hours 6` (57 runs, about 1 hour; 13,754 documents embedded
   through Modal). Run list: `experiments/lab/runs/detect-series-v3/runs.jsonl`, split into
   `runs-first-half.jsonl` (21-28/10) and `runs-second-half.jsonl` (28/10-04/11).
3. `lab detect --runs-file <runs> --events events.json --output reports/detect-series-v3/<part>`
   for `full`, `first-half` and `second-half` (about 13 minutes for the full series).

To read the topics and trends of a series rather than its scores, run
`experiments/lab/lab.sh view --series <series>`: it writes `experiments/lab/runs/<series>/view.html` (git-ignored, a
few seconds, read-only), a static page to open in a browser. The dashboard cannot show a lab series because it reads
a whole database, while every lab experiment shares the `lab` database.

## Results (2026-11-19)

Reports: [`reports/detect-series-v3`](reports/detect-series-v3)`/{full,first-half,second-half}` (`summary.csv` for every setting,
`summary.json` for the best one and the references, `detections.csv` per run and topic). The grid
covered z in {3, 4, 5, 6, 8}, min items in {5, 10, 20}, min channels in {2, 3}, count and share
modes, and 6-hour, 24-hour and 6+24-hour windows (180 settings).

Chosen on the first half, checked unchanged on the second half:

| Second half | Recall | Median delay | False alarms per day |
| --- | --- | --- | --- |
| v0.2 rule | 1.0 | -21 h | 10.9 |
| BERTrend baseline | 1.0 | -3 h | 10.9 |
| New (z 6, share, 6 h) | 1.0 | 3 h | 1.3 |

An earlier version of this table gave 6 h and 1.1 for the new detector; those are the numbers of
`min_items = 20`, not of the chosen `min_items = 10`.

Whole series: recall 0.83 (5 of 6) for all three detectors; false alarms per day 8.0 (v0.2), 7.9
(BERTrend) and 0.86 (new, z 6, min items 10, min channels 3). California Fitness is missed by
every detector: the event only became its own cluster after the 48-hour horizon. The method and the
reading of these numbers are in [docs/trend-detection.md](../../docs/trend.md).

## Results on the final v0.3 code (2026-11-21)

Same series and grid, rescored after the coverage gate moved to published volume
(`min_baseline_total = 50`) and `TrendScore` was removed: [`reports/detect-series-v3-final`](reports/detect-series-v3-final)
([REPORT.md](reports/detect-series-v3-final/REPORT.md)). The chosen setting gives the same numbers
as on 2026-11-19 in every split, so the new coverage gate costs nothing on this data.

The three files directly under `reports/detect-series-v3/` are a superseded first scoring
(recall counted onsets only, match share 0.5, z up to 5); keep them only to compare the scoring change.

## GENERAL scope gate and topic continuity (v0.4 round 0, 2026-11-23)

Same series rescored with the detection `scope` gate (`general_scope` = allow / block / raise) on top of the
v0.3 production setting: [`reports/detect-series-v4-scope`](reports/detect-series-v4-scope)
([REPORT.md](reports/detect-series-v4-scope/REPORT.md)). `allow` reproduces the v0.3 numbers; `block` keeps
recall 0.83 and the 6-hour median delay and lowers false alarms per day from 0.86 to 0.57 (0.43 to 0.14 on
the first half, 1.29 to 1.00 on the second). Each report also has `scope-audit.csv` (topics the detector opens,
with the LLM scope and an empty `review_scope` column) and `continuity.csv` (how each event's documents spread
over topic IDs across runs). Reviewed audits are summarized with
`python3 -I experiments/trend-detection/scope_review.py <reviewed scope-audit.csv>`.

Same day, the scope question was rewritten twice (`topic-analysis-v4`, then `v5` with a single `NOISE` scope and
channel/day counts in the evidence) and the 50 topics re-analyzed. With v5, `block` keeps recall and delay and lowers
false alarms per day from 0.86 (v0.3) to 0.21; `block` and v5 are the chosen settings
([REPORT.md](reports/detect-series-v4-scope/REPORT.md) sections 5 and 6).

Faster loop: `experiments/lab/lab.sh detect --name <report> --grid production` scores only the production setting
and the scope variants, writes `full/`, `first-half/` and `second-half/` from one read of the series, and runs the
working tree's processor code mounted over the image's package, so Python-only changes need no image rebuild
(49 seconds instead of about 14 minutes for the 180-setting grid). Use `--grid full` when re-choosing detection
parameters. Topic re-analysis after a prompt change: `lab evaluate --runs-file <runs.jsonl> --analyze --skip-trend-analysis`.

## Topic matching (v0.4 round 0b)

`MATCH_TOPICS` can match by shared content items (`topic_match_mode=shared_items`) instead of centroid cosine. Two
clean series (each lab series now has its own `topic_namespace`, and candidates must be created no later than T) were
replayed and scored: [`reports/detect-series-v4-matching`](reports/detect-series-v4-matching)
([REPORT.md](reports/detect-series-v4-matching/REPORT.md)). Detection is unchanged (recall 0.83, 0.21 false alarms per
day with `block`); links of a topic ID to unrelated content drop from 57 to 0. Chosen: `shared_items` with
`topic_match_min_overlap = 0.2` ([ADR-0018](../../docs/adr/0018-topic-matching-by-shared-items.md)).

Fast loop for matching changes: `experiments/lab/lab.sh rematch --name <report> [--runs-file <series>/runs.jsonl]
[--thresholds 0.75] [--min-overlaps 0.1,0.2,0.3]` replays only `MATCH_TOPICS` in memory over a finished series'
stored clusters and writes `continuity.csv` and `matching.csv` per setting plus `summary.csv` (about a minute for
five settings over 57 runs; no LLM, nothing written to MongoDB). Re-run the full series (`lab run --from/--to`, about
40 minutes, then `lab evaluate --analyze`) only for the final detection numbers.

## Lifecycle ground truth (v0.4 round 1)

Each event in `events.json` has `waves` (start, peak, end) proposed by `experiments/lab/lab.sh waves --report <report>`
from the daily share of matching items, and `experiments/lab/lab.sh lifecycle --report <report>` scores a series'
stored trends against them: detected waves, peak and end delays, false ENDED, rises beyond the waves, status changes
per day, split events. Baseline of the current lifecycle: [`reports/lifecycle-v4-baseline`](reports/lifecycle-v4-baseline)
([REPORT.md](reports/lifecycle-v4-baseline/REPORT.md)): the status follows the daily cycle (3.1 changes per day, 19
rises beyond 8 waves) and one quiet night ends a trend (2 false ENDED).

## Lifecycle v2 (v0.4 round 2)

`lifecycle.mode = "v2"` moves trend status on the topic's 24-hour share against the share frozen at opening, and keeps
one trend across waves ([ADR-0019](../../docs/adr/0019-trend-lifecycle-v2.md)). Backtest:
[`reports/lifecycle-v4-v2`](reports/lifecycle-v4-v2) ([REPORT.md](reports/lifecycle-v4-v2/REPORT.md)). On the test half,
status changes per day drop from 3.2 to 1.2, rises beyond the waves from 7 to 2, false ENDED from 2 to 0 and split
events from 2 to 0; peaks are reported 15-18 h later. Fast loop for lifecycle changes:
`experiments/lab/lab.sh lifecycle --report <report> --replay [--set key=value] [--grid] [--split-at <time>]`
replays opening and lifecycle v2 in memory (about a minute, nothing written).
