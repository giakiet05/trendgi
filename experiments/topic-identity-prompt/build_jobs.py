"""Build the input of run_writer.py for one half and one prompt.

Usage: python3 build_jobs.py <work dir> <dev|test> <old|new>. The work dir holds `set.json` and `running.json`.
"""

import collections
import json
import pathlib
import sys

from prompt import revise

TOPICS_PER_STORY = 3


def main():
    """Print the jobs: at most three topics of one story, earliest first."""

    work, split, version = pathlib.Path(sys.argv[1]), sys.argv[2], sys.argv[3]
    running = json.loads((work / "running.json").read_text())
    instructions = running["instructions"] if version == "old" else revise(running["instructions"])
    topics = [topic for topic in json.loads((work / "set.json").read_text())["topics"] if topic["split"] == split]
    seen, jobs = collections.Counter(), []
    for topic in sorted(topics, key=lambda row: (row["born"], row["id"])):
        seen[topic["family"]] += 1
        if seen[topic["family"]] <= TOPICS_PER_STORY:
            jobs.append({"key": topic["id"], "instructions": instructions, "input": topic["input"]})
    json.dump({"schema": running["schema"], "jobs": jobs}, sys.stdout, ensure_ascii=False)


main()
