"""Build the simulation input from read-only exports of the local MongoDB and Kafka.

Input directory: states.json, seeds.json, keywords.json, runs.json (mongosh EJSON exports) and
raw-<source>.jsonl (one `[external_id, published_at, collected_at, discovery]` array per Kafka event).
Every target's posts of the week before its first crawl become a repeating weekly pattern.
"""

import json
import sys
from collections import defaultdict
from datetime import datetime
from pathlib import Path
from statistics import median

WEEK = 7 * 24 * 3600
SINCE = datetime.fromisoformat("2026-12-24T10:00:00+00:00").timestamp()  # first queue batch on this stack
SEED_LIMIT = {"youtube": 100, "tiktok": 50, "threads": 50, "facebook": 50}


def seconds(value) -> float:
    """Return the Unix time of an ISO string or a mongosh `$date` value."""

    text = value["$date"] if isinstance(value, dict) else value
    return datetime.fromisoformat(text.replace("Z", "+00:00")).timestamp()


def pattern(times: list[tuple[float, float]], limit: int) -> dict:
    """Return publication times and the period after which they repeat.

    A first crawl that reached the item limit shows less than a week, so the visible span is the period.
    """

    first = min(collected for _, collected in times)
    seen = sorted(published for published, _ in times if first - WEEK < published <= first)
    if not seen:
        return {"posts": [], "period": WEEK}
    first_batch = [published for published, collected in times if collected < first + 1800]
    period = WEEK
    if len(first_batch) >= limit and min(first_batch) > first - WEEK:
        period = max(3600, first - min(first_batch))
        seen = [published for published in seen if published > first - period]
    return {"posts": [round(published) for published in seen], "period": round(period)}


def main(folder: Path) -> None:
    """Write simulation.json next to the exports."""

    states, seeds, keywords, runs = (json.loads((folder / f"{name}.json").read_text()) for name in ("states", "seeds", "keywords", "runs"))
    result = {}
    for source, limit in SEED_LIMIT.items():
        events: dict[tuple[str, str], dict[str, tuple[float, float]]] = defaultdict(dict)
        for line in (folder / f"raw-{source}.jsonl").read_text().splitlines():
            identity, published, collected, discovery, *_ = json.loads(line)
            if not published or not collected or seconds(collected) < SINCE:
                continue
            kind = "KEYWORD" if discovery.get("query") else "SEED"
            events[kind, discovery.get("query") or discovery["target"]].setdefault(identity, (seconds(published), seconds(collected)))
        targets = []
        crawled = {(state["kind"], state["key"]): state for state in states if state["source"] == source}
        active = [("SEED", item["target_key"], item) for item in seeds if item["source"] == source and item["is_active"]]
        active += [("KEYWORD", item["query"], item) for item in keywords if item["source"] == source and item["is_active"]]
        for kind, key, item in active:
            found = events.get((kind, key))
            targets.append({"kind": kind, "key": key, "created_at": round(seconds(item["created_at"])), "state": crawled.get((kind, key)),
                            **(pattern(list(found.values()), limit) if found else {"posts": [], "period": WEEK})})
        pace = [(seconds(run["finished_at"]) - seconds(run["started_at"])) / max(1, sum(item["state"] != "NOT_ATTEMPTED" for item in run["target_results"]))
                for run in runs if run["source"] == source and run["status"] == "COMPLETED" and run.get("queued") and run.get("finished_at")]
        result[source] = {"limit": limit, "seconds_per_target": round(median(pace), 1), "targets": targets}
        print(source, len(targets), "targets", sum(len(target["posts"]) for target in targets), "posts", result[source]["seconds_per_target"], "s/target")
    (folder / "simulation.json").write_text(json.dumps(result))


if __name__ == "__main__":
    main(Path(sys.argv[1]))
