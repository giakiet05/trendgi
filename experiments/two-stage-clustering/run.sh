#!/usr/bin/env bash
# Run one step of the two-stage clustering experiment (plan v0.9 section 3.6.4) in a fresh processor container.
#
#   experiments/two-stage-clustering/run.sh <memory-cap> <script.py> [args...]
#
# Each step gets its own container capped at <memory-cap> and CPUS cores (default 4, like the homeserver) (e.g. 3g, the homeserver's free RAM), so an out-of-memory
# step is killed without touching the host, and the container's cgroup `memory.peak` (Python, JVM and all children)
# is appended to data/peaks.jsonl with the step's arguments and exit code. The container joins the deploy network to
# read MongoDB (export only); the URI is taken from the running processor, never printed. No LLM, nothing written to
# MongoDB. Data lives in experiments/two-stage-clustering/data (gitignored).
set -euo pipefail

here="$(cd "$(dirname "$0")" && pwd)"
cap="$1"; shift
script="$1"; shift
image="${PROCESSOR_IMAGE:-ghcr.io/giakiet05/thesis-processor:main}"
mkdir -p "$here/data"
uri="$(docker exec deploy-processor-1 printenv PROCESSOR_MONGODB_URI)"
started=$(date +%s)
set +e
docker run --rm --network deploy_backend --memory "$cap" --memory-swap "$cap" --cpus "${CPUS:-4}" \
  -e PROCESSOR_MONGODB_URI="$uri" -e PYTHONDONTWRITEBYTECODE=1 -e PYTHONPATH=/exp:/gt \
  -v "$here:/exp" -v "$here/../ground-truth:/gt:ro" -w /exp --entrypoint sh "$image" \
  -c 'python "$@"; code=$?; echo "{\"peak_bytes\": $(cat /sys/fs/cgroup/memory.peak), \"exit\": $code}" > /exp/data/.peak; exit $code' \
  sh "$script" "$@"
code=$?
set -e
elapsed=$(( $(date +%s) - started ))
python3 - "$here/data" "$cap" "$script" "$code" "$elapsed" "$@" <<'EOF'
import json, sys
from pathlib import Path
data, cap, script, code, elapsed, *args = sys.argv[1:]
peak_file = Path(data) / ".peak"
peak = json.loads(peak_file.read_text()) if peak_file.exists() else {"peak_bytes": None}
peak_file.unlink(missing_ok=True)
row = {"script": script, "args": args, "cap": cap, "exit": int(code), "container_seconds": round(float(elapsed), 1),
       "peak_mb": round(peak["peak_bytes"] / 2**20, 1) if peak.get("peak_bytes") else None}
with (Path(data) / "peaks.jsonl").open("a") as handle:
    handle.write(json.dumps(row) + "\n")
print(json.dumps(row))
EOF
exit "$code"
