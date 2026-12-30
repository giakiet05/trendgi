# ADR-0061: Parts of a Large Topic Are Facets, Not Topics

- **Status:** Accepted
- **Date:** 2026-12-28
- **Related:** [ADR-0060](0060-one-event-one-topic.md), [ADR-0056](0056-topic-centred-pipeline.md), [v0.9.29-plan.md](../v0.9.29-plan.md)

## Context

ADR-0060 puts a whole season or holiday into one topic. Its name no longer tells what people talk about, for example that most posts of a league are about one team. Readers need the parts, but parts as topics would bring back the duplicates ADR-0060 removes.

## Decision

A large topic has **facets**, stored in `topics.facets`. A facet belongs to one topic. It has no trend, no rank and no page, and takes no part in matching, reviewing or merging.

- **Which topics.** At least 200 posts, and more than half of three independent proposals must call the topic a named event. An incident is not divided. A topic without facets is asked about again when its posts have doubled.
- **Names.** 2 to 8 facets along one line of division, such as teams or sports. Name and description are locked, and may not tell a stage, a result or a judgement. Facets are only added, when more than 20% of the posts about the topic fit none.
- **Posts.** The Decisions API puts every post into one facet once, 20 posts per call. A post about the topic but in no facet is "other"; a post that is not about it is off topic. `topic_assignments.facet_id` keeps the answer.
- **Numbers.** Sizes, shares and 24-hour counts come from code, never from the model.
- **Summaries.** A facet gets one from 10 posts on, and a new one after 10 more. It is shown from then.
- **Failures.** A failed call is logged and tried again in the next run. It does not fail the run.

All thresholds are in the pipeline configuration.

## Alternatives

- **Topics with a parent.** Every step that reads topics would need to know the level, and a part could open its own trend beside the whole.
- **Clusters as parts.** Clusters change in every run and mix parts, so names would not last.
- **Divide every large topic.** Cause, investigation and reaction are sides of one incident, not parts of it.

## Consequences

- Sorting agreed with the main label for 83 and 79 of 100 posts in two rounds, under the target of 85; counting acceptable second labels, 92 and 97. The product owner accepted this ([report](../../experiments/topic-facets/REPORT.md)).
- A wrong facet name stays, like a wrong topic name.
- After a merge or its undo, posts carry facet IDs of another topic. Those count as not sorted, and the next run sorts them.
