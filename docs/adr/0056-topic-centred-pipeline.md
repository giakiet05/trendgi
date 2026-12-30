# ADR-0056: Topic-centred pipeline: fixed topic identity, count-based trends, HDBSCAN

- Status: Accepted
- Date: 2026-12-24
- Amended by: [ADR-0060](0060-one-event-one-topic.md) (points 1, 2, 11, 16), [ADR-0062](0062-merge-same-names-and-widen-matter.md) (points 1, 11)
- Supersedes: ADR-0016, ADR-0018, ADR-0019, ADR-0024, ADR-0026, ADR-0027, ADR-0042, ADR-0043, ADR-0044, ADR-0045, ADR-0048, ADR-0050, ADR-0052
- Amends: ADR-0012 (no BERTopic), ADR-0013 (step list), ADR-0034 and ADR-0039 (keyword review is part of the topic review call), ADR-0036 (burst pass stays, off), ADR-0037 (topic is still the central object), ADR-0047 (domain is written once), ADR-0053 (no score at all), ADR-0055 (source cap and news gate removed)
- Design: [`docs/pipeline-overhaul-1/`](../pipeline-overhaul-1/README.md). Results: [`goal-report.md`](../pipeline-overhaul-1/goal-report.md), [`goal-2-report.md`](../pipeline-overhaul-1/goal-2-report.md)

## Context

A topic kept its ID by shared posts only. Its name, summary and centroid were replaced in every run, so one ID could move from one story to another: on production, topic `ecb08eff` went from the death of Hậu Hoàng to a chef in New York within one run. Every cluster became a topic, also broad themes, mixed clusters and sales campaigns. Layers of guards had been added to repair the consequences, each with its own parameters.

Trends had their own identity, name, summary, waves and score next to those of the topic. Opening needed a surge against the same 6-hour slot of earlier days, which missed stories that were already large.

## Decision

1. **A topic is one story for life.** `subject`, `matter`, anchor posts, `name` and `domain` are written once. A different story makes a new topic.
2. **MATCH_TOPICS reads the cluster.** One Decisions call per cluster asks whether it is one story, whether it is advertising, and whether it is one of 3 candidate topics. Each answer needs a probability of 0.70. Clusters that are not one story, or are advertising, are dropped.
3. **The pipeline completes without a language model.** Then a cluster continues a topic only when they share at least 70% of the cluster and 25% of the topic. When a call fails, the cluster is joined under the same two rules or skipped, never made into a new topic.
4. **Loose posts are counted, not used as identity.** A post outside every kept cluster is attached to a topic at a cosine of 0.70 with a margin of 0.05 over the next topic. **Withdrawn in v0.9.24, see 14.**
5. **All text belongs to the topic.** ANALYZE_TOPICS makes one writing call (a 3-sentence summary and dated developments, no key points) and one review call (sentiment, risk, keywords). ANALYZE_TRENDS is removed.
6. **A trend is numbers.** DETECT_TRENDS opens on 40 posts, 10 channels and 3 platforms in 24 hours; a topic the model has not confirmed as one story must also grow 1.5 times. UPDATE_TRENDS moves it by 10% and ends it after 8 runs under 20 posts. A later hot period is a new trend. There are no waves and no score.
7. **HDBSCAN on centred vectors** (minimum cluster size 100, UMAP 10/5) is the only clustering method. Valley Carve and its Spark path are removed; only the Spark helpers for mean-centering and neighbour search stay, for a later multi-machine version.
8. **No per-source cap.** Three platforms are required instead.
9. **MongoDB stays.** `trend_observations`, `trend_analyses` and `content_items.topic_membership` are gone. `topic_assignments` holds one row per post. Documents, clusters and map of a live run are deleted after 7 days unless the run is pinned.
10. **Old topics and trends are archived.** `MIGRATE_TOPIC_MODEL=apply` marks them read-only; they are never matched again.

11. **Topics are reviewed after matching** (added 2026-12-24). REVIEW_TOPICS asks the model whether a topic still holds its own story and whether two topics are one. Under a third of sample posts on the matter takes the topic down; a sure "same story" merges the younger into the older. Nothing is deleted, every check is stored in `topic_checks`, and an admin can bring a topic back.
12. **A known story is matched before a cluster is judged** (added 2026-12-24). A cluster that surely tells the story of a known topic joins it even when the one-story answer is low, because that answer moves between runs. A broad event with a proper name and a time, such as Halloween 2026, may be a topic.
13. **A trend is EMERGING for its first 4 runs** (added 2026-12-24). It passed the same opening rule; the label only says that a direction cannot be told yet. Changed 2026-12-27: it is FALLING at once when it already loses posts, and no trend under the closing threshold (20 posts) is RISING. Both reuse existing thresholds; opening and closing did not change.
14. **Posts outside every cluster are not counted** (added 2026-12-27, replaces 4). They made the 24-hour counts jump and let mixed topics look larger than they are. Replaying stored runs without them lost no trend ([report](../../experiments/loose-posts/REPORT.md)).
15. **The model judges posts, the code counts** (added 2026-12-27). The review question of 11 asked one model answer about 30 posts at once; it now asks about each post. More than half on the matter passes, under a third counts against the topic ([report](../../experiments/topic-questions/REPORT.md)).
16. **A part is merged when the posts are mostly the same** (added 2026-12-27). Two topics of which one is only a part of the other are merged when they share at least half of the smaller one's posts, otherwise they stay apart and are compared again in the next run. Watched topics are compared too.
17. **A new topic that looks like an older one waits one run before it may open a trend** (added 2026-12-27). Topics are compared one run after they appear, so a duplicate used to open a trend that was merged away 6 hours later. The two signals that pick pairs for the comparison decide who waits; other new topics open at once ([report](../../experiments/v0924-backtest/REPORT.md)).

## Alternatives

| Alternative | Why not |
| --- | --- |
| Shared posts only, with more guards | Cannot tell a mixed cluster from a story |
| Similarity decides | Two football stories are closer than two halves of one story |
| Keep Valley Carve | More parameters and code; the aim is large trends, which HDBSCAN finds |
| PostgreSQL | About 450 queries in 73 files to rewrite, for no current problem |

## Consequences

- Broad themes and mixed clusters no longer appear, and a small story inside a mixed cluster is lost with it.
- A topic made wrongly is visible for one run, about 6 hours, before the review step can take it down.
- Without a language model there are more topics, more duplicates and no text.
- The posts and clusters of a live run cannot be opened after 7 days.
- Historical series are not reproducible with this code: their parameters and steps no longer exist.
