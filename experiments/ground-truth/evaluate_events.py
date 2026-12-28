"""Score a prod backtest series against `sets/benchmark-prod-v1`, or pick that set's posts again.

Only reads MongoDB. Runs inside the processor container:

    python evaluate_events.py --set sets/benchmark-prod-v1 pick                 # writes posts.json
    python evaluate_events.py --set sets/benchmark-prod-v1 score <series> ...   # writes reports/<series>.json

The database comes from `PROCESSOR_MONGODB_URI` and `--database`.
"""

from __future__ import annotations

import argparse
import json
import logging
import os
import sys
import unicodedata
from collections import Counter, defaultdict
from collections.abc import Mapping
from datetime import timedelta
from pathlib import Path

from pymongo import MongoClient

from event_scoring import SeriesTopic, pick_event_posts, score_events, validate_events

logger = logging.getLogger(__name__)
OPENING = 300
BATCH = 5000


def series_runs(db, series: str) -> list[str]:
    """Return the run IDs of a backtest series.

    Raises:
        ValueError: The series does not exist.
    """

    document = db.backtest_series.find_one({"name": series}, {"run_ids": 1})
    if document is None:
        raise ValueError(f"backtest series {series} not found")
    return list(document["run_ids"])


def topic_posts(db, series: str) -> dict[str, set[str]]:
    """Return the content items each topic of a series held in any run."""

    posts: dict[str, set[str]] = defaultdict(set)
    for row in db.run_documents.find({"run_id": {"$in": series_runs(db, series)}, "topic_id": {"$ne": None}}, {"topic_id": 1, "content_item_id": 1}):
        posts[row["topic_id"]].add(row["content_item_id"])
    return posts


def load_topics(db, series: str) -> list[SeriesTopic]:
    """Read every topic of a series with its posts, facets and trends."""

    posts = topic_posts(db, series)
    trends = Counter(row["topic_id"] for row in db.trends.find({"namespace": series}, {"topic_id": 1}))
    rows = list(db.topics.find({"namespace": series}, {"name": 1, "removed": 1, "facets": 1}))
    # A series that never stored facets ran without the feature, which is not the same as a topic without parts.
    has_facets = any(row.get("facets") for row in rows)
    return [SeriesTopic(row["_id"], row.get("name") or "", bool(row.get("removed")), frozenset(posts.get(row["_id"], ())),
                        tuple(facet["name"] for facet in row.get("facets") or ()) if has_facets else None, trends[row["_id"]]) for row in rows]


def load_openings(db, series: list[str]) -> tuple[dict[str, str], dict[str, str]]:
    """Read the opening text and the Vietnam-time publication day of every kept post of the series.

    Returns:
        Opening per content item, and ISO day per content item.
    """

    runs = [run for name in series for run in series_runs(db, name)]
    item_of, days = {}, {}
    for row in db.run_documents.find({"run_id": {"$in": runs}, "excluded_reason": None}, {"document_id": 1, "content_item_id": 1, "published_at": 1}):
        item_of[row["document_id"]] = row["content_item_id"]
        days[row["content_item_id"]] = (row["published_at"] + timedelta(hours=7)).date().isoformat()
    openings, ids = {}, sorted(item_of)
    for start in range(0, len(ids), BATCH):
        for row in db.item_documents.find({"_id": {"$in": ids[start:start + BATCH]}}, {"analysis_text": 1}):
            openings[item_of[row["_id"]]] = unicodedata.normalize("NFC", " ".join(row["analysis_text"].split()))[:OPENING]
    return openings, days


def active_days(posts: list[str], days: Mapping[str, str]) -> list[str]:
    """Return the first and last day with at least a tenth of the event's busiest day, and at least 3 posts."""

    counts = Counter(days[post] for post in posts)
    busy = sorted(day for day, count in counts.items() if count >= max(3, max(counts.values()) / 10))
    return [busy[0], busy[-1]] if busy else []


def pick(db, folder: Path, document: dict) -> None:
    """Pick the posts of every event and write `posts.json`.

    Args:
        db: Lab database.
        folder: Benchmark folder.
        document: Valid `events.json`.
    """

    series = document["meta"]["series"]
    openings, days = load_openings(db, series)
    topics = {name: {topic: frozenset(posts) for topic, posts in topic_posts(db, name).items()} for name in series}
    chosen = pick_event_posts(document["events"], topics, openings, document["meta"]["min_posts"])
    dropped = sorted(set(document["events"]) - set(chosen))
    out = {"events": {key: {"active": active_days(posts, days), "content_item_ids": posts} for key, posts in chosen.items()}, "too_few_posts": dropped}
    (folder / "posts.json").write_text(json.dumps(out, ensure_ascii=False, indent=0) + "\n", encoding="utf-8")
    logger.info("%d events, %d posts, too few posts: %s", len(chosen), sum(map(len, chosen.values())), dropped)


def format_report(name: str, report: Mapping) -> str:
    """Render a report as text: totals first, then the events that did not end with one topic, then the merges."""

    lines = [f"== {name}"]
    for scope in ("all", "large"):
        lines.append(f"{scope}: " + ", ".join(f"{key}={value}" for key, value in report[scope].items()))
    due = report["due_trends"]
    lines.append(f"due trends: {due['opened']}/{due['events']}, needs {due['min_share']:.0%}, met={due['met']}, not opened: {due['not_opened']}")
    lines.append(f"forbidden pairs merged={report['forbidden_pairs_merged']}  mixed topics={len(report['mixed_topics'])}  live topics outside the list={report['live_topics_outside_list']}")
    lines += [f"  {row['event']}: {row['state']} live={row['live_topics']} created={row['topics_created']} trends={row['trend_topics']} posts={row['posts']}"
              for row in report["events"] if row["state"] != "one"]
    lines += [f"  merged {merge['events']} forbidden={merge['forbidden_pairs']} removed={merge['removed']} | {merge['name']}" for merge in report["merged_events"]]
    return "\n".join(lines)


def main(argv: list[str] | None = None) -> int:
    """Pick the posts of the set or score series against it.

    Args:
        argv: Command-line arguments; defaults to `sys.argv[1:]`.

    Returns:
        Process exit code.
    """

    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--set", dest="folder", required=True, type=Path)
    parser.add_argument("--database", default="trend_overhaul")
    parser.add_argument("command", choices=("pick", "score"))
    parser.add_argument("series", nargs="*")
    args = parser.parse_args(argv)
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s %(message)s")
    document = json.loads((args.folder / "events.json").read_text(encoding="utf-8"))
    validate_events(document)
    with MongoClient(os.environ["PROCESSOR_MONGODB_URI"], serverSelectionTimeoutMS=10000) as client:
        db = client[args.database]
        if args.command == "pick":
            pick(db, args.folder, document)
            return 0
        stored = json.loads((args.folder / "posts.json").read_text(encoding="utf-8"))["events"]
        event_posts = {key: entry["content_item_ids"] for key, entry in stored.items()}
        for name in args.series:
            report = {"series": name, "set": args.folder.name, **score_events(document, event_posts, load_topics(db, name))}
            (args.folder / "reports").mkdir(exist_ok=True)
            (args.folder / "reports" / f"{name}.json").write_text(json.dumps(report, ensure_ascii=False, indent=1) + "\n", encoding="utf-8")
            print(format_report(name, report))
    return 0


if __name__ == "__main__":
    sys.exit(main())
