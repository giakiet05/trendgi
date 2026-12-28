# Documentation and engineering status

Updated 2026-12-28 against v0.9.30 (ADR-0056, ADR-0060 to ADR-0062). This page replaces the stale pre-Processor governance dashboard; it does not grant new architecture approvals or certify runtime behavior.

## Current references

| Area | Reference | Status |
| --- | --- | --- |
| Business scope | [BRD](01-brd.md) | Consolidated requirements; targets require evidence |
| Functional/quality requirements | [SRS](02-srs.md) | Implementation-aligned draft; quality targets are not declared passed |
| Architecture | [SAD](03-architecture.md), [ADRs](adr/README.md) | Source-reconciled overview; original decisions retained |
| API and persistence | [API](04-api.md), [database](05-database.md) | Current boundaries and source-owned definitions |
| Database field reference | [Database schema](05-database.md) | IN_REVIEW — Complete — awaiting sign-off; source-reconciled on 2026-12-24, topic fields and pipeline parameters on 2026-12-28 (v0.9.30) |
| Pipeline steps and rules | [How it works](how-it-works/README.md), [topic rules](pipeline-overhaul-1/topic-rules.md), [pipeline guide](pipeline-walkthrough.md), [topics and trends](trend.md), [overhaul design](pipeline-overhaul-1/README.md) | Released; the first four describe v0.9.30. For the overhaul itself see the reports of [round 1](pipeline-overhaul-1/goal-report.md) and [round 2](pipeline-overhaul-1/goal-2-report.md) |
| Execution and operations | [Index](README.md) | Current guides with explicit verification limits |
| Planning | `docs/plans/` | Local-only release plans/backlogs; not a public feature checklist |

## Verification and approvals

The old numbered task checklist and approval/progress log are retained locally in `docs/plans/06-tasks.md` and `docs/plans/00-pipeline-history.md`, with their original Git history. Their old unchecked boxes are not evidence that implemented modules are absent. This consolidation does not retroactively mark those tasks tested or approved.

New behavior still needs its appropriate tests and explicit scope. Documentation checks verify links, file placement and consistency with source declarations; deployment health, migrations, end-to-end data flow, performance and model quality require their own evidence. See the [constitution](constitution.md).
