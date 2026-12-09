# Topics, trend detection and lifecycle

Reviewed against the v0.9.13 implementation on 2026-12-08. This document consolidates the former trend summary and detector explanation. Thresholds are configurable experimental choices; the run snapshot is authoritative.

## 1. Meaning of a trend

A topic groups related content. A trend is an episode of unusual or sustained attention to a story, supported by temporal evidence and spread. Topic size, a keyword hit count, one viral item or a generated title does not establish a trend by itself.

The system distinguishes publication activity from engagement. A post's views or reactions are observed metrics; they do not change its publication time. Missing metrics are unknown, not zero. Several accounts or platforms can carry the same publisher's reposts, so platform count is not a proof of independent spread.

## 2. Objects and identity

| Object | Meaning |
| --- | --- |
| Run cluster | A partition produced for one selected document population |
| Topic | Stable identity continued by matching run clusters across evaluations |
| Topic observation | Counts, conditions, detection and reasons for a topic at T |
| Trend | An event episode with its own identity, story, evidence and lifecycle |
| Trend observation | Run-specific episode state and temporal evidence |
| Analysis | Provider/user classification or narrative, with its history and provenance |

A topic can be a broad container while its trend concerns a narrower event. Topic names may evolve; trend naming and on-story analysis preserve the episode's narrative boundary. An unrelated new event in the same broad topic must not inherit the old episode solely because the topic ID stayed the same.

## 3. Matching across runs

[Matching](../apps/processor/src/trend_processor/processing/matching.py) supports centroid and shared-item modes. The checked-in Compose uses shared-item matching with continuation, split/join and ownership guards. [ADR-0044](adr/0044-split-anchors-absorbed-topics-and-same-run-drift-end.md) describes split anchors, absorbed topics and drift.

Topic display lifecycle is `ACTIVE`, `DORMANT` or `ARCHIVED`, based on when it was last continued. This is separate from its analytical potential and from a trend episode's state. Topics are retained for history instead of being deleted whenever a window misses them.

## 4. Detection

[The detector](../apps/processor/src/trend_processor/processing/detection.py) counts posts in the current window and compares them with the same daily slots in previous days. This avoids interpreting an ordinary morning/night rhythm as growth.

- `count` baseline uses the median historical count.
- `share` baseline uses the median historical topic share and scales it by current collection volume.
- The implemented surprise statistic is `z = (n - E) / sqrt(E + 1)`, where `n` is the current count and `E` the expected count.
- Configured gates inspect baseline observability, post count, independent known channels, coherence and scope. `GENERAL` subjects can be allowed, blocked or held to a higher threshold.
- Configured multiple detection windows can detect at different scales. A sustained-event gate also supports an LLM-confirmed EVENT with sufficient 24-hour volume and channel spread when a sustained rise has elevated its seasonal baseline.

The result contains `TRUE`, `FALSE` or `UNKNOWN`, the counts, expected activity, z, gates and reason codes. Missing coverage remains unknown evidence. A definitive failed gate can still reject a candidate even if another gate is unknown; inspect the full result instead of treating all missing data as a false trend.

Historical TrendScore components and BERTrend-style baseline labels can remain diagnostic outputs. They are not a replacement for the current detector or a calibrated probability that an event is real. Do not reuse an old weighted-score proposal as the current opening rule.

## 5. Topic evaluation versus episode state

Older topic-potential results (`INSUFFICIENT_DATA`, `LOW_POTENTIAL`, `STABLE_TOPIC`, `POTENTIAL_TOPIC`) remain analytical observations. They are distinct from the topic's display lifecycle and from trend detection.

Trend states are:

| State | Meaning |
| --- | --- |
| CANDIDATE | Episode opened; confirmation/rise is still being evaluated |
| RISING | Attention is increasing or a new wave is rising |
| STABLE | Episode remains elevated without a new peak |
| FALLING | Attention has fallen below the wave's dip condition |
| ENDED | The episode has ended under lifecycle or story rules |
| DISMISSED | A candidate was not confirmed, or an explicit decision dismissed it |
| ARCHIVED | A closed episode moved out of the active horizon |

Legacy `PEAKED` values normalize to `STABLE`. A display label must not invent a new lifecycle enum.

## 6. Lifecycle v2

The current Compose default is v2; v1 remains for configured/history compatibility. [The implementation](../apps/processor/src/trend_processor/processing/lifecycle.py) follows 24-hour topic share against the share frozen before the trend opened.

- An increasing candidate becomes `RISING`. A candidate that holds sufficient attention can become `STABLE`; one that fails confirmation is dismissed after its configured waiting period.
- A new peak updates the wave's peak; a sufficient drop makes the episode `FALLING`.
- Ending uses an effective threshold derived from pre-trend attention and a fraction of the wave peak, with consecutive-run confirmation. A transient zero does not automatically reset wave history into a false revival.
- A qualifying renewed rise advances the same episode to a new wave. Recently ended episodes can revive within the configured horizon.
- Missing lifecycle evidence holds the current state rather than manufacturing a fall.

Scope changes, on-story drift, archived topics and explicit human decisions are applied around this temporal lifecycle in [EVALUATE_TRENDS](../apps/processor/src/trend_processor/steps/evaluate_trends.py). Those reasons are not equivalent to attention falling to zero.

## 7. Story analysis and human decisions

Topic analysis judges the current grouping and describes what it discusses. Trend analysis describes the episode with representative evidence, checks whether the current content is still on its story, and maintains the title/story boundary. Provider output is validated; unavailable/disabled analysis must not be presented as a successful judgment.

Explicit user decisions, locked names and scope/coherence overrides remain distinct from model suggestions. The persisted provenance and reason codes explain why the effective decision differs from a raw model judgment. See [ADR-0043](adr/0043-tiered-topic-trend-naming-and-on-story-lifecycle.md).

## 8. Evidence and evaluation limits

A topic/trend page should expose its timeline, source mix and supporting items. Independent channels, coverage and multiple observations matter more than a standalone score. Quality claims need a named corpus, label set, code revision, parameter snapshot and evaluation method.

The ground-truth and backtest tools are in [experiments/ground-truth](../experiments/ground-truth/README.md), [trend-detection](../experiments/trend-detection/README.md) and [analysis-judge](../experiments/analysis-judge/README.md). Earlier v0.3 result tables describe those experiments, not the latest production quality. No fresh benchmark is claimed by this consolidation.

Retrospective backtests can use posts collected after evaluation time T when their `published_at` falls before T. That is a dataset evaluation, not proof of real-time discovery latency. See [data rules](trend-processing.md) and [the pipeline guide](pipeline-walkthrough.md).
