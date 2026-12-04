#!/usr/bin/env bash
# Cost runs of the two-stage experiment: wall time and peak RAM against n (plan v0.9 section 3.6.4).
#
#   experiments/two-stage-clustering/cost.sh [k] [partition]      # default 3000 day
#
# n above the 19,276-document window is made of noisy copies of it (cost only, never scored). Every step runs on
# 4 cores like the homeserver; full clustering and stage 2 get a 3 GB cap (the homeserver's free RAM), stage 1 a
# 4 GB cap with a 2 GB Spark driver. An arm stops growing n after its first failure (OOM kill = exit 137), so the
# machine is never pushed further. Rows go to data/peaks.jsonl; results/cost.json is built from it by cost_table.py.
set -euo pipefail

here="$(cd "$(dirname "$0")" && pwd)"
cd "$here"
k="${1:-3000}"
mode="${2:-day}"
sizes=(19276 66000 150000 300000 500000 1000000)
full_ok=1 stage1_ok=1 posts_ok=1 repeat_ok=1

for n in "${sizes[@]}"; do
  if (( full_ok )); then
    ./run.sh 3g cluster_cli.py full --n "$n" --out "data/cost/full-$n" || full_ok=0
  fi
  stage="data/cost/k$k-$mode-$n"
  if (( stage1_ok )); then
    ./run.sh 4g stage1_spark.py --k "$k" --partition "$mode" --n "$n" --cores 4 --driver-memory 2g --out "$stage" || stage1_ok=0
  fi
  if [[ -f $stage/stage1.npz ]]; then
    if (( posts_ok )); then
      ./run.sh 3g cluster_cli.py stage2 --n "$n" --stage1 "$stage" --weighting posts --out "data/cost/k$k-$mode-posts-$n" || posts_ok=0
    fi
    if (( repeat_ok )); then
      ./run.sh 3g cluster_cli.py stage2 --n "$n" --stage1 "$stage" --weighting repeat --out "data/cost/k$k-$mode-repeat-$n" || repeat_ok=0
    fi
  fi
  if (( !full_ok && !stage1_ok )); then
    break
  fi
done
