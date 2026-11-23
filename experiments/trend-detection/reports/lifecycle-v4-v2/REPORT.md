# Lifecycle v2 Backtest Report (v0.4 round 2)

- **Date:** 2026-11-23
- **Code revision:** `feat/lifecycle-v2` (`lifecycle.mode = v2`, ADR-0019; `lab lifecycle --replay --grid --split-at`)
- **Series:** `detect-series-v4-shared-o20` (57 runs every 6h, 21/10 → 04/11 UTC+7, shared-item topic matching)
- **Ground truth:** reviewed `waves` in [`events.json`](../../events.json) ([round 1 report](../lifecycle-v4-baseline/REPORT.md))
- **Outputs:**
  - [`before/`](before): v1, the trends stored by the series' own evaluation.
  - [`replay/`](replay): v2 replayed in memory, plus `grid.csv` (36 settings).
  - [`after/`](after): v2 trends written by `EVALUATE_TRENDS` (`lab evaluate --set lifecycle.mode="v2" --set topic_namespace="detect-series-v4-lifecycle-v2"`).
  - Each folder has `full/`, `first-half/` (21-28/10) and `second-half/` (28/10-04/11).

## 1. Calibration

The status rules mirror the wave rules of the ground truth (dip to 0.67 of the peak, rise of 1.5 times the dip, end
at twice the pre-event level), so the thresholds are chosen on the first half and reported on the second.

- **Grid:** `dip_ratio` 0.6 / 0.67 / 0.75, `rise_ratio` 1.3 / 1.5 / 2.0, `end_peak_fraction` 0.1 / 0.15 / 0.2 / 0.25.
- **Result:** the first half does not separate the settings. Every setting with `rise_ratio = 1.5` gives the same
  numbers, and 1.3 adds a rise beyond the waves. The defaults (0.67, 1.5, 0.15) are kept, with no further tuning.
- **Replay check:** the stored v2 trends match the in-memory replay status for status, so the 1-minute replay loop can be trusted.

## 2. Results

| Part | Lifecycle | Waves Detected | Rises Beyond Waves | Status Changes / Day | False ENDED | Events Split | Median End Delay | Median Peak Delay |
| --- | --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| Full | v1 | 7/8 | 19 | 3.1 | 2 | 3 | 30 h | 0 h |
| Full | **v2** | 7/8 | **5** | **1.2** | **1** | **1** | **12 h** | 18 h |
| First half (calibration) | v1 | 4/5 | 10 | 2.9 | 0 | 1 | - | 6 h |
| First half (calibration) | v2 | 4/5 | 1 | 1.8 | 1 | 1 | 12 h | 18 h |
| **Second half (test)** | v1 | 4/4 | 7 | 3.2 | 2 | 2 | 6 h | 0 h |
| **Second half (test)** | **v2** | 4/4 | **2** | **1.2** | **0** | **0** | 15 h | 15 h |

| Event | Trends (v1 → v2) | Rises (v1 → v2) | Status Changes / Day | False ENDED (v1 → v2) | End Delay (v1 → v2) |
| --- | ---: | ---: | ---: | --- | --- |
| organ_donation | 2 → **1 (3 waves)** | 9 → 5 | 2.9 → 1.0 | 29/10 → none | - |
| iphone_duo | 1 → 1 | 7 → 1 | 3.1 → 2.3 | none → 25/10 06h | 54 h → - |
| bigbang | 2 → 2 | 3 → 4 | 0.4 → 1.1 | none | 30 h → 12 h |
| california_fitness | 0 → 0 | 0 | - | - | - |
| halloween | 1 → 1 | 4 → 1 | 4.0 → 1.6 | none | 6 h → 12 h |
| olympia | 2 → **1** | 3 → 1 | 3.2 → 1.2 | 02/11 → **none** | - → 18 h |

Reading:

- **The daily cycle is gone.** Status changes per day fall from 3.1 to 1.2, and rises beyond the waves from 19 to 5
  (7 to 2 on the test half). Most remaining "rises" are PEAKED → RISING on a new peak inside a wave, which the metric
  counts like a new rise.
- **Waves stay on one trend.** organ_donation is one trend with three waves: it revives on 28/10 00h and 02/11 06h
  instead of ending on 29/10 and reopening. Olympia no longer ends the night after the final.
- **Ends come closer to the truth.** The median end delay is 12 h instead of 30 h, and iPhone and BIGBANG no longer
  flap for days after the event.
- **Peaks are reported later.** The 24-hour share is a trailing signal, so PEAKED or FALLING comes 15-18 h after the
  busiest window, against "0 h" for v1, whose daily PEAKED lands near any peak by chance. This is the price of a status
  that does not move with the time of day.
- **Remaining errors:**
  - iPhone ends on 25/10 06h while the ground truth runs to 28/10. The topic's own share falls under 0.15 of its peak
    faster than the rule-matched share, because the topic keeps only part of the iPhone posts.
  - BIGBANG keeps a second, small trend that is dismissed after 24 h. Its main trend revives on 01/11 on fan chatter
    the ground truth does not count as a wave.
  - California Fitness never opens a trend. That is a detection matter (A5).

## 3. Reproduce

```bash
experiments/lab/lab.sh lifecycle --report lifecycle-v4-v2/before --split-at 2026-10-28T00:00:00+07:00
experiments/lab/lab.sh lifecycle --report lifecycle-v4-v2/replay --replay --grid --split-at 2026-10-28T00:00:00+07:00
experiments/lab/lab.sh lifecycle --report lifecycle-v4-v2/after --trend-namespace detect-series-v4-lifecycle-v2 \
  --split-at 2026-10-28T00:00:00+07:00
experiments/lab/lab.sh view --series detect-series-v4-shared-o20 --trend-namespace detect-series-v4-lifecycle-v2
```

## 4. Limitations

- **Small sample:** six events and eight waves. The test half has four waves.
- **Shared idea with the ground truth:** both use the 24-hour share and the same ratios. The ground truth was reviewed
  by eye and the thresholds were not tuned on the test half, but the agreement is still partly by construction.
- **Topic share differs from event share:** the lifecycle sees a topic's share, while the ground truth uses the
  share of posts matching the event rule. They differ when a topic holds only part of an event (iPhone).
