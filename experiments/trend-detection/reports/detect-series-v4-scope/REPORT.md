# Trend Detection Backtest Report (v0.4 round 0: GENERAL scope gate and topic continuity)

- **Date:** 2026-11-23
- **Code revision:** `feat/topic-scope-gate` (detection `scope` gate with `general_scope` = `allow` / `block` / `raise`; backtest `scope-audit.csv` and `continuity.csv`)
- **Dataset:** `detect-series-v3` (57 runs, every 6h from `2026-10-21 00:00` to `2026-11-04 00:00` UTC+7, 37,171 v3 documents), the same series as the v0.3 report. Only the scoring changed; the pipeline was not replayed.
- **Benchmark:** [`events.json`](../../events.json) (6 events + 4 ongoing controls, `match_share = 0.3`)
- **Topic scopes:** all 50 topics of the series carry an LLM scope (31 `EVENT`, 19 `GENERAL`); no topic was re-analyzed for this report.
- **Raw outputs:** [`full/`](full/), [`first-half/`](first-half/), [`second-half/`](second-half/) (`summary.csv`, `summary.json`, `detections.csv`, `scope-audit.csv`, `continuity.csv`)

## 1. GENERAL scope gate

All rows use the v0.3 production detection (`z = 6`, `n >= 10`, `channels >= 3`, `share`, 6h window). `allow` is the v0.3 behaviour and reproduces the v0.3 report exactly.

| Split | Setting | Recall | Median Delay | False Alarms / Day | Unmatched Onsets | Control Onsets | Total Onsets |
| --- | --- | ---: | ---: | ---: | ---: | ---: | ---: |
| Full (6 events) | `allow` (v0.3) | 0.833 | 6.0 h | 0.86 | 7 | 5 | 22 |
| Full | **`block`** | **0.833** | **6.0 h** | **0.57** | **4** | **4** | **18** |
| Full | `raise`, z >= 8 | 0.833 | 6.0 h | 0.71 | 5 | 5 | 20 |
| Full | `raise`, z >= 10 or 12 | 0.833 | 6.0 h | 0.57 | 4 | 4 | 18 |
| First half (4 events) | `allow` | 0.750 | 18.0 h | 0.43 | 3 | 0 | 10 |
| First half | `block` | 0.750 | 18.0 h | 0.14 | 1 | 0 | 8 |
| Second half (2 events) | `allow` | 1.000 | 3.0 h | 1.29 | 4 | 5 | 12 |
| Second half | `block` | 1.000 | 3.0 h | 1.00 | 3 | 4 | 10 |

Reading:

- Blocking GENERAL removes about a third of the false alarms on the full series and in both halves, with no change in recall or delay. `raise` with a threshold of 10 or more gives the same result, so on this data the extra parameter buys nothing.
- No benchmark event topic is scoped `GENERAL` (see section 2), so by the rule agreed for Q2 the gate should be `block` (chosen in section 6).
- The gate also removes one control onset: the `GENERAL` stock market topic ("Diễn biến chứng khoán, cổ phiếu và lợi nhuận doanh nghiệp").

## 2. Scope audit

[`full/scope-audit.csv`](full/scope-audit.csv) lists the 16 topics the production setting ever opens, with the LLM scope and its probabilities. The `review_scope` column is for the human review; [`scope_review.py`](../../scope_review.py) turns the reviewed file into a confusion matrix.

Before review:

- All six benchmark event topics are scoped `EVENT` (probability 0.92 to 1.00), including both BIGBANG topics (concert and ticket resale).
- The LLM under-uses `GENERAL`: ongoing subjects such as "Các vụ việc công an xử lý hành vi gây rối, đòi nợ", "Thi công và tiến độ các dự án giao thông" (EVENT 0.80) and "Xung đột và căng thẳng quân sự quốc tế" are scoped `EVENT` and pass the gate. Controls also pass as `EVENT`: "Cập nhật và dự đoán giá vàng", "VN-Index giảm sâu và triển vọng thị trường", and the France protests.
- So the gate's precision is good but its reach is limited by the scope prompt. Whether to tighten the prompt depends on the review.

## 3. Topic continuity

[`full/continuity.csv`](full/continuity.csv) follows each event's clustered documents run by run. The main topic is the topic holding most of them; `main_sequence` shows the main topic per run as `id-prefix*runs`.

| Event | Runs Measured | Main Topic Share (median) | Main Topic Changes | Main Sequence (simplified) |
| --- | ---: | ---: | ---: | --- |
| organ_donation | 52 | 0.993 | 1 | other topic for 1 run, then its own topic for 51 runs |
| iphone_duo | 57 | 0.967 | 3 | flips with "Giá điện" for 2 early runs, then its own topic for 50 runs |
| bigbang | 57 | 0.986 | 10 | "Concert BIGBANG" and "vé BIGBANG" trade the lead early; concert topic for 29 runs; then **a second topic ID also named "Concert BIGBANG tại Hà Nội" takes over for the last 12 runs** |
| california_fitness | 47 | 0.989 | 2 | football news topic, then two topics, its own topic for the last 32 runs |
| halloween | 42 | 0.933 | 7 | scattered over general topics before the event, then its own topic for 30 runs |
| olympia | 49 | 0.984 | 6 | pre-final chatter inside the football news topic for 22 runs, then its own topic for 18 runs |

Reading:

- Most changes happen **before** an event has its own cluster: its few early posts sit in a general topic (often "Tin tức bóng đá và các trận đấu").
- One case breaks continuity after the event has its own topic: the BIGBANG concert moves to another BIGBANG topic ID for the last 12 runs. For the lifecycle this means the concert trend would end and a second trend would open (risk A4 in the v0.4 plan).

Correction (same day): the stable IDs above are **not** evidence that the match threshold works. Cosine similarity
between stored topic centroids is high for every pair, related or not: the concert topic scores 0.98 to 0.995 against
the other four BIGBANG topics, but also 0.91 (gold prices), 0.92 (VN-Index), 0.93 (international football) and 0.96
(travel). The `topic_match_threshold` of 0.75 therefore rejects nothing: `MATCH_TOPICS` pairs clusters and topics
greedily by tiny similarity differences, and a new topic is created only when a run has more clusters than candidate
topics. The BIGBANG switch happens when the number of BIGBANG clusters per run changes (two or three while ticket
resale is a separate story, one afterwards), and the single remaining cluster takes whichever BIGBANG topic scores
highest. Retuning the threshold would not help, so plan step 7 was skipped; matching on shared member documents
(with a mean-centred cosine as the comparison) moved to v0.4 round 0b (Q16 in the plan).

Second correction (round 0b, same day): this series matched topics created by earlier lab experiments at a later
time (topic leak across experiments), so the topic IDs and the continuity table above are not what a live run would
produce. Detection numbers are unaffected (a clean re-run gives the same figures). Clean continuity and matching
numbers: [`../detect-series-v4-matching/REPORT.md`](../detect-series-v4-matching/REPORT.md).

## 4. Limitations

- Same series as the v0.3 calibration: this measures the gate on the data used to choose the detection parameters, not on held-out data. Validation is round 5 (live data).
- `topics.analysis` is the latest analysis, not the analysis at each T, so the scope used in early runs may come from a later, larger version of the topic. The existing `flagged` gate shares this look-ahead.
- Continuity is measured on clustered documents only; event documents left as outliers are not counted.

## 5. Scope prompt v4 (same day)

The audit showed the LLM labelling ongoing subjects `EVENT` because each post is a specific incident. The scope
question was rewritten (`topic-analysis-v4`): `EVENT` is one story most posts refer to; `GENERAL` is a recurring
category (many separate incidents, cases, matches, projects or conflicts of one kind) or routine updates and
forecasts, and "several distinct stories of the same kind" is `GENERAL` even when each story is specific. The 50
series topics were re-analyzed (`lab evaluate --analyze --skip-trend-analysis`, 285k input / 24k output tokens);
the previous lab analyses were `topic-analysis-v2`, whose scope question is identical to v3.

Scopes moved from 31 `EVENT` / 19 `GENERAL` to 21 / 29. All six benchmark event topics (and both other BIGBANG
topics) stay `EVENT`. Eleven topics moved to `GENERAL` (fraud trials, traffic accidents, tax policy, quarterly
results, VN-Index, the national volleyball league, road works, the Ukraine war, gold prices, ...); one moved the
other way ("Các clip nấu ăn tại Quán Nhà Haha", a single-creator cooking channel, now `EVENT`; it is never opened).

Rescored in [`../detect-series-v4-scope-prompt-v4`](../detect-series-v4-scope-prompt-v4):

| Split | Setting | Recall | Median Delay | False Alarms / Day | Unmatched Onsets | Control Onsets |
| --- | --- | ---: | ---: | ---: | ---: | ---: |
| Full | `allow` (v0.3) | 0.833 | 6.0 h | 0.86 | 7 | 5 |
| Full | **`block`** | **0.833** | **6.0 h** | **0.21** | **2** | **1** |
| Full | `raise`, z >= 10 or 12 | 0.833 | 6.0 h | 0.29 | 2 | 2 |
| Full | `raise`, z >= 8 | 0.833 | 6.0 h | 0.50 | 4 | 3 |
| First half | `block` / `raise` z >= 10 | 0.750 | 18.0 h | 0.14 / 0.14 | 1 / 1 | 0 / 0 |
| Second half | `block` / `raise` z >= 10 | 1.000 | 3.0 h | 0.29 / 0.43 | 1 / 1 | 1 / 2 |

With the v4 prompt, blocking `GENERAL` cuts false alarms per day by three quarters against v0.3 (0.86 to 0.21)
with no recall or delay cost. `raise` (z >= 10) now differs from `block` by one control onset: the
`GENERAL` "VN-Index giảm sâu, nhà đầu tư dò đáy" topic opens once more, the kind of shock on an ongoing subject
(pattern T5) that `raise` is meant to keep.

## 6. Scope prompt v5 and the chosen setting

`topic-analysis-v5` merges `COMMERCIAL` and `CHITCHAT` into `NOISE` (old labels still read as noise), adds two
counted hints to the evidence (distinct channels with the shares of the three largest, and members per UTC+7
publication day), clips each sample post to 400 characters instead of 800, and drops the stock-price example from
the `GENERAL` description. Re-analysis of the 50 topics: 244k input / 24k output tokens (v4: 285k / 24k).

- Scopes: 18 `EVENT`, 31 `GENERAL`, 1 `NOISE`. All benchmark event topics (eight topics) stay `EVENT`.
- "Quán Nhà Haha" (single-creator cooking channel) moves to `NOISE`. Two more topics move from `EVENT` to `GENERAL`:
  the special consumption tax cut with lower fuel prices, and the search for fallen soldiers' remains (`GENERAL` 0.58).
- "VN-Index giảm sâu" stays `GENERAL`: the one shock-on-an-ongoing-subject case (pattern T5) that a `GENERAL` gate gives up.

Rescored with the production grid only ([`../detect-series-v4-scope-prompt-v5`](../detect-series-v4-scope-prompt-v5),
`lab.sh detect --grid production`, 49 seconds):

| Split | Setting | Recall | Median Delay | False Alarms / Day | Unmatched Onsets | Control Onsets |
| --- | --- | ---: | ---: | ---: | ---: | ---: |
| Full | `allow` | 0.833 | 6.0 h | 0.79 | 6 | 5 |
| Full | **`block`** | **0.833** | **6.0 h** | **0.21** | **2** | **1** |
| Full | `raise`, z >= 10 | 0.833 | 6.0 h | 0.29 | 2 | 2 |
| First half | `block` | 0.750 | 18.0 h | 0.14 | 1 | 0 |
| Second half | `block` | 1.000 | 3.0 h | 0.29 | 1 | 1 |

v5 keeps the v4 result (0.21 false alarms per day with `block`) with 15% fewer input tokens and fixes the
single-creator case. **Chosen:** `topic-analysis-v5` and `general_scope = block` (decided 2026-11-23; `raise` waits for
the T4/T5 work), now the default of `DetectionParameters`, `PROCESSING_DETECTION_GENERAL_SCOPE` and `deploy/compose.yaml`.

Human review (2026-11-23): Kiệt reviewed the v5 audit
([`../detect-series-v4-scope-prompt-v5/full/scope-audit.csv`](../detect-series-v4-scope-prompt-v5/full/scope-audit.csv),
the 16 topics the production setting opens under `allow`: 9 `EVENT`, 7 `GENERAL`) and accepted every LLM label, so
the scope agreement on opened topics is 16/16 and the `review_scope` column was left empty. This is one reviewer on
the calibration series; agreement on live data is measured in round 5.

Known limit: the line between `EVENT` and `GENERAL` is blurry for clusters that mix a few concrete stories into a
beat (the Ukraine cluster holds the Patriot deal and the Abu Dhabi talks inside a week of world and military news);
the label follows the majority of posts. To be revisited with human labels and live data.
