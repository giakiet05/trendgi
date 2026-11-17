#!/usr/bin/env bash
# Run calibrate.py in the processor image against the lab database, with the working-tree processor
# source (so the current prompt is measured without rebuilding the image) and the processor's OpenAI key.
#
#   experiments/llm-calibration/run.sh synthetic --run <lab-run-id> [--dry-run]
#   experiments/llm-calibration/run.sh real --run <lab-run-id> [--run <lab-run-id> ...]
#   experiments/llm-calibration/run.sh report
set -euo pipefail

cd "$(git rev-parse --show-toplevel)"
compose=(docker compose --env-file deploy/.env --env-file deploy/.env.server -f deploy/compose.yaml -f deploy/compose.dev.yaml --profile processor --profile lab)
mkdir -p experiments/llm-calibration/output  # created here so the container user can write to it
"${compose[@]}" up -d --wait lab-mongo >/dev/null
"${compose[@]}" run --rm --no-deps -e PYTHONDONTWRITEBYTECODE=1 -e PYTHONPATH=/src -e LAB_MONGODB_URI=mongodb://lab-mongo:27017 \
  -v "$PWD/apps/processor/src:/src:ro" -v "$PWD/experiments/ground-truth:/gt:ro" \
  -v "$PWD/experiments/llm-calibration/output:/out" -v "$PWD/experiments/llm-calibration:/cal:ro" \
  --entrypoint python processor /cal/calibrate.py "$@"
