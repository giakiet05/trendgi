"""Simulate source outages on the posts of a finished series and count what the volume rule of the trend steps reports.

Read-only. Runs inside the processor image:

    python simulate.py SERIES OUT_JSON
"""

from __future__ import annotations

import json
import os
import sys
from collections import defaultdict
from datetime import timedelta

from pymongo import MongoClient
from trend_processor.processing.trend_rules import Post, count_window, down_sources
from trend_processor.worker.schemas import TrendParameters

RATIOS = (0.1, 0.2, 0.3, 0.4, 0.5)
SILENT_HOURS = (6, 12, 18, 24)


def load_runs(db, series: str) -> list[tuple]:
    """Return `(evaluated_at, posts)` of every completed run of a series, oldest first."""

    record = db["backtest_series"].find_one({"name": series}, {"run_ids": 1})
    if record is None:
        raise SystemExit(f"no series named {series}")
    runs = {row["_id"]: row["evaluated_at"] for row in db["pipeline_runs"].find(
        {"_id": {"$in": record["run_ids"]}, "status": "COMPLETED"}, {"evaluated_at": 1})}
    posts = defaultdict(list)
    for row in db["run_documents"].find({"run_id": {"$in": list(runs)}}, {"run_id": 1, "source": 1, "published_at": 1}):
        posts[row["run_id"]].append(Post(row["source"], None, row["published_at"]))
    return sorted(((moment, posts[run]) for run, moment in runs.items()), key=lambda item: item[0])


def main() -> None:
    """Count alarms on the untouched posts and on posts with one source silenced for some hours."""

    series, out = sys.argv[1:3]
    db = MongoClient(os.environ["PROCESSOR_MONGODB_URI"], tz_aware=True)[os.environ["PROCESSOR_MONGODB_DATABASE"]]
    runs = load_runs(db, series)
    base = TrendParameters()
    # A run needs its whole baseline inside the data, otherwise the first days look like growth.
    first = runs[0][0] + timedelta(days=base.outage_baseline_days)
    runs = [run for run in runs if run[0] >= first]
    report = {"series": series, "runs": len(runs), "baseline_days": base.outage_baseline_days, "ratios": {}}
    for ratio in RATIOS:
        params = base.model_copy(update={"outage_max_volume_ratio": ratio})
        checked = alarms = 0
        by_source: dict[str, int] = defaultdict(int)
        caught = {hours: [0, 0] for hours in SILENT_HOURS}
        for moment, posts in runs:
            sources = sorted(count_window(posts, moment).sources)
            # Crawls are taken as recent, so only the volume rule can answer.
            alive = {source: moment for source in sources}
            quiet = down_sources(posts, alive, moment, params)
            checked += len(sources)
            alarms += len(quiet)
            for source in quiet:
                by_source[source] += 1
            for source in sources:
                if source in quiet:
                    continue
                for hours in SILENT_HOURS:
                    cut = moment - timedelta(hours=hours)
                    left = [post for post in posts if post.source != source or post.published_at <= cut]
                    caught[hours][0] += source in down_sources(left, alive, moment, params)
                    caught[hours][1] += 1
        report["ratios"][str(ratio)] = {"checked": checked, "alarms_without_outage": alarms, "alarms_by_source": dict(by_source),
                                        "caught": {str(hours): value for hours, value in caught.items()}}
    with open(out, "w") as handle:
        json.dump(report, handle, indent=2, sort_keys=True)
    print(json.dumps(report, indent=1, sort_keys=True))


if __name__ == "__main__":
    main()
