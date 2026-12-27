# ADR-0059: Keep a User's Timeline Edits Apart from the Data Runs Write

- **Status:** Accepted
- **Date:** 2026-12-27
- **Related:** [ADR-0056](0056-topic-centred-pipeline.md), [v0.9.26-plan.md](../v0.9.26-plan.md)

## Context

The language model records the developments of a topic in `topics.events`. A wrong one could not be corrected: "Reanalyze" only adds new developments, and the writer reads the recorded ones, so an error also reached later summaries.

`ANALYZE_TOPICS` reads the whole array at the start of the step and writes it back after the model answered. A change made in between would be lost. Events have no ID.

## Decision

A user's edits live in `topics.event_edits`. Only the server writes it, as with `name_override`; runs only read it. `events` stays exactly as recorded.

- **Identity.** An edit names its event by the run that recorded it and the recorded text. The admin API derives a short ID from the two. Nothing stored had to change.
- **Reading.** Every reader applies the edits on top of the events: the admin API, the public site, and the writer. The sentence on the latest development is taken from the edited timeline.
- **Writing.** The writer sees corrected developments and never sees deleted ones. The event check gets the recorded version of both, so a new event that repeats the old claim is dropped. This depends on the model and can miss.
- **Limits.** A deleted event no longer takes one of the five places of its day. A corrected event is never pushed out by a new one.
- **Undo.** Taking back works one step at a time: a deleted event returns as it was, then an edited one gets its recorded values again. Every step is in `manual_actions`.
- **Other rules.** A topic with an edit counts as decided on by a user: runs no longer take it down, merge it, or ask the matter check before its trend opens.

## Alternatives

- **Change `events` in place.** Simplest to read, but a run in progress would overwrite the change, and the recorded version would be lost.
- **Give every event an ID and lock edited ones.** Needs a migration and a rule in every step that writes the array.

## Consequences

- The rule exists twice: `apps/server/internal/storyevents` and `apps/processor/src/trend_processor/processing/event_edits.py`. Both have tests; a change must go into both.
- A summary written before an edit may still tell the old version until the topic is written again. The admin page says so and offers the button.
- `topic_analyses` keeps what the model wrote. The public page applies the edits to the developments it takes from there.
- An edit whose event has been dropped, because a timeline holds 60, stays stored and changes nothing.
