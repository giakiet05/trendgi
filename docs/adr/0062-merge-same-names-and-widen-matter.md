# ADR-0062: Merge Topics with One Name in the Same Run and Keep the Matter as Wide as the Name

- **Status:** Accepted
- **Date:** 2026-12-28
- **Related:** [ADR-0060](0060-one-event-one-topic.md), [ADR-0056](0056-topic-centred-pipeline.md) (amends its points 1 and 11), [topic-rules.md](../pipeline-overhaul-1/topic-rules.md)

## Context

After ADR-0060, the v0.9.29 backtest still showed topics with one name side by side. There were two causes:

- **Late comparison.** REVIEW_TOPICS runs before new topics have a name, so a duplicate was only compared one run later, after it could be shown.
- **A matter narrower than its name.** Matching and reviewing compare posts with `matter`, not with the name. "Ngoại hạng Anh 2026/27" had a matter about a single match, so posts about another team counted as a different story and made a second topic with the same name. Three of 78 topics were like this.

## Decision

Both checks run in ANALYZE_TOPICS, where names are written.

**The matter covers the name.** A Decisions call asks whether it does; 0.50 is enough. If not, one Responses call rewrites `matter` alone and it is judged once more. Name and subject never change. A rewrite with a year that neither the name nor the old identity has is thrown away. This happens before a new identity is stored, and after a topic took in others because of their names.

**Names are compared once new topics have them.**

- New names are compared with all topics that had a cluster in the last 7 days and were not taken down.
- Identical names merge without a question. One Responses call finds names that may tell of one story, and the four-answer question of ADR-0060 confirms each pair at 0.70.
- All topics of one group merge straight into one of them.
- When an operator has edited one of the topics, nothing is merged and the check says `HELD`.
- Every pair is stored in `topic_checks` with the kind `NAME`. Undoing a merge also gives the old matter back.

A failed call keeps the old matter or leaves the topics apart; the run goes on.

## Alternatives

- **Let the matter follow the current posts.** This is how a topic used to move from one story to another before ADR-0056. Widening is bounded by the locked name.
- **Compare posts with the name instead.** A name is too short to tell what belongs to a story.
- **Merge similar names by text distance.** "Euro 2024" and "Copa America 2024" are close, "SEA Games 33" and its Vietnamese long form are not.
- **Review all pairs again after ANALYZE_TOPICS.** Costs more calls, and still judges by a matter that is too narrow.

## Consequences

- In the v0.9.30 backtest no two topics shared a name, no topic was merged late (11 before) and no matter was narrower than its name. Ten topics were merged by name, none wrongly, and two matters were widened ([report](../../experiments/v0930-backtest/REPORT.md)).
- The same backtest missed one of its seven criteria: 11 pairs of different stories had been in one topic at some time, with 10 allowed. None came directly from a merge by name. The product owner accepted this.
- Names that do not suggest each other are still found one run later, by REVIEW_TOPICS.
