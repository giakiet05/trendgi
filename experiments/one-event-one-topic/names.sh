#!/bin/sh
# Name topics with the prompt in the source tree. Usage, in apps/processor: names.sh <work dir> <set.json> <dev|test|all> <label>
X=../../experiments
uv run --frozen python $X/one-event-one-topic/names_jobs.py "$2" "$3" > "$1/jobs-$4.json"
docker exec -i overhaul-processor-1 python -c "$(cat $X/topic-identity-prompt/run_writer.py)" < "$1/jobs-$4.json" > "$1/ans-$4.jsonl"
