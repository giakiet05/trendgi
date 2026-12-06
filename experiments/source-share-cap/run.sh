#!/usr/bin/env bash
# Source share cap (ADR-0045) lab series: replay SELECT_DOCUMENTS..MATCH_TOPICS of the 66k valley-carve series
# without and with `source_max_share`, run EVALUATE_TRENDS without the LLM, and score both against the trend labels.
#
#   [SEEDS=43] experiments/source-share-cap/run.sh [--skip-snapshot] <name>=<share|none> ...
#
# Uses the working tree's processor code (mounted over the image's package). Reads the deploy database only to
# snapshot it into the disposable lab-mongo; never calls the encoder or the LLM.
set -euo pipefail

cd "$(git rev-parse --show-toplevel)"
BASE_RUN=01a23c14-6608-7082-b15b-49c95011e318   # last run of bt-66k-v09-prompt-v7-v5 (valley_carve, v3)
FROM=2026-10-22T23:00:00+00:00
TO=2026-11-04T05:00:00+00:00
LABELS=sets/trend-labels-20261127
OUT=experiments/lab/runs
compose=(docker compose -f deploy/compose.yaml -f deploy/compose.override.yaml -f deploy/compose.dev.yaml --profile processor --profile lab)
processor=("${compose[@]}" run --rm --no-deps -e LAB_MONGODB_URI=mongodb://lab-mongo:27017 -e PYTHONDONTWRITEBYTECODE=1
  -v "$PWD/$OUT:/output" -v "$PWD/experiments/ground-truth:/gt"
  -v "$PWD/apps/processor/src/trend_processor:/usr/local/lib/python3.14/site-packages/trend_processor:ro")

"${compose[@]}" up -d --wait lab-mongo >/dev/null
if [[ "${1:-}" == "--skip-snapshot" ]]; then
  shift
else
  "${processor[@]}" processor lab snapshot
fi

for spec in "$@"; do
  name="${spec%%=*}" share="${spec#*=}"
  sets=()
  [[ "$share" == none ]] || sets=(--set "source_max_share=$share")
  echo "== $name (source_max_share=$share) $(date -u +%H:%M:%SZ)"
  "${processor[@]}" processor lab run --output /output --base-run "$BASE_RUN" --name "$name" \
    --from "$FROM" --to "$TO" ${SEEDS:+--seeds "$SEEDS"} "${sets[@]}"
  "${processor[@]}" processor lab evaluate --runs-file "/output/$name/runs.jsonl"
  "${processor[@]}" -w /gt --entrypoint python processor /gt/evaluate_trends.py --mongodb-uri mongodb://lab-mongo:27017 \
    --database lab --runs-file "/output/$name/runs.jsonl" --labels "/gt/$LABELS" --output "/output/$name/trend-report.json"
done
echo "done $(date -u +%H:%M:%SZ)"
