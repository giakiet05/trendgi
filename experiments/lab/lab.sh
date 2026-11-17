#!/usr/bin/env bash
# Run `trend-processor lab` experiments against the deploy stack's data, then score them.
#
#   experiments/lab/lab.sh snapshot
#       Copy the collections Processing reads into the disposable `lab-mongo` (database `lab`).
#   experiments/lab/lab.sh build --base-run <run-id> --version v3
#       Build documents of another version in the lab for the window of a base run (needs --allow-embed later).
#   experiments/lab/lab.sh import-transcripts
#       Add the transcript backfill (experiments/transcripts/output) to the lab as synthetic observations.
#   experiments/lab/lab.sh ocr --base-run <run-id> [--limit 20]
#       OCR the images of a few items (labeled ones first) in the lab through the Modal app trend-ocr.
#   experiments/lab/lab.sh run --base-run <run-id> --name <experiment> [--seeds 42,43] [--set key=value ...]
#       Replay SELECT_DOCUMENTS..MATCH_TOPICS in the lab, score every run against the labeled set,
#       and print the summary of all experiments under experiments/lab/runs/.
#   experiments/lab/lab.sh summary
#       Print the summary table again.
#
# The pipeline database is only read (snapshot). Results: experiments/lab/runs/<experiment>/.
set -euo pipefail

cd "$(git rev-parse --show-toplevel)"
LABELS=sets/topic-labels-20261105
OUT=experiments/lab/runs
LAB_URI=mongodb://lab-mongo:27017
compose=(docker compose --env-file deploy/.env --env-file deploy/.env.server -f deploy/compose.yaml -f deploy/compose.dev.yaml --profile processor --profile lab)

"${compose[@]}" up -d --wait lab-mongo >/dev/null
mkdir -p "$OUT"
processor=("${compose[@]}" run --rm --no-deps -e LAB_MONGODB_URI="$LAB_URI" -e PYTHONDONTWRITEBYTECODE=1
  -v "$PWD/$OUT:/output" -v "$PWD/experiments/ground-truth:/gt")

summary() {
  # The glob expands inside the container, where /output exists.
  "${processor[@]}" --entrypoint sh processor -c 'python /gt/summarize.py /output/*/reports' 
}

case "${1:-}" in
  snapshot)
    "${processor[@]}" processor lab snapshot
    ;;
  import-transcripts)
    "${processor[@]}" -v "$PWD/experiments/transcripts/output:/transcripts:ro" processor lab import-transcripts \
      --file /transcripts/dataset-with-transcripts-tiktok-headless-20261109/raw-posts.jsonl
    ;;
  ocr)
    shift
    "${processor[@]}" -e OCR_PROVIDER=modal processor lab ocr --items-file "/gt/$LABELS/sample.jsonl" "$@"
    ;;
  build)
    shift
    # OCR_PROVIDER only selects whose stored OCR results feed the `ocr` part; building never calls Modal.
    "${processor[@]}" -e OCR_PROVIDER=modal processor lab build "$@"
    ;;
  run)
    shift
    name=""
    args=("$@")
    for ((i = 0; i < ${#args[@]}; i++)); do
      if [[ "${args[i]}" == "--name" ]]; then name="${args[i + 1]:-}"; fi
    done
    [[ -n "$name" ]] || { echo "--name is required" >&2; exit 2; }
    "${processor[@]}" processor lab run --output /output "$@"
    "${processor[@]}" -w /gt --entrypoint python processor /gt/evaluate.py --mongodb-uri "$LAB_URI" --database lab \
      --runs-file "/output/$name/runs.jsonl" --labels "/gt/$LABELS" --output-dir "/output/$name/reports" >/dev/null
    summary
    ;;
  summary)
    summary
    ;;
  *)
    sed -n '2,18p' "$0" >&2
    exit 2
    ;;
esac
