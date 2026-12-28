# ADR-0060: One Large Event Is One Topic

- **Status:** Accepted
- **Date:** 2026-12-28
- **Related:** [ADR-0056](0056-topic-centred-pipeline.md) (amends its points 1, 2, 11 and 16), [ADR-0061](0061-facets-inside-topics.md), [ADR-0062](0062-merge-same-names-and-widen-matter.md), [topic-rules.md](../pipeline-overhaul-1/topic-rules.md), [v0.9.29-plan.md](../v0.9.29-plan.md)

## Context

Clustering gives a large event several clusters, and each could become a topic: a match, a team and the season were three pages about one league. ADR-0056 merged a part into the whole only when the two shared half of the smaller one's posts, which a sport and its Games rarely do. In the v0.9.24 backtest, 81 of 179 topics were merged away after they had been created.

Three causes were found:

- The writing prompt named a topic after the part its first posts told of.
- A cluster just under the 0.70 answer made a new topic, although most of its posts were already in an existing one.
- A merge always kept the older topic, also when the younger was the whole event.

## Decision

A named event with a limited time is one topic, with everything that takes place inside it: a holiday of one year, a tournament, one season of a league, a festival. What only follows from the event, such as ticket prices, stays apart. A person, a company, a conflict or a field never holds other stories.

- **Naming.** The prompt picks the whole event even when every post tells of one part, and keeps the year or season.
- **Matching.** The question "same story" counts what takes place inside a named event, and what an incident leads to.
- **Soft lock.** A cluster that is one story, is not advertising and would become a new topic joins an existing one when at least 50% of its posts are already there and the model gives "same story" at least 0.40. The decision is stored with the reason `STICKY`.
- **Memory of merges.** The matching question lists up to 5 names of topics merged into the candidate ("Also covers"). They are read from the merge marks, so undoing a merge removes them.
- **Merging.** The pair question has four answers: same, first inside second, second inside first, different. The first three together need 0.70; shared posts are no longer required. The wider topic stays, otherwise the older one. A topic can take in several others in one run, but one that did is not merged further in that run. Pairs are compared from a similarity of 0.70 instead of 0.85.

## Alternatives

- **Keep the parts as topics under a parent.** Needs a hierarchy in matching, trends and both sites; see ADR-0061.
- **Lower the 0.70 for "same story".** Joins clusters with nothing but the model's doubt behind them. The soft lock also asks for shared posts.
- **Raise the minimum cluster size.** Loses small stories and still splits large ones.

## Consequences

- Of 80 clusters that had made a duplicate topic, 64 now reach the right one; without the soft lock, 44. One of 70 new stories was joined wrongly, not through the soft lock ([report](../../experiments/one-event-matching/REPORT.md)).
- None of 117 pairs of different stories was merged, and all 61 pairs of one large occasion were ([report](../../experiments/one-event-one-topic/REPORT.md)).
- In the v0.9.29 backtest, 11 of 89 topics were merged after they had been created ([report](../../experiments/v0929-backtest/REPORT.md)).
- "Also covers" showed no clear effect in the measurement. It stays because it costs almost nothing.
- One topic now holds many posts about different parts. ADR-0061 shows them.
- Names written before v0.9.29 are locked and are not corrected.
