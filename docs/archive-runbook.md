# Archive and backup runbook

Plan v0.8 section 3.14, [ADR-0031](adr/0031-archive-backup-to-google-drive.md). The `archiver` service backs up
MongoDB and the MinIO images to Google Drive every day and restores them on request; the server schedules runs
and keeps their history; the dashboard page **System → Archive** controls everything.

## What goes where

| Data | On Drive (`<ARCHIVER_REMOTE>/...`) | Kept | Restored with |
| --- | --- | --- | --- |
| MongoDB `trend_detection` | `mongo/trend_detection-<UTC time>.archive.gz` (mongodump `--gzip --archive`) plus `.sha256` | 7 daily + 4 weekly (settings) | `mongorestore` without `--drop`: inserts missing documents only |
| MinIO bucket `thesis-media` | `media/thesis-media/<same object key>` | every image, forever | `rclone copy` back, keys unchanged |
| Kafka raw topics | not archived | 14 days in Kafka | not needed: every accepted event is in `item_observations` |

A daily run (default 02:30 Asia/Ho_Chi_Minh) runs `MEASURE`, `BACKUP_MONGO`, `BACKUP_MEDIA` and `CLEANUP_MEDIA`.
Cleanup is **off** by default: with it on, local images older than `media_hot_days` (30) that Drive already holds
are deleted, except images of posts that are evidence of open trends.

The schedule starts **paused**, because nothing can reach Drive before the one-time setup below.

## Connect Google Drive from the dashboard (preferred, ADR-0032)

**Purpose.** Same result as the manual setup below, without rclone on a laptop or a shell on the server:
an admin clicks **Connect Google Drive** on System → Archive → Overview, approves the Google consent page,
and the server hands the token to the archiver, which writes it into `rclone.conf`. The token never reaches
MongoDB or a log line.

**One-time preparation in Google Cloud Console** (the project of the sign-in OAuth client, or a separate one):

1. *APIs & Services → Library*: enable **Google Drive API**.
2. *Credentials → the OAuth client (Web application)*: add the redirect URI
   `AUTH_PUBLIC_URL/api/v1/admin/archive/drive/callback`, for example
   `https://socitrend.giakiet.io.vn/api/v1/admin/archive/drive/callback`, or
   `http://localhost:3090/api/v1/admin/archive/drive/callback` for the local stack.
3. *OAuth consent screen*: publishing status **In production**. In *Testing* refresh tokens expire after
   7 days and backups stop every week. `drive.file` is not a sensitive scope, so Google needs no app review.
4. The server uses `ARCHIVER_DRIVE_CLIENT_ID`/`ARCHIVER_DRIVE_CLIENT_SECRET`, or the sign-in client
   (`AUTH_OIDC_CLIENT_ID`/`SECRET`) when they are empty, plus `AUTH_PUBLIC_URL`. Locally (`AUTH_MODE=off`) set
   `AUTH_PUBLIC_URL=http://localhost:3090` and the client in `deploy/.env` to use the button.

The Overview tab then shows the account, when and by whom it was connected, the Drive quota and problems
(`TOKEN_INVALID` means reconnect). **Disconnect** removes the token from the archiver and revokes it at Google;
backups already on Drive stay. Connecting is refused while an archive or restore run is active.

**Keep one OAuth client per server.** `drive.file` only shows files created by the same OAuth client. Backups
written through the manual wizard (rclone's built-in client) are invisible after connecting from the dashboard,
and the other way round: the backup list turns empty and the next backup creates a second folder with the same
name. Connect from the dashboard from the start, and do not change `ARCHIVER_DRIVE_CLIENT_ID` afterwards. If it
must change, restore what is needed first: files copied by hand in the Drive web UI are not visible to the
new client either, because Drive counts them as created by the web UI.

## One-time setup: connect Google Drive by hand (fallback)

**Purpose.** Give rclone inside the archiver container an OAuth token for Kiệt's personal Google Drive, so the
archiver can write the archive folder. Done once per server; the token is refreshed automatically afterwards.

**Scope granted.** `drive.file`: rclone sees and changes only the files and folders it created itself. It cannot
read anything else in the Drive.

**Why not a service account.** A Google service account has no storage quota of its own, and files it creates
cannot be stored in a personal (non-Workspace) Drive; uploads fail with *"Service Accounts do not have storage
quota"*. Only Shared Drives (Google Workspace) avoid this, and a personal Gmail account has none. So rclone uses
Kiệt's own account through OAuth, and the archive counts against that account's storage.

**Where it lands.** `/config/rclone/rclone.conf` inside the container, i.e. the Docker volume `archiver-rclone`.
That file contains the refresh token: treat it as a secret, never commit it, never put it in the archive.

**Steps** (the homeserver has no browser, so the Google login happens on the laptop):

1. On the laptop (EndeavourOS), install rclone once:

   ```bash
   sudo pacman -S rclone
   ```

2. On the homeserver, find the archiver container and start the configuration wizard in it:

   ```bash
   docker ps --filter name=archiver --format '{{.Names}}'
   ```

   ```bash
   docker exec -it <archiver container name> rclone config
   ```

   Answer the wizard:

   | Prompt | Answer |
   | --- | --- |
   | `n/s/q>` | `n` (new remote) |
   | `name>` | `gdrive` (must match the part before `:` in `ARCHIVER_REMOTE`) |
   | `Storage>` | `drive` (Google Drive) |
   | `client_id>` / `client_secret>` | leave empty (rclone's own OAuth client) |
   | `scope>` | `drive.file` |
   | `service_account_file>` | leave empty |
   | `Edit advanced config?` | `n` |
   | `Use web browser to automatically authenticate?` | `n` (headless server) |

   The wizard then prints a command like `rclone authorize "drive" "eyJ..."`.

3. Run exactly that printed command on the laptop. A browser opens; sign in with Kiệt's Google account and allow
   access. The laptop prints a token block (`{"access_token":...}`); copy all of it.

4. Paste the token into the wizard on the homeserver, answer `n` to *"Configure this as a Shared Drive"*, `y` to
   keep the remote, then `q` to quit.

5. Create the archive folder and check access:

   ```bash
   docker exec <archiver container name> rclone mkdir gdrive:socitrend-archive
   ```

   ```bash
   docker exec <archiver container name> rclone lsd gdrive:
   ```

6. Only if the remote or folder is named differently: set `ARCHIVER_REMOTE` (for example `gdrive:other-folder`)
   in the Coolify environment variables and redeploy. The default is `gdrive:socitrend-archive`.

7. Dashboard → System → Archive → **Run now** with *Measure*, *Back up MongoDB* and *Back up images*. When the run
   succeeds, press **Resume schedule**.

Notes:

- The first image backup copies every image (about 38k files on 27/11). Drive accepts only a few new files per
  second, so it can take hours; a step stops after `ARCHIVER_STEP_TIMEOUT` (6h) and the next run continues where
  it stopped, because `rclone copy` skips files already on Drive.
- If you create your own OAuth client instead of rclone's, publish it to *Production*: a client left in
  *Testing* gets refresh tokens that expire after 7 days, and backups would stop every week.
- A new server only needs the same `rclone.conf`: copy it into the new `archiver-rclone` volume, or run the
  wizard again.

## Restore

From the dashboard (System → Archive), both need two confirmations (review, then type `RESTORE`):

- **MongoDB:** *Backups on the archive* → **Restore…** on the newest backup from before the problem. Every missing
  document comes back; documents that exist are kept unchanged, so restoring twice is safe. The run result shows
  `restored` (inserted) and `already_present` (skipped) counts.
- **Images:** **Restore images…**, optionally limited to the dates the images were stored. Existing images are
  skipped. With cleanup on, restored images older than the hot window are deleted again by the next cleanup, so
  turn cleanup off first if they must stay local.

Rolling a collection back to an older state needs that collection emptied first (restore never overwrites).
That is a manual, destructive step: decide it explicitly, never as routine.

The same restore without the dashboard, from the server API (admin):

```bash
curl -X POST http://<server>/api/v1/admin/archive/restore -H 'Content-Type: application/json' \
  -d '{"backup":"trend_detection-20261127T193000Z.archive.gz","media":true,"confirm":"RESTORE"}'
```

## Restore drill

Required before turning cleanup on (plan 3.14). The drill runs an isolated copy of the archive path
(own Compose project `archive-drill`, own MongoDB, MinIO, server and archiver, a folder volume instead of Drive):

```bash
deploy/drill/restore-drill.sh
```

It seeds 500 posts, one open trend and 20 images, backs up through the server API, deletes 10 documents and
3 images, checks that a restore without `RESTORE` is refused, restores, and fails unless every count matches.
`--keep` leaves the stack running for inspection.

Drill record, 27/11/2026 (local stack):

- Synthetic drill: backup SUCCEEDED; after deleting 5 observations, 3 items, 2 documents and 3 images, the
  restore inserted exactly 10 documents (1,506 already present, untouched) and copied 3 images; all counts
  matched (500/500/500/1 documents, 20 images).
- Real data: `BACKUP_MONGO` of the local `trend_detection` (about 9.4 million documents) produced a 939 MiB
  archive in 2 minutes, verified by re-download checksum. Restored into an empty MongoDB in 5 minutes 10 seconds
  (9,394,533 documents inserted); every data collection's count matched the source exactly. The only
  differences were rows written after the dump (`auth_sessions` +1) and one `run_logs` line removed by its
  14-day TTL.

## Kafka raw-topic retention

Raw topics change from `retention.ms=-1` (never delete) to 14 days (`1209600000`). The local stack applies it in
`kafka-init` (compose.dev.yaml) on every start, from `KAFKA_RAW_RETENTION_MS` in `deploy/.env` (default 14 days;
`-1` restores keep-forever). Before the change, events rejected at ingest were counted, since
they exist only in Kafka: **0** on the local stack (69,253 read, 69,253 accepted).

The homeserver's Kafka belongs to the infrastructure, not to this repository's compose file, so change it there
by hand, after counting rejected events on the homeserver too:

1. Count rejected events (they are counted per INGEST attempt as `rejected_<CODE>`):

   ```bash
   docker exec -i <mongodb container> mongosh "<server MongoDB URI>" --quiet --eval 'printjson(db.pipeline_runs.aggregate([{$unwind:"$steps"},{$match:{"steps.name":"STORE_OBSERVATIONS"}},{$unwind:"$steps.attempts"},{$project:{c:{$objectToArray:{$ifNull:["$steps.attempts.counts",{}]}}}},{$unwind:"$c"},{$match:{"c.k":/^rejected_|^records_read$|^accepted$/}},{$group:{_id:"$c.k",n:{$sum:"$c.v"}}}]).toArray())'
   ```

   Any `rejected_*` total above zero: look at those events (run logs, message `raw event rejected`) before
   changing retention; if they are malformed junk, go ahead.

2. Alter each raw topic (repeat for `raw-threads raw-tiktok raw-youtube raw-news raw-facebook`):

   ```bash
   docker exec <kafka container> /opt/kafka/bin/kafka-configs.sh --bootstrap-server localhost:9092 --alter --entity-type topics --entity-name raw-threads --add-config retention.ms=1209600000
   ```

3. Check:

   ```bash
   docker exec <kafka container> /opt/kafka/bin/kafka-configs.sh --bootstrap-server localhost:9092 --describe --entity-type topics --entity-name raw-threads
   ```

## Troubleshooting

| Symptom | Cause and fix |
| --- | --- |
| Run fails with `ARCHIVER_UNAVAILABLE` | The archiver container is down or unreachable for 10 minutes; check `docker logs` of the archiver. |
| Run fails with `ARCHIVER_LOST_JOB` | The archiver restarted during the run (deploy, crash). Start a new run; copies are incremental. |
| Step error `didn't find section in config file ("gdrive")` | `rclone config` was not done in this archiver volume. |
| Step error mentions `invalid_grant` or `token expired` | The Drive token was revoked or expired: run the wizard again (`rclone config reconnect gdrive:`). |
| Backups list says the archiver or remote is unavailable | Same as above; listing reads Drive directly. |
| `CLEANUP_MEDIA` shows `not_on_remote` > 0 | Those images are not on Drive yet (or differ in size) and were kept; the next `BACKUP_MEDIA` copies them. |
