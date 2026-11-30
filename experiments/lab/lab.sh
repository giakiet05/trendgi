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
#       and print the summary of all experiments under experiments/lab/runs/. With a trend label set
#       (LABELS=sets/trend-labels-20261127) the runs are scored as one series by evaluate_trends.py into
#       experiments/lab/runs/<experiment>/trend-report.json instead.
#   experiments/lab/lab.sh trends --series <name> [--trend-namespace <namespace>]
#       Score a pipeline backtest series of the deploy database (read only) against the trend label set
#       (default LABELS=sets/trend-labels-20261127) into experiments/ground-truth/<labels>/reports/<name>.json.
#   experiments/lab/lab.sh summary
#       Print the summary table again.
#   experiments/lab/lab.sh detect --name <report> [--grid full|production] [--runs-file <runs.jsonl>]
#       Score trend detectors on the detect-series-v3 backtest into experiments/trend-detection/reports/<report>/
#       {full,first-half,second-half}. Runs the working tree's processor code mounted over the image's package,
#       so Python-only changes need no image rebuild. --grid production scores only the production setting.
#   experiments/lab/lab.sh rematch --name <report> [--runs-file <runs.jsonl> | --pipeline-series <name>] [--thresholds 0.75]
#       [--min-overlaps 0.1,0.3] [--join-overlaps none,0.5] [--supersede-shares none,0.5] [--anchors none,0.3]
#       [--join-cos none,0.5] [--join-union yes,no] [--sticky none,0.5] [--sticky-outliers yes,no] [--guards none,20:0.2] [--owners id,recent] [--stored]
#       Replay only MATCH_TOPICS over a finished series' stored clusters (seconds, no LLM, nothing written to
#       MongoDB) into experiments/trend-detection/reports/<report>/: continuity, matching, topic count, drift and
#       detected topics per setting. --pipeline-series reads a pipeline backtest series (read only). --sticky replays
#       sticky topic membership (plan v0.7 section 3.9) instead of cluster matching.
#   experiments/lab/lab.sh drift --name <report> --pipeline-series <name> [--min-cos 0.5,0.6] [--confirm 1,2]
#       Measure a backtest series' stored trends against the story they opened on and replay TOPIC_DRIFTED closing
#       rules (plan v0.7 section 3.11 step 3) into experiments/trend-detection/reports/<report>/; read only.
#   experiments/lab/lab.sh view --series <name> [--trend-namespace <namespace>]
#       Render one series' topics and trends into experiments/lab/runs/<name>/view.html (view-<namespace>.html for
#       the trends of a `lab evaluate --set topic_namespace=...`); read-only, open it in a browser.
#   experiments/lab/lab.sh waves --report <report> [--runs-file <runs.jsonl>]
#       Propose lifecycle waves of the benchmark events into experiments/trend-detection/reports/<report>/waves.json.
#   experiments/lab/lab.sh lifecycle --report <report> [--runs-file <runs.jsonl>] [--split-at <time>]
#       [--replay [--set key=value ...] [--grid]]
#       Score a series' stored trend lifecycles (or, with --replay, lifecycle v2 replayed in memory) against the
#       waves in events.json into reports/<report>/.
#
# LABELS (relative to experiments/ground-truth) selects the labeled set; a set with expectations.json is a
# trend label set and is scored by evaluate_trends.py, any other set by evaluate.py.
# The pipeline database is only read (snapshot). Results: experiments/lab/runs/<experiment>/.
set -euo pipefail

cd "$(git rev-parse --show-toplevel)"
LABELS="${LABELS:-sets/trend-labels-20261127}"
OUT=experiments/lab/runs
LAB_URI=mongodb://lab-mongo:27017
compose=(docker compose -f deploy/compose.yaml -f deploy/compose.override.yaml -f deploy/compose.dev.yaml --profile processor --profile lab)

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
    if [[ -f "experiments/ground-truth/$LABELS/expectations.json" ]]; then
      "${processor[@]}" -w /gt --entrypoint python processor /gt/evaluate_trends.py --mongodb-uri "$LAB_URI" --database lab \
        --runs-file "/output/$name/runs.jsonl" --labels "/gt/$LABELS" --output "/output/$name/trend-report.json"
    else
      "${processor[@]}" -w /gt --entrypoint python processor /gt/evaluate.py --mongodb-uri "$LAB_URI" --database lab \
        --runs-file "/output/$name/runs.jsonl" --labels "/gt/$LABELS" --output-dir "/output/$name/reports" >/dev/null
      summary
    fi
    ;;
  trends)
    shift
    series="" extra=()
    [[ "$LABELS" != sets/topic-labels-20261105 ]] || LABELS=sets/trend-labels-20261127
    while [[ $# -gt 0 ]]; do
      case "$1" in
        --series) series="$2"; shift 2 ;;
        --trend-namespace) extra+=("$1" "$2"); shift 2 ;;
        *) echo "unknown trends option: $1" >&2; exit 2 ;;
      esac
    done
    [[ -n "$series" ]] || { echo "--series is required" >&2; exit 2; }
    # PROCESSOR_MONGODB_URI/DATABASE come from the processor service environment; nothing is written to MongoDB.
    "${processor[@]}" -w /gt --entrypoint sh processor -c \
      'exec python /gt/evaluate_trends.py --mongodb-uri "$PROCESSOR_MONGODB_URI" --database "$PROCESSOR_MONGODB_DATABASE" "$@"' \
      evaluate_trends --labels "/gt/$LABELS" --series "$series" "${extra[@]}"
    ;;
  summary)
    summary
    ;;
  detect)
    shift
    report="" grid="full" runs="detect-series-v3/runs.jsonl"
    while [[ $# -gt 0 ]]; do
      case "$1" in
        --name) report="$2"; shift 2 ;;
        --grid) grid="$2"; shift 2 ;;
        --runs-file) runs="$2"; shift 2 ;;
        *) echo "unknown detect option: $1" >&2; exit 2 ;;
      esac
    done
    [[ -n "$report" ]] || { echo "--name is required" >&2; exit 2; }
    # The image's installed package is shadowed by the working tree, read-only.
    "${processor[@]}" -v "$PWD/apps/processor/src/trend_processor:/usr/local/lib/python3.14/site-packages/trend_processor:ro" \
      -v "$PWD/experiments/trend-detection:/td" processor lab detect --runs-file "/output/$runs" --events /td/events.json \
      --output "/td/reports/$report" --grid "$grid" --split-at 2026-10-28T00:00:00+07:00
    ;;
  rematch)
    shift
    report="" source=(--runs-file "/output/detect-series-v3/runs.jsonl") extra=()
    while [[ $# -gt 0 ]]; do
      case "$1" in
        --name) report="$2"; shift 2 ;;
        --runs-file) source=(--runs-file "/output/$2"); shift 2 ;;
        --pipeline-series) source=(--pipeline-series "$2"); shift 2 ;;
        --thresholds | --min-overlaps | --join-overlaps | --supersede-shares | --anchors | --join-cos | --join-union | --sticky | --sticky-outliers | --guards | --owners) extra+=("$1" "$2"); shift 2 ;;
        --stored) extra+=("$1"); shift ;;
        *) echo "unknown rematch option: $1" >&2; exit 2 ;;
      esac
    done
    [[ -n "$report" ]] || { echo "--name is required" >&2; exit 2; }
    "${processor[@]}" -v "$PWD/apps/processor/src/trend_processor:/usr/local/lib/python3.14/site-packages/trend_processor:ro" \
      -v "$PWD/experiments/trend-detection:/td" processor lab rematch "${source[@]}" --events /td/events.json \
      --output "/td/reports/$report" "${extra[@]}"
    ;;
  drift)
    shift
    report="" series="" extra=()
    while [[ $# -gt 0 ]]; do
      case "$1" in
        --name) report="$2"; shift 2 ;;
        --pipeline-series) series="$2"; shift 2 ;;
        --min-cos | --confirm) extra+=("$1" "$2"); shift 2 ;;
        *) echo "unknown drift option: $1" >&2; exit 2 ;;
      esac
    done
    [[ -n "$report" && -n "$series" ]] || { echo "--name and --pipeline-series are required" >&2; exit 2; }
    "${processor[@]}" -v "$PWD/apps/processor/src/trend_processor:/usr/local/lib/python3.14/site-packages/trend_processor:ro" \
      -v "$PWD/experiments/trend-detection:/td" processor lab drift --pipeline-series "$series" --labels /td/drift-labels.json \
      --output "/td/reports/$report" "${extra[@]}"
    ;;
  view)
    shift
    series="" page="view.html" extra=()
    while [[ $# -gt 0 ]]; do
      case "$1" in
        --series) series="$2"; shift 2 ;;
        --trend-namespace) extra+=("$1" "$2"); page="view-$2.html"; shift 2 ;;
        *) echo "unknown view option: $1" >&2; exit 2 ;;
      esac
    done
    [[ -n "$series" ]] || { echo "--series is required" >&2; exit 2; }
    "${processor[@]}" -v "$PWD/apps/processor/src/trend_processor:/usr/local/lib/python3.14/site-packages/trend_processor:ro" \
      processor lab view --runs-file "/output/$series/runs.jsonl" --output "/output/$series/$page" "${extra[@]}"
    echo "open: $PWD/$OUT/$series/$page" >&2
    ;;
  waves | lifecycle)
    command="$1"
    shift
    report="" runs="detect-series-v4-shared-o20/runs.jsonl" extra=()
    while [[ $# -gt 0 ]]; do
      case "$1" in
        --report) report="$2"; shift 2 ;;
        --runs-file) runs="$2"; shift 2 ;;
        --replay | --grid) extra+=("$1"); shift ;;
        --set | --split-at | --trend-namespace) extra+=("$1" "$2"); shift 2 ;;
        *) echo "unknown $command option: $1" >&2; exit 2 ;;
      esac
    done
    [[ -n "$report" ]] || { echo "--report is required" >&2; exit 2; }
    "${processor[@]}" -v "$PWD/apps/processor/src/trend_processor:/usr/local/lib/python3.14/site-packages/trend_processor:ro" \
      -v "$PWD/experiments/trend-detection:/td" processor lab "$command" --runs-file "/output/$runs" --events /td/events.json \
      --output "/td/reports/$report" "${extra[@]}"
    ;;
  *)
    sed -n '2,44p' "$0" >&2
    exit 2
    ;;
esac
