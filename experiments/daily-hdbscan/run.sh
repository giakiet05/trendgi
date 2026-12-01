#!/usr/bin/env bash
# Run one step of the daily clustering experiment in a fresh processor container.
#
#   experiments/daily-hdbscan/run.sh <memory-cap> <script.py | -m module> [args...]
#
# Each step gets its own container capped at <memory-cap> and CPUS cores (default 4, like the homeserver), so an
# out-of-memory step is killed without touching the host. The container's cgroup `memory.peak` is appended to
# data/peaks.jsonl with the step's arguments, wall time and exit code. The two-stage lab is mounted read-only for
# its helpers (twostage.py, evaluate.py), the ground-truth package for trend scoring. No network, no MongoDB, no LLM.
set -euo pipefail

here="$(cd "$(dirname "$0")" && pwd)"
cap="$1"; shift
image="${PROCESSOR_IMAGE:-ghcr.io/giakiet05/thesis-processor:main}"
mkdir -p "$here/data"
peak_file="$here/data/.peak-$$"
started=$(date +%s)
set +e
docker run --rm --network none --memory "$cap" --memory-swap "$cap" --cpus "${CPUS:-4}" \
  -e PYTHONDONTWRITEBYTECODE=1 -e PYTHONPATH=/exp:/ts:/gt -e PEAK_FILE="/exp/data/.peak-$$" \
  -v "$here:/exp" -v "$here/../two-stage-clustering:/ts:ro" -v "$here/../ground-truth:/gt:ro" -w /exp --entrypoint sh "$image" \
  -c 'python "$@"; code=$?; echo "{\"peak_bytes\": $(cat /sys/fs/cgroup/memory.peak), \"exit\": $code}" > "$PEAK_FILE"; exit $code' \
  sh "$@"
code=$?
set -e
elapsed=$(( $(date +%s) - started ))
python3 - "$here/data" "$peak_file" "$cap" "$code" "$elapsed" "$@" <<'PY'
import json, sys
from pathlib import Path
data, peak_path, cap, code, elapsed, *args = sys.argv[1:]
peak_file = Path(peak_path)
peak = json.loads(peak_file.read_text()) if peak_file.exists() else {"peak_bytes": None}
peak_file.unlink(missing_ok=True)
row = {"args": args, "cap": cap, "exit": int(code), "container_seconds": round(float(elapsed), 1),
       "peak_mb": round(peak["peak_bytes"] / 2**20, 1) if peak.get("peak_bytes") else None}
with (Path(data) / "peaks.jsonl").open("a") as handle:
    handle.write(json.dumps(row) + "\n")
print(json.dumps(row))
PY
exit "$code"
