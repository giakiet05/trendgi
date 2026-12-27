"""Replay a `raw-news` dump through the real ArticleLedger and count what each run would have published.

Usage (inside the News scraper image): python replay_ledger.py <raw-news.jsonl> [max_age_hours]
The dump holds one slim row per Kafka message, in offset order:
[collected_at, external_id, published_at, feed_url, title, text, ...].
"""

import json
import sys
from datetime import datetime, timedelta
from pathlib import Path
from tempfile import TemporaryDirectory

from news_scraper.ledger import ArticleLedger

RUN_GAP = timedelta(minutes=5)


def load_runs(path: Path) -> list[list[dict]]:
    """Split the dump into runs wherever collection pauses for more than `RUN_GAP`."""

    runs: list[list[dict]] = []
    last = None
    with path.open(encoding="utf-8") as lines:
        for line in lines:
            collected_at, identity, published_at, _feed, title, text, *_ = json.loads(line)
            at = datetime.fromisoformat(collected_at)
            if last is None or abs(at - last) > RUN_GAP:
                runs.append([])
            runs[-1].append({"at": at, "external_id": identity, "published_at": published_at, "content": {"title": title, "text": text}})
            last = at
    return runs


def main() -> None:
    """Print sent and would-send counts per run, reopening the file every run like a restarted container."""

    runs = load_runs(Path(sys.argv[1]))
    window = int(sys.argv[2]) if len(sys.argv) > 2 else 48
    known: set[str] = set()
    totals = {"sent": 0, "new": 0, "edited": 0, "again": 0}
    print("run,started_at,sent,new,edited,again,ledger_entries,ledger_bytes")
    with TemporaryDirectory() as directory:
        path = Path(directory) / "article-ledger.json"
        for number, events in enumerate(runs):
            now, ledger = events[0]["at"], ArticleLedger(path)
            counts = {"sent": len(events), "new": 0, "edited": 0, "again": 0}
            for event in events:
                if not ledger.is_published(event):
                    identity = event["external_id"]
                    kind = "edited" if identity in ledger._loaded() else "again" if identity in known else "new"
                    counts[kind] += 1
                    known.add(identity)
                ledger.record([event], now, aged_by_publication=True)
            ledger.save(now, window)
            entries = len(json.loads(path.read_text(encoding="utf-8")))
            print(number, now.isoformat(), *counts.values(), entries, path.stat().st_size, sep=",")
            for key, value in counts.items():
                totals[key] += value
    print("total", "", *totals.values(), "", "", sep=",")


if __name__ == "__main__":
    main()
