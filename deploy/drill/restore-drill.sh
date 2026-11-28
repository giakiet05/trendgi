#!/usr/bin/env bash
# Restore drill (plan v0.8 section 3.14): proves that what the archiver uploads can be brought back.
#
# Starts the isolated archive-drill stack (compose.drill.yaml), seeds documents and images, runs a
# backup through the server API, deletes some documents and images, restores the backup through the
# server API (with the RESTORE confirmation) and compares counts before and after.
#
# Usage: deploy/drill/restore-drill.sh [--keep]
#   --keep  leave the drill stack running afterwards (inspect with
#           `docker compose -f deploy/drill/compose.drill.yaml logs`); otherwise it is removed with its volumes.
# Needs: docker compose, curl, python3. Touches nothing outside the archive-drill project.
set -euo pipefail
cd "$(dirname "$0")"

keep=false
if [[ "${1:-}" == "--keep" ]]; then keep=true; fi
DRILL_MINIO_PASSWORD="$(python3 -c 'import secrets; print(secrets.token_hex(16))')"
export DRILL_MINIO_PASSWORD
api="http://127.0.0.1:${DRILL_API_PORT:-18597}/api/v1/admin/archive"

compose() { docker compose -f compose.drill.yaml "$@"; }
mongo() { compose exec -T mongodb mongosh --quiet trend_detection --eval "$1"; }
rclone_in() { compose exec -T archiver sh -c "$1"; }
field() { python3 -c "import json,sys; d=json.load(sys.stdin); print(eval(sys.argv[1], {}, {'d': d}))" "$1"; }

finish() {
  if [[ "$keep" == false ]]; then
    echo "== Removing the drill stack"
    compose down --volumes --remove-orphans >/dev/null 2>&1 || true
  fi
}
trap finish EXIT

# counts prints one line per collection plus the media object count, sorted, for diffing.
counts() {
  mongo 'for (const c of ["item_observations","content_items","item_documents","trends"]) print(c + " " + db[c].countDocuments({}))'
  echo "media_objects $(rclone_in 'rclone size minio:thesis-media --json' | field 'd["count"]')"
}

# print_steps renders the step states of a run response, one line per step.
print_steps='
import json, sys
for step in json.load(sys.stdin)["data"]["step_states"]:
    print("   %-14s %-10s %s" % (step["type"], step["status"], step.get("result") or step.get("error", "")))
'

# wait_run polls a run until it leaves QUEUED/RUNNING and prints its steps; fails unless it SUCCEEDED.
wait_run() {
  local id="$1" body status
  for _ in $(seq 1 150); do
    body="$(curl -sf "$api/runs/$id")"
    status="$(echo "$body" | field 'd["data"]["status"]')"
    if [[ "$status" != QUEUED && "$status" != RUNNING ]]; then
      echo "$body" | python3 -c "$print_steps"
      echo "   run $id: $status"
      [[ "$status" == SUCCEEDED ]] || { echo "Run did not succeed: $(echo "$body" | field 'd["data"]["error"]')"; exit 1; }
      return
    fi
    sleep 2
  done
  echo "Run $id did not finish in 5 minutes"; exit 1
}

echo "== Starting the drill stack (builds the server and archiver images from this checkout)"
compose build --quiet server-bootstrap archiver
compose up --detach --wait server archiver >/dev/null

echo "== Seeding 500 posts (items, observations, documents), one open trend and 20 images"
mongo '
const media = i => ({role: "image", position: 0, status: "STORED",
  storage: {bucket: "thesis-media", object_key: "images/sha256/drill-" + i, sha256: "drill-" + i}});
const ids = [...Array(500).keys()];
db.content_items.insertMany(ids.map(i => ({_id: "item-" + i, source: "news"})));
db.item_observations.insertMany(ids.map(i => ({_id: "obs-" + i, content_item_id: "item-" + i,
  content: {text: "post " + i, media: i < 20 ? [media(i)] : []}})));
db.item_documents.insertMany(ids.map(i => ({_id: "doc-" + i, content_item_id: "item-" + i})));
db.trends.insertOne({_id: "trend-open", status: "RISING", evidence_document_ids: ["doc-0", "doc-1"]});' >/dev/null
rclone_in 'for i in $(seq 0 19); do head -c 4096 /dev/urandom | rclone rcat "minio:thesis-media/images/sha256/drill-$i"; done'
before="$(counts)"
echo "$before" | sed 's/^/   /'

echo "== Backup through the server: MEASURE, BACKUP_MONGO, BACKUP_MEDIA"
run_id="$(curl -sf -X POST "$api/runs" -H 'Content-Type: application/json' \
  -d '{"steps":["MEASURE","BACKUP_MONGO","BACKUP_MEDIA"]}' | field 'd["data"]["id"]')"
wait_run "$run_id"
backup="$(curl -sf "$api/backups" | field 'd["data"][0]["name"]')"
echo "   newest backup: $backup"

echo "== Deleting 5 observations, 3 items, 2 documents and 3 images"
mongo '
db.item_observations.deleteMany({_id: {$in: ["obs-1", "obs-2", "obs-3", "obs-4", "obs-5"]}});
db.content_items.deleteMany({_id: {$in: ["item-7", "item-8", "item-9"]}});
db.item_documents.deleteMany({_id: {$in: ["doc-0", "doc-1"]}});' >/dev/null
rclone_in 'for i in 2 3 4; do rclone deletefile "minio:thesis-media/images/sha256/drill-$i"; done'
counts | sed 's/^/   /'

echo "== Restore without the confirmation text must be refused"
code="$(curl -s -o /dev/null -w '%{http_code}' -X POST "$api/restore" -H 'Content-Type: application/json' \
  -d "{\"backup\":\"$backup\",\"media\":true}")"
[[ "$code" == 422 ]] || { echo "Expected HTTP 422, got $code"; exit 1; }
echo "   refused with HTTP $code"

echo "== Restore through the server: RESTORE_MONGO ($backup) and RESTORE_MEDIA"
restore_id="$(curl -sf -X POST "$api/restore" -H 'Content-Type: application/json' \
  -d "{\"backup\":\"$backup\",\"media\":true,\"confirm\":\"RESTORE\"}" | field 'd["data"]["id"]')"
wait_run "$restore_id"
after="$(counts)"
echo "$after" | sed 's/^/   /'

if [[ "$before" == "$after" ]]; then
  echo "== Drill passed: counts after the restore match the counts before the deletion"
else
  echo "== Drill FAILED: counts differ"
  diff <(echo "$before") <(echo "$after") || true
  exit 1
fi
