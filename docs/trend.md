# Topics and trends

Reviewed on 2026-12-29 against v0.9.30 ([ADR-0056](adr/0056-topic-centred-pipeline.md), [ADR-0060](adr/0060-one-event-one-topic.md) to [ADR-0062](adr/0062-merge-same-names-and-widen-matter.md)). Numbers are the defaults; the parameters stored on a run are what it used.

## 1. Meaning

| Object | Meaning |
| --- | --- |
| Cluster | A group of similar posts in one run. It has no identity across runs |
| Topic | One story; a large event such as one season of a league is one topic. Its subject, name and domain are written once. Its matter may only be widened to what the name covers |
| Facet | A part of a large topic, such as one team. It is not a topic and has no trend |
| Topic observation | The numbers of a topic in one run |
| Trend | One hot period of a topic: numbers and a status |

A topic is not a trend by being large, and one viral post is not a trend. Views and reactions are shown but do not open a trend. Several accounts can repost one publisher, so many platforms do not prove independent sources.

## 2. From cluster to topic

MATCH_TOPICS looks at every cluster:

1. Fewer than 30% Vietnamese posts: dropped.
2. The language model reads 30 posts and 3 candidate topics. At least 0.70 for "same story" with a candidate: joined to it.
3. Under 0.70 for "one story", or at least 0.70 for "advertising": dropped. A broad event with its own name and time, such as Halloween 2026, counts as one story.
4. At least half of its posts are already in one topic, and "same story" with it is at least 0.40: joined to it.
5. It shares at least 30% of its posts with a topic taken down in the last 7 days and surely tells the same story: that topic is reviewed again.
6. Otherwise it becomes a new topic.

Without the model, steps 2 to 6 become one rule: the cluster must share 70% of its own posts and 25% of the topic's posts.

The step then clusters the leftover posts once more, with at least 40 posts per cluster: posts outside every cluster and those of clusters that were not one story. A cluster that is hot enough, or holds at least 25% of an existing topic, goes through the same rules. Posts that are still outside every kept cluster are not counted.

A topic is shown as `ACTIVE`, `DORMANT` or `ARCHIVED` by when a cluster last joined it. An archived topic can still be continued. Only topics of the pipeline before ADR-0056 are closed for good.

REVIEW_TOPICS then asks the model two things in every run:

- **Does a topic still hold its story?** The model judges 30 posts one by one. More than half on the story passes. Under a third takes the topic down, but a topic that passed before gets one more run. Anything between is watched and opens no trend.
- **Are two topics one?** Pairs with a cosine of at least 0.70, or that shared 30% of their posts, are compared. At least 0.70 for "same story" or "one takes place inside the other" merges them. The wider topic stays, otherwise the older one.

ANALYZE_TOPICS checks new topics in the run that creates them: it reviews their posts, widens a matter that is narrower than the name, and merges topics whose names tell of one story. Checks are kept in `topic_checks`, and an operator can restore the topic.

## 3. Opening a trend

All counts cover the 24 hours of publish time before the run.

| Rule | Default |
| --- | ---: |
| Posts | 40 |
| Channels | 10 |
| Platforms | 3 |
| Growth, only for a topic the model has not confirmed as one story | 1.5 times the mean share of the 3 days before |

With the model on, the latest review of the topic must also have passed. A new topic that looks like an older one waits one run, until the two have been compared.

## 4. Following and ending it

| Status | Rule |
| --- | --- |
| EMERGING | The first 4 runs after opening, unless it is already falling |
| RISING | At least 10% more posts than in the 24 hours before, and not under 20 posts |
| FALLING | At least 10% fewer, or under 20 posts |
| ENDED | Under 20 posts in 8 consecutive runs (two days at one run every 6 hours), or the topic was hidden, taken down or merged |
| DISMISSED | An operator said it is not a real trend. It can be restored; no new trend opens on the topic for 7 days |

A change under 10% keeps the previous status. An ended trend never reopens. When the topic is hot again, it gets a new trend.

## 5. When a platform is not crawled

A platform counts as down after 12 hours without a successful crawl, or when its volume falls under 30% of its usual day. Each one lowers the opening threshold by 5 posts, never under 30, and until it is back no trend ends for lack of posts and the direction is read from the other platforms. After 7 days the platform counts as retired. Past evaluations have no crawl times, so backtests treat every platform as up.

## 6. Limits

- The answer "one story" can change between runs for loosely defined events. A known topic is matched first, so this mostly affects new stories.
- A name written wrongly stays until an operator changes it.
- Duplicates whose names do not suggest each other are found one run later.
- A small story inside a mixed cluster is found only when the second clustering groups at least 40 of its posts.
- Backtests use publish times, also of posts collected later. They are not a replay of what was known at the time.

## Implementation

- [Matching rules](../apps/processor/src/trend_processor/processing/matching.py), [cluster questions](../apps/processor/src/trend_processor/processing/cluster_judge.py)
- [Review rules](../apps/processor/src/trend_processor/processing/review_rules.py), [name comparison](../apps/processor/src/trend_processor/steps/name_check.py), [facets](../apps/processor/src/trend_processor/steps/facets.py)
- [Trend rules](../apps/processor/src/trend_processor/processing/trend_rules.py), [DETECT_TRENDS](../apps/processor/src/trend_processor/steps/detect_trends.py), [UPDATE_TRENDS](../apps/processor/src/trend_processor/steps/update_trends.py)
- [Parameters](../apps/processor/src/trend_processor/worker/schemas.py)
