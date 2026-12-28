"""Build the input of topic-identity-prompt/run_writer.py from the writer prompt in the source tree.

Usage, in apps/processor: uv run python ../../experiments/one-event-one-topic/names_jobs.py <set.json> <dev|test|all> > jobs.json
"""

import json
import sys

from trend_processor.processing.topic_writer import FIRST_INSTRUCTIONS, TopicBirth


def main() -> None:
    """Print one job per topic of the chosen half."""

    from openai.lib._pydantic import to_strict_json_schema

    path, split = sys.argv[1:]
    topics = [topic for topic in json.load(open(path))["topics"] if split in ("all", topic["split"])]
    jobs = [{"key": topic["id"], "instructions": FIRST_INSTRUCTIONS, "input": topic["input"]} for topic in sorted(topics, key=lambda row: (row["born"], row["id"]))]
    json.dump({"schema": to_strict_json_schema(TopicBirth), "jobs": jobs}, sys.stdout, ensure_ascii=False)


main()
