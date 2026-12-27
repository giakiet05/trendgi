# ADR-0058: Rank Trends by Recent Posts, Interactions and Size

- **Status:** Accepted
- **Date:** 2026-12-27
- **Supersedes:** the ranking part of [ADR-0053](0053-remove-trendscore-and-tiered-ranking.md)
- **Related:** [ADR-0056](0056-topic-centred-pipeline.md), [v0.9.25-plan.md](../v0.9.25-plan.md), [measurements](../../experiments/trend-ranking/REPORT.md)

## Context

After ADR-0056 the public site ordered trends by posts of the last 24 hours. Interactions only broke ties, so they had almost no effect, and a large story lost its place to a smaller one as soon as it had a quieter day. Readers could not see why a trend held its position.

A first attempt used recency, the average engagement percentile of the posts, and coverage. It failed its own criterion: removing one post moved a topic by more than two places in 46 of 700 cases.

## Decision

Every open trend gets one score:

```
score = 100 x (0.50 x P(posts in 24 hours) + 0.25 x P(interactions) + 0.25 x P(posts in 7 days))
P(x)  = ln(1 + x) / ln(1 + largest x among the open trends)
```

- **Missing is not zero.** A topic whose sources report no interactions is scored on the other two parts, divided by 0.75.
- **No age penalty.** An old trend that people still discuss belongs at the top.
- **Same scale everywhere.** The largest values come from all open trends, also those waiting for review or hidden, so the public site and the admin console show the same score.
- **Ties:** posts in 24 hours, then topic ID. Pinned topics lead the list but keep their rank number.
- **One owner:** `apps/server/internal/ranking`. The admin list repeats the formula as a database expression to sort pages; a test keeps both equal.
- **Movement:** `DETECT_TRENDS` stores the interactions of each run in `topic_observations`, so the previous rank uses the same formula. Without them for the previous run, no movement is shown.

Interactions only order trends. They do not open, close or change one, and no LLM is involved.

## Alternatives

- **Posts in 24 hours only:** slightly better at predicting the next day's busiest topics (7.2 against 6.8 of 10), but it ignores size and interactions.
- **An extra growth part:** no clear gain, and the status already shows growth.
- **Average engagement percentile:** too sensitive to one post, see above.

## Consequences

- The score is relative to the open trends of that moment. It cannot be compared between days.
- The weights are a product choice, not learned. Moving to 40/30/30 or 60/20/20 keeps 9.2 of the top 10.
- Interactions depend on what the scrapers could read, and one viral post still counts. The logarithm limits this: 3 of 700 cases moved by more than two places.
- No reader has judged the order yet.
