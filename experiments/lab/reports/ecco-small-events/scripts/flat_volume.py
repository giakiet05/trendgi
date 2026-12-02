"""Make the lab corpus flat in daily volume (live-like) by flagging sampled-out documents, and undo it.

Live scraping yields a roughly constant background of posts per day, with events adding on top, while the 66k
backtest corpus ramps from about 450 to 5,700 posts a day because it was collected around 03-04/11. Every
document labeled with a trend is kept; on each Vietnam-time day the other (background) documents are capped at
`--cap` by a deterministic hash sample, so event days still carry their event volume on top of a flat background.
The dropped documents get `flags.bot_author = true`, which SELECT_DOCUMENTS already excludes. Only the lab
database is touched. The flagged IDs and their previous flag value are saved so `--undo` restores the lab exactly.

    python flat_volume.py apply --cap 900 --labels /gt/sets/trend-labels-20261127/labels.jsonl --state /s/flat-state.json
    python flat_volume.py undo --state /s/flat-state.json
"""

from __future__ import annotations

import argparse
import hashlib
import json
import os
import sys
from collections import Counter, defaultdict
from datetime import datetime, timedelta, timezone

from pymongo import MongoClient, UpdateOne

EXCLUDING = ("empty_text", "short_text", "bot_author", "reply", "low_content")
FLAG = "bot_author"
VN = timedelta(hours=7)
FIRST_DAY, LAST_DAY = "2026-10-13", "2026-11-04"


def keep_score(item_id: str) -> float:
    """Deterministic uniform score in [0, 1) from the content item ID."""

    return int(hashlib.sha256(item_id.encode()).hexdigest()[:12], 16) / 16**12


def plan(rows: list[dict], trend_items: set[str], cap: int) -> tuple[list[str], dict[str, dict[str, int]]]:
    """Pick the documents to flag so every day keeps at most about `cap` background documents; trend-labeled ones stay.

    Args:
        rows: Eligible documents with `_id`, `content_item_id`, `day`.
        trend_items: Content item IDs labeled with a trend (not noise).
        cap: Target background (not trend-labeled) documents per day.

    Returns:
        Document IDs to flag and per-day counts (`before`, `trend`, `after`).
    """

    by_day: dict[str, list[dict]] = defaultdict(list)
    for row in rows:
        by_day[row["day"]].append(row)
    flagged: list[str] = []
    stats: dict[str, dict[str, int]] = {}
    for day, docs in sorted(by_day.items()):
        trend = [d for d in docs if d["content_item_id"] in trend_items]
        rest = [d for d in docs if d["content_item_id"] not in trend_items]
        if len(rest) > cap:
            share = cap / len(rest)
            drop = [d["_id"] for d in rest if keep_score(d["content_item_id"]) >= share]
        else:
            drop = []
        flagged.extend(drop)
        stats[day] = {"before": len(docs), "trend": len(trend), "after": len(docs) - len(drop)}
    return flagged, stats


def main(argv: list[str] | None = None) -> int:
    """Apply or undo the flat-volume sample on the lab database."""

    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("action", choices=("apply", "undo"))
    parser.add_argument("--state", required=True, help="JSON file holding flagged IDs and previous values")
    parser.add_argument("--cap", type=int, default=900, help="background documents kept per day")
    parser.add_argument("--labels")
    args = parser.parse_args(argv)
    db = MongoClient(os.environ["LAB_MONGODB_URI"])["lab"]
    docs = db["item_documents"]
    if args.action == "undo":
        state = json.load(open(args.state))
        ops = [UpdateOne({"_id": doc_id}, {"$set": {f"flags.{FLAG}": previous}}) for doc_id, previous in state["previous"].items()]
        for start in range(0, len(ops), 5000):
            docs.bulk_write(ops[start:start + 5000], ordered=False)
        print(json.dumps({"restored": len(ops)}))
        return 0
    if os.path.exists(args.state):
        print("state file exists: undo first", file=sys.stderr)
        return 1
    trend_items = set()
    for line in open(args.labels):
        row = json.loads(line)
        if row["label"] != "noise":
            trend_items.add(row["content_item_id"])
    start = datetime.fromisoformat(FIRST_DAY).replace(tzinfo=timezone.utc) - VN
    end = datetime.fromisoformat(LAST_DAY).replace(tzinfo=timezone.utc) - VN + timedelta(days=1)
    query = {"preprocessing_version": "v3", "published_at": {"$gte": start, "$lt": end},
             **{f"flags.{name}": {"$ne": True} for name in EXCLUDING}}
    rows = []
    for row in docs.find(query, {"content_item_id": 1, "published_at": 1, f"flags.{FLAG}": 1}):
        published = row["published_at"].replace(tzinfo=timezone.utc)
        rows.append({"_id": row["_id"], "content_item_id": row["content_item_id"], "day": (published + VN).strftime("%Y-%m-%d"),
                     "previous": (row.get("flags") or {}).get(FLAG)})
    flagged, stats = plan(rows, trend_items, args.cap)
    previous = {row["_id"]: row["previous"] for row in rows if row["_id"] in set(flagged)}
    json.dump({"cap": args.cap, "flag": FLAG, "previous": previous, "stats": stats}, open(args.state, "w"))
    ops = [UpdateOne({"_id": doc_id}, {"$set": {f"flags.{FLAG}": True}}) for doc_id in flagged]
    for start_index in range(0, len(ops), 5000):
        docs.bulk_write(ops[start_index:start_index + 5000], ordered=False)
    print(json.dumps({"flagged": len(flagged), "stats": stats}))
    return 0


if __name__ == "__main__":
    sys.exit(main())
