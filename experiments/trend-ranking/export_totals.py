"""Print the posts of every topic at every run of one series as JSON. Reads topic_observations only.

Usage: docker exec -i overhaul-processor-1 python - v0924-prod < export_totals.py > /tmp/totals.json
"""
import json
import os
import sys

from pymongo import MongoClient


def main() -> None:
    """Write {run id: {topic id: [posts in 7 days, posts in 24 hours, posts in the 24 hours before]}}."""
    database = MongoClient(os.environ["PROCESSOR_MONGODB_URI"])[os.environ["PROCESSOR_MONGODB_DATABASE"]]
    totals: dict[str, dict[str, list[int]]] = {}
    fields = {"run_id": 1, "topic_id": 1, "posts": 1, "posts_24h": 1, "previous_posts_24h": 1}
    for row in database["topic_observations"].find({"namespace": sys.argv[1]}, fields):
        totals.setdefault(row["run_id"], {})[row["topic_id"]] = [row["posts"], row["posts_24h"], row["previous_posts_24h"]]
    json.dump(totals, sys.stdout)


if __name__ == "__main__":
    main()
