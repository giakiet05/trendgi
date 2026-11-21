# Trend Detection Backtest Report (v0.3 Final Code)

- **Date:** 2026-11-21
- **Code revision:** `feat/trend-detection` (post Mục 3.9: `min_baseline_total=50` published-volume coverage gate, `TrendScore` removed)
- **Dataset:** `detect-series-v3` (57 runs, every 6h from `2026-10-21 00:00` to `2026-11-04 00:00` UTC+7, 37,171 v3 documents)
- **Benchmark:** [`experiments/trend-detection/events.json`](../../events.json) (6 events + 4 ongoing controls, `match_share = 0.3`)
- **Raw outputs:** [`full/`](full/), [`first-half/`](first-half/), [`second-half/`](second-half/) (`summary.csv`, `summary.json`, `detections.csv`)

## 1. Summary Comparison Across Splits

Production setting in `deploy/processing.env`: `z_threshold = 6.0`, `min_items = 10`, `min_channels = 3`, `baseline_mode = share`, `window = 6h`, `baseline_days = 3`, `min_baseline_total = 50`.

### Full Series (14 days: 21/10 – 04/11, 57 runs, 6 events + 4 controls)

| Detector | Recall | Events Found | Median Delay | False Alarms / Day | Unmatched Onsets | Control Onsets | Total Onsets |
| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| `v0.2` (`old`) | 0.833 | 5 / 6 | -18.0 h | 8.00 | 90 | 22 | 144 |
| `BERTrend` baseline | 0.833 | 5 / 6 | 0.0 h | 7.86 | 93 | 17 | 128 |
| **v0.3 Production (`z=6, n>=10, ch>=3, share, 6h`)** | **0.833** | **5 / 6** | **6.0 h** | **0.86** | **7** | **5** | **22** |
| v0.3 Grid Best (`z=8, n>=20, ch>=2, share, 6h`) | 0.833 | 5 / 6 | 6.0 h | 0.36 | 3 | 2 | 15 |

### First Half — Calibration Split (21/10 – 28/10, 29 runs, 4 events)

| Detector | Recall | Events Found | Median Delay | False Alarms / Day | Unmatched Onsets | Control Onsets | Total Onsets |
| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| `v0.2` (`old`) | 0.750 | 3 / 4 | 18.0 h | 5.86 | 34 | 7 | 57 |
| `BERTrend` baseline | 0.750 | 3 / 4 | 24.0 h | 5.86 | 38 | 3 | 54 |
| **v0.3 Production (`z=6, n>=10, ch>=3, share, 6h`)** | **0.750** | **3 / 4** | **18.0 h** | **0.43** | **3** | **0** | **10** |
| v0.3 Grid Best (`z=6, n>=20, ch>=2, share, 6h`) | 0.750 | 3 / 4 | 18.0 h | 0.14 | 1 | 0 | 8 |

### Second Half — Out-of-Sample Validation Split (28/10 – 04/11, 29 runs, 2 events)

| Detector | Recall | Events Found | Median Delay | False Alarms / Day | Unmatched Onsets | Control Onsets | Total Onsets |
| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| `v0.2` (`old`) | 1.000 | 2 / 2 | -21.0 h | 10.86 | 59 | 17 | 97 |
| `BERTrend` baseline | 1.000 | 2 / 2 | -3.0 h | 10.86 | 60 | 16 | 85 |
| **v0.3 Production (`z=6, n>=10, ch>=3, share, 6h`)** | **1.000** | **2 / 2** | **3.0 h** | **1.29** | **4** | **5** | **12** |
| v0.3 Grid Best (`z=8, n>=5, ch>=2, share, 6h`) | 1.000 | 2 / 2 | 3.0 h | 0.57 | 2 | 2 | 7 |

## 2. Per-Event First Detection Delay (Full Series, hours relative to onset)

Negative values indicate pre-event buzz detected within 24 hours before the main onset; `missed` means no detection within `[-24h, +48h]`.

| Event | `v0.2` (`old`) | `BERTrend` | **v0.3 Production (`z=6`)** | v0.3 Grid Best (`z=8`) |
| --- | ---: | ---: | ---: | ---: |
| `organ_donation` (21/10 18:00) | +18.0 h | +30.0 h | **+18.0 h** | +18.0 h |
| `iphone_duo` (21/10 18:00) | +24.0 h | +24.0 h | **+42.0 h** | +42.0 h |
| `bigbang` (24/10 12:00) | -24.0 h | -24.0 h | **-12.0 h** | +6.0 h |
| `california_fitness` (24/10 12:00) | missed | missed | **missed** | missed |
| `halloween` (30/10 18:00) | -24.0 h | 0.0 h | **+6.0 h** | +6.0 h |
| `olympia` (01/11 06:00) | -18.0 h | -6.0 h | **0.0 h** | +6.0 h |

## 3. Key Takeaways vs. Previous 2026-11-19 Run

1. **Zero regression from switching coverage gate to `published_at` (`min_baseline_total=50`):** Recall (`0.833` full, `0.750` first half, `1.000` second half), median delay (`6.0 h` full, `3.0 h` second half), and false alarms per day (`0.86` full, `0.43` first half, `1.29` second half) match the 2026-11-19 run exactly while removing the 3-day cold-start lock on backfilled crawls.
2. **9.3x false-alarm reduction over v0.2 / BERTrend:** Production v0.3 cuts false alarms on the full series from `8.00 / day` (v0.2) and `7.86 / day` (BERTrend) down to `0.86 / day` at identical recall (`5 / 6`), and cuts ongoing control detections (`france_unrest`, `gold`, `stocks`, `crypto`) from `22` / `17` down to `5` (`crypto`: 0, `gold`: 1, `france_unrest`: 1, `stocks`: 4 across 57 runs).
3. **Known limitation:** `california_fitness` is missed by all detectors because HDBSCAN only formed a dedicated cluster after the 48-hour recall horizon (clustering-stage limitation, not detection-stage).
4. **Next validation step:** Deploy continuously on the homeserver to collect a larger, more diverse multi-week dataset and re-benchmark on live continuous data (removing one-off crawl bias A8).
