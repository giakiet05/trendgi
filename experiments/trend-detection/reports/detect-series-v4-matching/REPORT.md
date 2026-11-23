# Topic Matching Backtest Report (v0.4 round 0b: matching by shared content items)

- **Date:** 2026-11-23
- **Code revision:** `feat/topic-match-shared-items` (`topic_match_mode` = `centroid` / `shared_items`, `topic_match_min_overlap`, `topic_namespace`, candidate leak guard, `lab rematch`)
- **Dataset:** the 66k crawl replayed as 57 runs every 6h from `2026-10-21 00:00` to `2026-11-04 00:00` UTC+7 (the series of the v0.3 and round 0 reports), re-run twice with the pipeline up to `MATCH_TOPICS`, each in its own topic namespace:
  - `detect-series-v4-centroid`: cosine of centroids, threshold 0.75 (the v0.3 matcher)
  - `detect-series-v4-shared-o20`: shared content items, minimum overlap 0.2
- **Topic analysis:** `topic-analysis-v5` on both series (centroid: 31 topics, 153k input / 16k output tokens; shared items: 74 topics, 353k / 36k)
- **Benchmark:** [`events.json`](../../events.json) (6 events + 4 ongoing controls)
- **Raw outputs:** [`centroid/`](centroid/), [`shared-o20/`](shared-o20/) (`full/`, `first-half/`, `second-half/` with `summary.csv`, `detections.csv`, `scope-audit.csv`, `continuity.csv`, `matching.csv`); the matcher sweep in [`../rematch-v3-clusters`](../rematch-v3-clusters)

## 1. Lab series leaked topics from the future

Every lab experiment shares one `topics` collection, and `MATCH_TOPICS` took as candidates all topics seen within
the item-age limit with no upper bound in time. All 50 topics the `detect-series-v3` series used had been created by
earlier lab experiments evaluated at `2026-11-05` (`t7-mcs100`, `baseline-v2`, `parity`, ...); the series never
created a topic of its own. Topic IDs, and the continuity numbers of the round 0 report, are therefore not those a
live run would produce.

Fixed in this round: candidates must be created no later than T, and a `lab run --from/--to` series matches only
topics of its own `topic_namespace` (the series name). The clean centroid series below gives **exactly the same
detection numbers** as the leaked series (recall 0.833, 0.86 false alarms per day with `allow`, 0.21 with `block`), so
the detection results of v0.3 and round 0 stand; only the topic IDs and continuity figures changed.

## 2. Results

### Detection (production setting, `general_scope = block`)

| Split | Matching | Recall | Median Delay | False Alarms / Day | Unmatched Onsets | Control Onsets |
| --- | --- | ---: | ---: | ---: | ---: | ---: |
| Full | centroid | 0.833 | 6.0 h | 0.21 | 1 | 2 |
| Full | shared items | 0.833 | 6.0 h | 0.21 | 1 | 2 |
| First half | both | 0.750 | 18.0 h | 0.00 | 0 | 0 |
| Second half | both | 1.000 | 3.0 h | 0.43 | 1 | 2 |

Detection does not depend on the matcher on this series. `allow` is also identical for both (0.86 per day).

### Matching quality (full series)

| Matching | Topics Created | Suspect Links | Median Overlap | Main Topic Changes | Changes After Own Topic | Events Broken |
| --- | ---: | ---: | ---: | ---: | ---: | ---: |
| centroid, 0.75 | 26 | **57** | 0.897 | 26 | 4 | 1 |
| shared items, 0.2 | 69 | **0** | 0.899 | 18 | 3 | 1 |

- *Suspect link:* a topic continued by a cluster sharing less than 10% of the items the topic held at its previous
  appearance, i.e. an ID passed to different content.
- *Changes after own topic:* changes of an event's main topic after the first run in which that topic is mostly
  the event (at least half of its members match the event); earlier changes are the event's first posts moving out of
  a general topic and do not break a trend.

| Event | Main Topic Changes (centroid / shared) | After Own Topic (centroid / shared) |
| --- | ---: | ---: |
| organ_donation | 1 / 1 | 0 / 0 |
| iphone_duo | 3 / 3 | 0 / 0 |
| bigbang | 4 / 3 | 4 / 3 |
| california_fitness | 3 / 1 | 0 / 0 |
| halloween | 7 / 4 | 0 / 0 |
| olympia | 8 / 6 | 0 / 0 |

Reading:

- The centroid matcher hands an ID to unrelated content 57 times. For example, in the replay one ID first holds
  the early iPhone posts and later becomes the California Fitness topic, and the organ donation topic also held the
  first California Fitness and Olympia posts. Shared items never do this (0 suspect links).
- Events keep their topic about equally well with both matchers once they have their own topic. The one break left
  is BIGBANG. With shared items its main topic runs `ticket resale (4 runs) -> concert (3) -> ticket resale, new ID (1)
  -> concert (49)`: in the first days the ticket-resale and concert stories are separate clusters that trade the
  larger share of BIGBANG posts, then the concert topic holds the event for the rest of the series. The event spans
  two topics, which topic merging (Q15, v0.5) or the lifecycle has to handle.
- Shared items creates more topics (69 against 26), because content that is new is no longer forced into an old ID.
  ANALYZE_TOPICS then analyzes more topics (74 against 31 on this series, about 2.3 times the tokens).

## 3. Matcher sweep (`lab rematch`)

`lab rematch` replays only `MATCH_TOPICS` in memory over a finished series' stored clusters (clustering does not
depend on topics). Over the 57 runs of `detect-series-v3` it scores five settings in 69 seconds
([`../rematch-v3-clusters/summary.csv`](../rematch-v3-clusters/summary.csv)):

| Setting | Topics | Topics Created | Suspect Links | Changes After Own Topic | Events Broken |
| --- | ---: | ---: | ---: | ---: | ---: |
| centroid, 0.75 | 31 | 26 | 57 | 4 | 1 |
| shared items, 0.1 | 62 | 57 | 0 | 4 | 1 |
| shared items, 0.2 | 65 | 60 | 0 | 4 | 1 |
| shared items, 0.3 | 82 | 77 | 0 | 5 | 1 |
| shared items, 0.5 | 168 | 163 | 0 | 25 | 2 |

- The replay agrees with the full centroid series (57 suspect links, 26 topics created) and is close for shared
  items (60 against 69 topics created): the two series re-cluster with small differences.
- 0.1 and 0.2 behave the same; 0.3 adds a BIGBANG break (the concert moves to a new ID for the last 35 runs); 0.5
  splits topics far too often. 0.2 keeps a margin against weak links.

## 4. Decision

`shared_items` with `topic_match_min_overlap = 0.2`, set in `deploy/compose.yaml` and `apps/server/.env.example`
(`PROCESSING_TOPIC_MATCH_MODE`, `PROCESSING_TOPIC_MATCH_MIN_OVERLAP`). Run snapshots without the fields still match by
centroid, so retries of older runs repeat their decisions. See ADR-0018.

## 5. Limitations

- One crawl, one reviewer-free metric set: matching quality is measured with item overlap and event rules, not
  with human topic labels.
- A topic absent for longer than the 7-day clustering window keeps no items in the window and cannot be continued by
  shared items; it returns as a new topic. This matches the 7-day wave rule planned for the lifecycle (Q4).
- More topics mean more LLM analysis per run; to be watched on live data.
