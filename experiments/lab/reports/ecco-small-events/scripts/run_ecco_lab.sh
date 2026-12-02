#!/usr/bin/env bash
# Lab series for the ECCO investigation; each config is a 9-run series, seed 42, scored by lab.sh.
set -uo pipefail
cd /home/giakiet05/programming/thesis
B=01a21817-f552-7db3-99f0-161c339f87cf
common=(--base-run $B --seeds 42 --from 2026-11-02T05:00:00+00:00 --to 2026-11-04T05:00:00+00:00 --step-hours 6 --set compose_recipe=v3)
run() { name=$1; shift; echo "=== $name $(date +%T)"; experiments/lab/lab.sh run --name "$name" "${common[@]}" "$@" > "$LOGDIR/$name.log" 2>&1; echo "exit $? $(date +%T)"; }
run ecco-base
run ecco-burst48 --set burst_mode=on --set burst_window_hours=48 --set burst_alpha=0.005
run ecco-burst24 --set burst_mode=on --set burst_window_hours=24 --set burst_alpha=0.005
run ecco-mcs50 --set min_cluster_size=50
run ecco-mcs30 --set min_cluster_size=30
