# Backup and restore runbook

Reviewed against the v0.9.13 implementation on 2026-12-08. The feature is implemented; this review does not run a backup, restore, retention change or cleanup. The earlier archive proposal is superseded by the current backup service described here.

## 1. Ownership and storage

The Go Backend schedules runs and stores `backup_settings` / `backup_runs`. The private `backup` worker executes them using MongoDB tools and rclone. The admin page is **System → Backup**; public site visitors cannot operate it. See [ADR-0031](adr/0031-archive-backup-to-google-drive.md) and [ADR-0032](adr/0032-connect-google-drive-from-dashboard.md).

| Data | Backup location | Restore behavior |
| --- | --- | --- |
| MongoDB | `<BACKUP_REMOTE>/mongo/<database>-<UTC timestamp>.archive.gz`, with checksum sidecar | Insert missing documents; no `--drop` and no overwrite of existing IDs |
| Media | `<BACKUP_REMOTE>/media/<bucket>/<object key>` | Copy objects back with the same keys |
| Kafka raw events | Not backed up by this worker | Replay is limited by broker retention; accepted observations are separately in MongoDB |

Settings define the schedule, retained daily/weekly MongoDB copies and optional local-media cleanup. Defaults start the schedule paused and cleanup disabled. The normal backup steps are `MEASURE`, `BACKUP_MONGO`, `BACKUP_MEDIA`, `CLEANUP_MEDIA`; their counters and errors are available in run history.

## 2. Connect storage

Configure the existing `BACKUP_*` deployment variables using [the example configuration](../deploy/.env.example). Real values belong in deployment environment or private local env files. Do not put credentials, session cookies or provider tokens in docs.

The preferred setup is **System → Backup → Connect Google Drive**. The Backend uses the configured Drive OAuth client (or supported sign-in-client fallback), and the redirect is `AUTH_PUBLIC_URL/api/v1/admin/backup/drive/callback`. Configure that redirect and the required Drive access in the provider console. Provider publishing/consent requirements must be checked there; this runbook does not promise a particular review exemption or token lifetime.

The worker retains the resulting rclone configuration in its private `backup-rclone` volume. The OAuth token is not stored as analytical MongoDB data or returned to browser configuration. Connecting/disconnecting is constrained while a backup job is active.

A manual fallback is available inside the backup container:

```bash
docker compose -f deploy/compose.yaml exec backup rclone config
```

Use the remote name matching the prefix of `BACKUP_REMOTE`. For headless authorization, follow rclone's displayed authorization flow on a trusted desktop and return the result to that private wizard. Do not copy token output into a Git-tracked file or a chat log. Do not run competing configuration sessions against the same volume.

Keep the OAuth client/remote identity consistent. The configured `drive.file` scope and the OAuth client affect which remote files can be listed; an apparently empty list after changing clients does not prove that older backups were deleted. Verify access before changing retention or replacing storage.

## 3. Backup and local-media cleanup

Run a backup from the admin page and inspect the completed steps, uploaded object metadata and checksum results. A job acknowledgment or healthy container alone does not prove a usable backup.

Cleanup is a separate destructive operation and remains off unless explicitly enabled. The worker protects media referenced by open trends and only selects local objects old enough under its settings and present remotely under its copy checks. `not_on_remote` objects are retained. This is not a blanket cleanup of MongoDB, Kafka or project folders.

Before enabling cleanup, perform an isolated restore drill and inspect its result. A prior successful drill does not validate changed credentials, storage or software indefinitely.

## 4. Restore

Choose an available MongoDB backup in the admin page and explicitly confirm `RESTORE`. The Backend rejects unconfirmed requests and conflicting active work. Media restoration can be selected separately.

The worker downloads the chosen backup and checks its SHA-256 sidecar when available. A mismatched checksum fails; a missing sidecar is logged as an unverified restore. A correct checksum verifies transport/content integrity, not business-level completeness.

MongoDB restore does not pass `--drop`; existing IDs are not overwritten. Therefore an old backup cannot roll an existing document back to an older value. Any deliberate collection replacement needs a separate, explicitly approved operation. No such deletion is part of this guide's normal restore path.

Media copies retain original object keys. Restored media is subject to the configured cleanup policy on a later backup, so inspect that policy if the objects must stay local.

## 5. Isolated restore drill

[The drill script](../deploy/drill/restore-drill.sh) uses its own Compose project, MongoDB, MinIO and backup destination. It creates synthetic data, backs up, removes a controlled subset in that isolated stack, rejects unconfirmed restore, then verifies restored counts.

```bash
deploy/drill/restore-drill.sh
```

This command starts infrastructure and mutates the disposable drill dataset. `--keep` retains the drill stack for inspection. Review its project/port settings before running alongside another drill. Historical counts/timings are not assertions about the current live database.

## 6. Kafka retention

The local Kafka initializer applies `KAFKA_RAW_RETENTION_MS`, default 14 days. Remote infrastructure can use a different value. Retention is independent of whether the Processor has read a message; expired unread events are lost from Kafka. Accepted events can still be in `item_observations`; rejected raw events are not automatically saved there.

Before deliberately shortening broker retention, inspect ingest rejection counters, pending/expired offsets and recovery needs. This runbook does not automatically alter topics. See [data processing rules](trend-processing.md).

## 7. Troubleshooting

| Symptom | Inspect |
| --- | --- |
| `BACKUP_UNAVAILABLE` | Worker readiness/network and the Backend's unavailable timeout |
| `BACKUP_LOST_JOB` | Worker restart and the stored run; reconcile before requesting another execution |
| Missing rclone remote / invalid grant | Private remote configuration and provider connection; reconnect through the supported setup |
| Empty backup list after client change | OAuth client, scope, remote folder and access to older files |
| Cleanup `not_on_remote` count | Media copy completion and object identity; retained objects are intentional |
| Restore inserts fewer records than the dump contains | Existing IDs, namespace selection, counters and errors; restore does not overwrite |

## Implementation references

- [Backup API/service](../apps/server/internal/backup), [worker steps](../apps/server/internal/backupworker/steps.go).
- [Cleanup protection policy](../apps/server/internal/backupworker/policy.go), [wire contract](../apps/server/internal/backupwire/wire.go).
- [Compose service](../deploy/compose.yaml), [drill configuration](../deploy/drill/compose.drill.yaml).
