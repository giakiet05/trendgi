#!/usr/bin/env bash
# Run a lab script in the local processor image: no network, repo read-only, only this folder writable.
set -euo pipefail
ROOT="$(cd "$(dirname "$0")/../.." && pwd)"
CORPUS="${CORPUS:?set CORPUS to the folder holding corpus-66k-flat and corpus-66k-full}"
exec docker run --rm --network none --cpus "${CPUS:-10}" --memory "${MEM:-6g}" --user "$(id -u):$(id -g)" \
  -e HOME=/tmp -e NUMBA_CACHE_DIR=/tmp/numba -e PYTHONDONTWRITEBYTECODE=1 -e OPENBLAS_NUM_THREADS=2 -e OMP_NUM_THREADS=2 \
  -e PYTHONPATH=/src:/contracts:/lab \
  -v "$ROOT/apps/processor/src:/src:ro" -v "$ROOT/packages/contracts/src:/contracts:ro" \
  -v "$ROOT/experiments/lab/reports/topic-trend-research/scripts:/scripts:ro" -v "$ROOT/experiments/ground-truth:/gt:ro" \
  -v "$CORPUS:/corpus:ro" -v "$ROOT/experiments/hdbscan-fair-comparison:/lab" -w /lab \
  --entrypoint python thesis-processor:leiden-test "$@"
