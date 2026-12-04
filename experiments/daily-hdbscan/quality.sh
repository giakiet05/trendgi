#!/usr/bin/env bash
# Quality runs of the daily clustering experiment on the real 19,276-document window, then the scoring.
#
#   experiments/daily-hdbscan/quality.sh
#
# Per seed (42, 43, 44) and daily min_cluster_size (15, 30, 50): stage A (UMAP + HDBSCAN per UTC day), then stage B
# with each link (connected components at centered cosine 0.85 / 0.9, HDBSCAN on centroids), each writing the
# outlier and assign variants. The full-clustering arms (full-s42..44) are copied from the two-stage lab, so ARI and
# the acceptance rule compare against the same reference. Steps run one at a time on 4 cores with a 3 GB cap, so
# their times double as the 19k cost numbers. A step whose output exists is skipped (resumable).
set -euo pipefail

here="$(cd "$(dirname "$0")" && pwd)"
cd "$here"
seeds=(42 43 44)
sizes=(15 30 50)
links=(cc0.85 cc0.9 hdb)

for seed in "${seeds[@]}"; do
  for size in "${sizes[@]}"; do
    stage="data/runs/stage-a-m$size-s$seed"
    [[ -f $stage/stage_a.npz ]] || ./run.sh 3g daily_cli.py stage-a --min-cluster-size "$size" --seed "$seed" --out "$stage"
    for link in "${links[@]}"; do
      [[ -f data/runs/d$size-${link/./}-asg-s$seed/labels.npy ]] || ./run.sh 3g daily_cli.py stage-b --stage-a "$stage" --link "$link" --seed "$seed"
    done
  done
done
./run.sh 3g /ts/evaluate.py --window data/window --runs data/runs --labels /gt/sets/trend-labels-20261127 --output results/quality.json
