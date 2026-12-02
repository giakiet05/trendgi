#!/usr/bin/env bash
# Full-window lab series per (min_cluster_size, seed), then trend detection without LLM and scoring with detection.
# Usage: [NAME_PREFIX=flat-] run_mcs_full.sh <seed> <mcs>...
set -uo pipefail
cd /home/giakiet05/programming/thesis
B=01a21817-f552-7db3-99f0-161c339f87cf
seed=$1; shift
compose=(docker compose -f deploy/compose.yaml -f deploy/compose.override.yaml -f deploy/compose.dev.yaml --profile processor --profile lab)
proc=("${compose[@]}" run --rm --no-deps -e LAB_MONGODB_URI=mongodb://lab-mongo:27017 -e PYTHONDONTWRITEBYTECODE=1
  -v "$PWD/experiments/lab/runs:/output" -v "$PWD/experiments/ground-truth:/gt")
for mcs in "$@"; do
  name="${NAME_PREFIX:-}mcs${mcs}-s${seed}"
  echo "=== $name $(date +%T)"
  experiments/lab/lab.sh run --name "$name" --base-run $B --seeds "$seed" --from 2026-10-20T17:00:00+00:00 \
    --to 2026-11-04T05:00:00+00:00 --step-hours 6 --set compose_recipe=v3 --set min_cluster_size="$mcs" > "$LOGDIR/$name.run.log" 2>&1
  echo "run exit $? $(date +%T)"
  "${proc[@]}" processor lab evaluate --runs-file "/output/$name/runs.jsonl" > "$LOGDIR/$name.eval.log" 2>&1
  echo "evaluate exit $? $(date +%T)"
  "${proc[@]}" -w /gt --entrypoint python processor /gt/evaluate_trends.py --mongodb-uri mongodb://lab-mongo:27017 --database lab \
    --runs-file "/output/$name/runs.jsonl" --labels /gt/sets/trend-labels-20261127 --trend-namespace "$name" \
    --output "/output/$name/trend-report-detect.json" > "$LOGDIR/$name.score.log" 2>&1
  echo "score exit $? $(date +%T)"
done
