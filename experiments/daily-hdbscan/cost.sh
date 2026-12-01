#!/usr/bin/env bash
# Cost runs of the daily clustering experiment on real data only: the 19,276-document window and the 66k corpus
# (every kept document of bt-66k-v08-episode, exported by export_corpus.py into data/corpus).
#
#   experiments/daily-hdbscan/cost.sh [window|corpus ...]      # default: both
#
# Per dataset, one at a time on 4 cores with a 3 GB cap like the homeserver: full clustering (the two-stage lab's
# cluster_cli.py, pipeline parameters), stage A for each daily min_cluster_size and stage B for each link, seed 42.
# Rows go to data/peaks.jsonl; results/cost.json is built from it by cost_table.py. Outputs under data/cost/<dataset>.
set -euo pipefail

here="$(cd "$(dirname "$0")" && pwd)"
cd "$here"
datasets=("${@:-window corpus}")
read -r -a datasets <<< "${datasets[*]}"

for dataset in "${datasets[@]}"; do
  if [[ ! -f data/$dataset/embeddings.npy ]]; then
    echo "missing data/$dataset (run export_corpus.py first)" >&2
    exit 1
  fi
  out="data/cost/$dataset"
  ./run.sh 3g /ts/cluster_cli.py full --window "data/$dataset" --seed 42 --out "$out/full" || true
  for size in 15 30 50; do
    ./run.sh 3g daily_cli.py stage-a --window "data/$dataset" --min-cluster-size "$size" --seed 42 --out "$out/stage-a-m$size" || continue
    for link in cc0.85 cc0.9 hdb; do
      ./run.sh 3g daily_cli.py stage-b --window "data/$dataset" --stage-a "$out/stage-a-m$size" --link "$link" --seed 42 --runs "$out/arms" || true
    done
  done
done
python3 cost_table.py --data data --output results/cost.json
