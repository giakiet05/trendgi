"""Run the released and the new channel_signatures on the items of past runs and compare work and results.

Usage: replay_code.py old|new RUNS OUTPUT. The database must be a disposable copy: `new` creates the channel indexes.
`old` needs the released storage/observations.py as `old_observations` on PYTHONPATH.
"""

from __future__ import annotations

import json
import os
import resource
import sys
import time

from pymongo import DESCENDING, MongoClient, monitoring
from trend_processor.storage.mongo import ensure_indexes


class Traffic(monitoring.CommandListener):
    """Counts documents and bytes MongoDB returned for finds."""

    def __init__(self) -> None:
        """Start at zero."""

        self.rows = 0

    def started(self, event: monitoring.CommandStartedEvent) -> None:
        """Ignore starts."""

    def failed(self, event: monitoring.CommandFailedEvent) -> None:
        """Ignore failures; the driver raises them."""

    def succeeded(self, event: monitoring.CommandSucceededEvent) -> None:
        """Add the returned batch."""

        cursor = event.reply.get("cursor") or {}
        self.rows += len(cursor.get("firstBatch") or cursor.get("nextBatch") or ())


def main() -> None:
    """Replay the last runs with one version of the code."""

    version, runs, output = sys.argv[1], int(sys.argv[2]), sys.argv[3]
    traffic = Traffic()
    db = MongoClient(os.environ["MONGO"], tz_aware=True, event_listeners=[traffic])["trend_detection_prod"]
    observations = db["item_observations"]
    if version == "new":
        started = time.monotonic()
        ensure_indexes(db)
        print(f"indexes ready in {time.monotonic() - started:.0f}s", flush=True)
        from trend_processor.storage.observations import channel_signatures
    else:
        from old_observations import channel_signatures
    newest = observations.aggregate([{"$sort": {"ingest_run_id": DESCENDING}}, {"$group": {"_id": "$ingest_run_id"}},
                                     {"$sort": {"_id": DESCENDING}}, {"$limit": runs}], allowDiskUse=True)
    results = {}
    for run_id in [row["_id"] for row in newest]:
        items = observations.distinct("content_item_id", {"ingest_run_id": run_id})
        traffic.rows, started = 0, time.monotonic()
        found = channel_signatures(observations, items, 500) if version == "new" else channel_signatures(observations, items)
        results[run_id] = {"items": len(items), "rows": traffic.rows, "seconds": round(time.monotonic() - started, 1),
                           "signatures": {key: sorted(tags) for key, tags in found.items()}}
        print(run_id, len(items), traffic.rows, results[run_id]["seconds"], len(found), flush=True)
    print("peak MiB", resource.getrusage(resource.RUSAGE_SELF).ru_maxrss // 1024)
    with open(output, "w", encoding="utf-8") as file:
        json.dump(results, file, ensure_ascii=False)


if __name__ == "__main__":
    main()
