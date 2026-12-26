# Topics and trends

Reviewed against the overhaul of 2026-12-24 ([ADR-0056](adr/0056-topic-centred-pipeline.md)). Numbers are the defaults; the parameters stored on a run are what it used.

## 1. Meaning

| Object | Meaning |
| --- | --- |
| Cluster | A group of similar posts in one run. It has no identity across runs |
| Topic | One story. Its subject, matter, name and domain are written once |
| Topic observation | The numbers of a topic in one run |
| Trend | One hot period of a topic: numbers and a status |

A topic is not a trend by being large, and one viral post is not a trend. Views and reactions are shown but do not open a trend. Several accounts can repost one publisher, so many platforms do not prove independent sources.

## 2. From cluster to topic

MATCH_TOPICS looks at every cluster:

1. Fewer than 30% Vietnamese posts: dropped.
2. The language model reads 30 posts and 3 candidate topics. At least 0.70 for "same story" with a candidate: joined to it.
3. Under 0.70 for "one story", or at least 0.70 for "advertising": dropped. Otherwise it becomes a new topic. A broad event with its own name and time, such as Halloween 2026, counts as one story.

Without the model, steps 2 and 3 become one rule: the cluster must share 70% of its own posts and 25% of the topic's posts.

Posts outside every kept cluster are attached one by one when they are close to a topic (cosine 0.70, and 0.05 more than the next topic). They count, but never define the topic.

A topic is shown as `ACTIVE`, `DORMANT` or `ARCHIVED` by when a cluster last joined it. An archived topic can still be continued. Only topics of the pipeline before ADR-0056 are closed for good.

REVIEW_TOPICS then asks the model about topics that give a reason. It reviews a topic in its second run and every 8 runs, or when its main cluster was dropped: under a third of the posts on the founding story takes the topic down. It also compares topics that are very similar (cosine 0.85) or shared 30% of their posts, and merges the younger into the older when they are the same story. Checks are kept in `topic_checks`, and an operator can restore the topic.

## 3. Opening a trend

All counts cover the 24 hours of publish time before the run.

| Rule | Default |
| --- | ---: |
| Posts | 40 |
| Channels | 10 |
| Platforms | 3 |
| Growth, only for a topic the model has not confirmed as one story | 1.5 times the mean share of the 3 days before |

## 4. Following and ending it

| Status | Rule |
| --- | --- |
| EMERGING | The first 4 runs after opening |
| RISING | At least 10% more posts than in the 24 hours before |
| FALLING | At least 10% fewer |
| ENDED | Under 20 posts in 8 consecutive runs (two days at one run every 6 hours), or the topic was hidden, taken down or merged |
| DISMISSED | An operator said it is not a real trend. It can be restored; no new trend opens on the topic for 7 days |

A change under 10% keeps the previous status. An ended trend never reopens. When the topic is hot again, it gets a new trend.

## 5. When a platform is not crawled

A platform counts as down after 12 hours without a successful crawl, or when its volume falls under 30% of its usual day. Each one lowers the opening threshold by 5 posts, never under 30, and until it is back no trend ends for lack of posts and the direction is read from the other platforms. After 7 days the platform counts as retired. Past evaluations have no crawl times, so backtests treat every platform as up.

## 6. Limits

- The answer "one story" can change between runs for loosely defined events. A known topic is matched first, so this mostly affects new stories.
- A topic made wrongly is visible for one run before the review can take it down.
- A small story inside a mixed cluster is lost with the cluster.
- Backtests use publish times, also of posts collected later. They are not a replay of what was known at the time.

## Implementation

- [Matching rules](../apps/processor/src/trend_processor/processing/matching.py), [cluster questions](../apps/processor/src/trend_processor/processing/cluster_judge.py)
- [Trend rules](../apps/processor/src/trend_processor/processing/trend_rules.py), [DETECT_TRENDS](../apps/processor/src/trend_processor/steps/detect_trends.py), [UPDATE_TRENDS](../apps/processor/src/trend_processor/steps/update_trends.py)
- [Parameters](../apps/processor/src/trend_processor/worker/schemas.py)
