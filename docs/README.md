# Documentation

Implementation guides below were reconciled against release v0.9.13 on 2026-12-08. This is source review, not a fresh production/benchmark verification. Requirements distinguish targets from measured results; dated research and ADRs retain their historical scope.

## Start here

| Read | Purpose |
| --- | --- |
| [Architecture](03-architecture.md) | Current components, ownership, auth, SSE, storage and code map |
| [Sources](sources.md) | RSS/record semantics and source-specific collection behavior |
| [Scraping](scraping.md) | Dispatch, publication, schedules, progress and run control |
| [Pipeline walkthrough](pipeline-walkthrough.md) | Current steps from Kafka to topic/trend output |
| [Data processing rules](trend-processing.md) | Identity, observations, timestamps, retention, selection and replay |
| [Trend model](trend.md) | Detection, topic/episode identity, lifecycle and evidence limits |
| [Backup and restore](backup-runbook.md) | Operational setup, restoration semantics and isolated drill |
| [Deployment](../deploy/README.md) | Compose configuration, infrastructure and startup |

## Contracts and requirements

[Business requirements](01-brd.md), [software requirements](02-srs.md), [API reference](04-api.md) and [persistence model](05-database.md) keep one numbered reference per topic. The unnumbered duplicate BRD/SRS and obsolete structure/handoff documents have been consolidated. [The raw-event guide](trend-data.md) is explanatory; executable validation is in `packages/contracts`.

[Cluster map behavior](run-cluster-map-validation.md) records visualization behavior and dated verification. [ADRs](adr/README.md) preserve decisions without renumbering; [research](research/README.md) preserves dated surveys and evaluation references. [The constitution](constitution.md) remains the project governance reference.

## Local material

`docs/report/` retains academic reports, paper files, templates, old diagrams and originals of merged notes. `docs/plans/` retains release plans, backlogs and working notes. Both directories are gitignored and are not part of a fresh public clone. Tracked documentation must not depend on those local files to explain the current system.

Previously committed material remains in Git history. Ignore rules and this tree cleanup do not rewrite history. The original active checkout is preserved; local-only files copied into this documentation worktree are not deleted from that checkout.
