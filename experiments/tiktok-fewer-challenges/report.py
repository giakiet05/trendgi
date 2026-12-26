"""Compare TikTok crawl settings over time ranges: challenges, new posts, engagement counts and failures.

Reads the local stack only and changes nothing: run logs from MongoDB (the same events as the container log,
but kept 14 days and across deployments) and raw-tiktok from Kafka by offset, without a consumer group.

Usage, one --range per setting; a missing end means now:
    python report.py --range baseline=2026-12-26T02:27:05Z,2026-12-26T04:30:00Z --range delay-10s=2026-12-26T04:30:00Z
"""

from __future__ import annotations

import argparse
import json
import subprocess
from collections import Counter
from collections.abc import Iterable
from dataclasses import dataclass, field
from datetime import datetime, timezone

MONGO, KAFKA, TOPIC = "deploy-mongodb-1", "deploy-kafka-1", "raw-tiktok"
ENGAGEMENT = ("views", "likes", "comments", "shares")
# The container's own credentials are used inside the container and never printed.
MONGOSH = ('mongosh --quiet -u "$MONGO_INITDB_ROOT_USERNAME" -p "$MONGO_INITDB_ROOT_PASSWORD" '
           '--authenticationDatabase admin trend_detection --eval "$QUERY"')
# Runs that started up to 6 hours earlier (longer than any poll timeout) can still log inside the range.
QUERY = """
const since = new Date(%s), until = new Date(%s);
const runs = db.scraper_runs.find({source: "tiktok", requested_at: {$gte: new Date(since - 6 * 3600e3), $lt: until}},
                                  {started_at: 1, finished_at: 1}).toArray();
const wanted = ["target_completed", "target_failed", "challenge_detected", "crawl_paused", "rate_limit_absorbed"];
db.run_logs.find({run_id: {$in: runs.map(run => run._id)}, message: {$in: wanted}, at: {$gte: since, $lt: until}}).sort({_id: 1})
  .forEach(log => print(JSON.stringify({run: log.run_id, at: log.at.getTime() / 1000, event: log.message,
                                        target: log.fields.target_id, code: log.fields.error_code})));
runs.filter(run => run.started_at).forEach(run => print(JSON.stringify(
  {run: run._id, start: run.started_at.getTime() / 1000, end: run.finished_at ? run.finished_at.getTime() / 1000 : null})));
"""


@dataclass
class Summary:
    """Hold the totals of one range; `row` turns them into comparable rates."""

    hours: float
    crawl_hours: float = 0
    targets: int = 0
    failed: int = 0
    challenges: int = 0
    posts: int = 0
    new_posts: int = 0
    with_engagement: int = 0
    failures: Counter = field(default_factory=Counter)
    pauses: Counter = field(default_factory=Counter)
    absorbed: Counter = field(default_factory=Counter)

    def row(self) -> dict[str, str]:
        """Return labelled values; a rate without a base is shown as "-"."""

        def rate(value: float, base: float, digits: int = 1) -> str:
            """Format value / base, or "-" for an empty base."""

            return f"{value / base:.{digits}f}" if base else "-"

        def codes(counts: Counter) -> str:
            """List codes with their counts, the most frequent first."""

            return ", ".join(f"{code} {count}" for code, count in counts.most_common()) or "0"

        return {
            "Hours (crawling)": f"{self.hours:.2f} ({self.crawl_hours:.2f})",
            "Targets": str(self.targets),
            "Challenges": str(self.challenges),
            "Challenges per 100 targets": rate(100 * self.challenges, self.targets),
            "Targets per hour": rate(self.targets, self.hours),
            "Posts sent": str(self.posts),
            "New posts": str(self.new_posts),
            "New posts per hour": rate(self.new_posts, self.hours),
            "New posts per crawling hour": rate(self.new_posts, self.crawl_hours),
            "Posts with all engagement counts": rate(100 * self.with_engagement, self.posts) + "%",
            "Targets that ended failed": str(self.failed),
            "Failed attempts by code": codes(self.failures),
            "Rate-limit pauses": str(self.pauses["RATE_LIMITED"]),
            "Targets completed despite a 429": codes(self.absorbed),
            "Long rests after unverified targets": str(self.pauses["SEARCH_RESULTS_UNVERIFIED"]),
        }


def seconds(value: str) -> float:
    """Convert an ISO timestamp with an offset or Z to epoch seconds."""

    parsed = datetime.fromisoformat(value.replace("Z", "+00:00"))
    if parsed.tzinfo is None:
        raise ValueError(f"timestamp needs a time zone: {value}")
    return parsed.timestamp()


def summarize(records: Iterable[dict], posts: Iterable[dict], since: float, until: float) -> Summary:
    """Count one range.

    Args:
        records: Log events (run, at, event, target, code) in order, and runs (run, start, end).
        posts: Every retained post in order: at, id, full (all engagement counts known).
        since: Start of the range in epoch seconds, inclusive.
        until: End of the range, exclusive.
    Returns:
        Totals. A target that was retried counts once, with its last outcome. A post is new when its id was
        not in the topic before; posts sent before the topic's retention look new again.
    """

    summary = Summary((until - since) / 3600)
    outcomes: dict[tuple[str, str], bool] = {}
    for record in records:
        if "start" in record:
            overlap = min(record["end"] or until, until) - max(record["start"], since)
            summary.crawl_hours += max(0, overlap) / 3600
            continue
        if not since <= record["at"] < until:
            continue
        event, code = record["event"], record.get("code") or "UNKNOWN"
        if event == "challenge_detected":
            summary.challenges += 1
        elif event == "rate_limit_absorbed":
            summary.absorbed[code] += 1
        elif event == "crawl_paused":
            summary.pauses[code] += 1
        elif event in ("target_completed", "target_failed"):
            outcomes[record["run"], record["target"]] = event == "target_completed"
            if event == "target_failed":
                summary.failures[code] += 1
    summary.targets, summary.failed = len(outcomes), sum(not completed for completed in outcomes.values())
    known: set[str] = set()
    for post in posts:
        if since <= post["at"] < until:
            summary.posts += 1
            summary.new_posts += post["id"] not in known
            summary.with_engagement += post["full"]
        known.add(post["id"])
    return summary


def parse_post(line: str) -> dict | None:
    """Read one `CreateTime:<ms>\\t<json>` line of the console consumer; None for anything else."""

    stamp, _, payload = line.partition("\t")
    if not stamp.startswith("CreateTime:") or not payload:
        return None
    event = json.loads(payload)
    metrics = event.get("metrics") or {}
    return {"at": int(stamp.removeprefix("CreateTime:")) / 1000, "id": event["external_id"],
            "full": all(metrics.get(name) is not None for name in ENGAGEMENT)}


def docker_exec(*arguments: str) -> str:
    """Run one read-only command in a container and return its output; raise when it fails."""

    return subprocess.run(["docker", "exec", *arguments],  # noqa: S603, S607 - fixed commands of this script
                          check=True, capture_output=True, text=True).stdout


def read_records(since: float, until: float) -> list[dict]:
    """Read the TikTok log events and runs of a range from MongoDB."""

    query = QUERY % (int(since * 1000), int(until * 1000))
    output = docker_exec("-e", f"QUERY={query}", MONGO, "sh", "-c", MONGOSH)
    return [json.loads(line) for line in output.splitlines() if line.startswith("{")]


def read_posts() -> list[dict]:
    """Read every retained raw-tiktok message up to the current end of the topic."""

    def offset(when: str) -> int:
        """Return the earliest or latest offset of the topic's only partition."""

        output = docker_exec(KAFKA, "/opt/kafka/bin/kafka-get-offsets.sh", "--bootstrap-server", "localhost:9092",
                             "--topic", TOPIC, "--time", when).split()
        if len(output) != 1:
            raise RuntimeError(f"expected one partition of {TOPIC}, got {len(output)}")
        return int(output[0].rsplit(":", 1)[1])

    first, last = offset("earliest"), offset("latest")
    if first == last:
        return []
    output = docker_exec(KAFKA, "/opt/kafka/bin/kafka-console-consumer.sh", "--bootstrap-server", "localhost:9092",
                         "--topic", TOPIC, "--partition", "0", "--offset", str(first), "--max-messages", str(last - first),
                         "--timeout-ms", "60000", "--property", "print.timestamp=true")
    posts = [post for line in output.split("\n") if (post := parse_post(line)) is not None]
    if len(posts) != last - first:
        raise RuntimeError(f"read {len(posts)} of {last - first} messages from {TOPIC}")
    return posts


def main() -> None:
    """Print one Markdown table with a column per range."""

    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--range", action="append", required=True, metavar="NAME=SINCE[,UNTIL]", dest="ranges")
    now = datetime.now(timezone.utc).timestamp()
    ranges = []
    for value in parser.parse_args().ranges:
        name, _, span = value.partition("=")
        since, _, until = span.partition(",")
        try:
            start, end = seconds(since), min(seconds(until), now) if until else now
        except ValueError as error:
            parser.error(f"invalid range {value!r}: {error}")
        if start >= end:
            parser.error(f"range {name!r} is empty")
        ranges.append((name, start, end))
    posts = read_posts()
    rows = [summarize(read_records(start, end), posts, start, end).row() for _, start, end in ranges]
    print("| | " + " | ".join(name for name, _, _ in ranges) + " |")
    print("|---" * (len(ranges) + 1) + "|")
    for label in rows[0]:
        print(f"| {label} | " + " | ".join(row[label] for row in rows) + " |")


if __name__ == "__main__":
    main()
