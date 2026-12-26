"""Print the text of every document named on stdin. Read-only on MongoDB; runs inside the processor container.

Reads one JSON list of document IDs and prints `{document_id: analysis_text}`. The output holds crawled posts, so it must
stay outside the repository.
"""

import json
import sys

from pymongo import MongoClient

from trend_processor.config import Settings

DATABASE = "trend_overhaul"


def main():
    """Print the texts."""

    wanted = json.loads(sys.stdin.readline())
    db = MongoClient(Settings.from_env().mongo.uri)[DATABASE]
    json.dump({row["_id"]: row.get("analysis_text") or "" for row in db.item_documents.find({"_id": {"$in": wanted}}, {"analysis_text": 1})},
              sys.stdout, ensure_ascii=False)


main()
