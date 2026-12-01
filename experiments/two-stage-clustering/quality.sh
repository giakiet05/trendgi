#!/usr/bin/env bash
# Quality runs of the two-stage experiment on the real window (plan v0.9 section 3.6.4), then the scoring.
#
#   experiments/two-stage-clustering/quality.sh
#
# Arms per seed (42, 43, 44): full clustering (reference), sample fit at 30% (plan 3.6.3), and stage 1 with
# k in {1000, 3000, 10000} x partition {day, random}, each followed by stage 2 with weighting {posts, repeat}.
# Stage 1 uses 12 cores here (quality only; cost runs use 4); every other step uses 4 cores and a 3 GB cap.
# A step whose output exists is skipped, so the script can be resumed.
set -euo pipefail

here="$(cd "$(dirname "$0")" && pwd)"
cd "$here"
seeds=(42 43 44)
ks=(1000 3000 10000)
modes=(day random)

for seed in "${seeds[@]}"; do
  [[ -f data/runs/full-s$seed/labels.npy ]] || ./run.sh 3g cluster_cli.py full --seed "$seed" --out "data/runs/full-s$seed"
  [[ -f data/runs/sample30-s$seed/labels.npy ]] || ./run.sh 3g cluster_cli.py sample --seed "$seed" --fraction 0.3 --out "data/runs/sample30-s$seed"
  for k in "${ks[@]}"; do
    for mode in "${modes[@]}"; do
      stage="data/runs/k$k-$mode-s$seed"
      [[ -f $stage/stage1.npz ]] || CPUS=12 ./run.sh 6g stage1_spark.py --k "$k" --partition "$mode" --seed "$seed" --cores 12 \
        --driver-memory 4g --out "$stage"
      for weighting in posts repeat; do
        out="data/runs/k$k-$mode-$weighting-s$seed"
        [[ -f $out/labels.npy ]] || ./run.sh 3g cluster_cli.py stage2 --stage1 "$stage" --weighting "$weighting" --seed "$seed" --out "$out"
      done
    done
  done
done
./run.sh 3g evaluate.py --output results/quality.json
