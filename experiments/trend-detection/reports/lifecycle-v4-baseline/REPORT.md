# Lifecycle Ground Truth and Baseline Report (v0.4 round 1)

- **Date:** 2026-11-23
- **Code revision:** `feat/lifecycle-waves` (`lab waves`, `lab lifecycle`, `lifecycle_backtest.py`)
- **Series scored:** `detect-series-v4-shared-o20` (57 runs every 6h, 21/10 → 04/11 UTC+7, shared-item matching, trends
  written by `lab evaluate` with the production detection and the current lifecycle)
- **Ground truth:** `waves` of each event in [`events.json`](../../events.json), reviewed by Kiệt on 2026-11-23
- **Raw outputs:** `waves.json` and `window-counts.csv` (proposal and the counts behind it), `waves.csv`, `events.csv`,
  `trends.csv` (status path of every stored trend), `summary.json`

## 1. Waves

`lab waves` counts the v3 content items matching each event rule per 6-hour window and reads waves from the **daily
share** of matching items:

- Days, not windows: the windows follow a strong daily cycle (the 06h-12h night window is always the lowest).
- Shares, not counts: the crawl grows about 15 times over the series (368 items on 14/10, 5,613 on 03/11).

Rules (times are window starts in UTC+7, like `start`):

- Pre-event level: share over the 3 days before the onset day.
- End: first full day under 2 times the pre-event level (24 hours back at the old level, Q3); the wave ends at the
  start of that day.
- New wave: once the share has fallen to 0.67 of the peak or lower, a day at 1.5 times that dip starts a new wave.

| Event | Wave | Start | Peak | End |
| --- | ---: | --- | --- | --- |
| organ_donation | 1 | 21/10 18h | 22/10 12h | (next wave) |
| organ_donation | 2 | 28/10 00h | 28/10 12h | (next wave) |
| organ_donation | 3 | 02/11 00h | 02/11 18h | still active on 04/11 |
| iphone_duo | 1 | 21/10 18h | 23/10 12h | 28/10 00h |
| bigbang | 1 | 24/10 12h | 25/10 18h | 27/10 00h |
| california_fitness | 1 | 24/10 12h | 26/10 06h | 01/11 00h |
| halloween | 1 | 30/10 18h | 31/10 18h | 02/11 00h |
| olympia | 1 | 01/11 06h | 01/11 12h | 03/11 00h |

Points checked in the review:

- organ_donation: three waves (22/10 24% of the day's items, 28/10 14%, 02/11 14%, with 6-7% between), as the plan
  expected. The share never returns near the pre-event 0.2%, so the event does not end in the data.
- bigbang: the busiest single window is 24/10 18h (369 items) but the busiest day by share is 25/10 (40% against
  36%), so the peak lands on 25/10 18h. The pre-event level is high (8%, the ramp of 21-23/10 and constant fan
  chatter), so the end comes early, on 27/10.
- olympia: the pre-final buzz of 30-31/10 is inside the pre-event level, not a wave of its own.

## 2. Current lifecycle (before round 2)

| Waves | Detected | Median Detection Delay | Peaks Reported | Median Peak Delay | Events Ending | Ends Reported | Median End Delay | False ENDED | Rises Beyond Waves | Status Changes / Day | Events Split |
| ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| 8 | 7 | 6 h | 7 | 0 h | 5 | 3 | 30 h | 2 | 19 | 3.1 | 3 |

| Event | Waves | Detected | Rises | Status Changes / Day | Trends | End Delay | False ENDED |
| --- | ---: | ---: | ---: | ---: | ---: | ---: | --- |
| organ_donation | 3 | 3 | 9 | 2.9 | 2 | - | 29/10 06h |
| iphone_duo | 1 | 1 | 7 | 3.1 | 1 | 54 h | |
| bigbang | 1 | 1 | 3 | 0.4 | 2 | 30 h | |
| california_fitness | 1 | 0 | 0 | - | 0 | - | |
| halloween | 1 | 1 | 4 | 4.0 | 1 | 6 h | |
| olympia | 1 | 1 | 3 | 3.2 | 2 | - (ended early) | 02/11 06h |

Reading:

- **The status follows the daily cycle, not the waves.** A typical path is `RISING (12h) -> PEAKED (18h, 00h) ->
  FALLING (06h) -> RISING (12h)` every day: 3.1 status changes per day, 19 rises more than there are waves. The
  "detected" and "peak delay" columns look good only because some daily rise or peak falls near every true one.
- **ENDED comes from one quiet night.** `FALLING` for 2 windows ends a trend, which the 06h night window triggers:
  organ_donation ends on 29/10 06h between its second and third waves and comes back as a new trend on 02/11;
  olympia ends on 02/11 06h, the night after the final, and reopens as a new trend at 12h.
- **Late ends where the event fades slowly:** iphone_duo keeps flapping until 30/10 (54 h after the end), bigbang
  until 28/10 (30 h).
- **A trend can wait forever:** a second bigbang trend stays `CANDIDATE` for all 40 remaining runs.
- california_fitness (8-19 items per 6h) never opens a trend; that is a detection matter (A5), not a lifecycle one.

Round 2 (lifecycle v2, ADR-0019) has to bring rises down to the waves (status on a smoothed or daily signal),
remove the false ENDED and the split trends, and keep the detection delay; the same command gives the "after"
numbers.

## 3. Reproduce

```bash
experiments/lab/lab.sh waves --report lifecycle-v4-baseline       # propose waves (copy reviewed ones into events.json)
experiments/lab/lab.sh lifecycle --report lifecycle-v4-baseline   # score the stored trends against events.json
```

Both run the working tree's processor code over the lab database, read-only, in about a minute.

## 4. Limitations

- One crawl and six events; the wave rules are a proposal to review, not a learned model.
- Shares depend on what the crawl collected each day (keywords, seed channels), not on the whole web.
- The lifecycle is scored on trends written by `lab evaluate`; it starts from the trends the production detection
  opened, so a missed onset also hides that event's lifecycle (california_fitness).
