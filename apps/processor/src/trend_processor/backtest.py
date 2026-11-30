"""Backtest the Processing stage by evaluating a series of past times through the Backend API.

Each time T becomes one EVALUATE run created and tracked by the Backend, exactly like a run
started from the dashboard. Results are exported to CSV for the thesis evaluation, including the
BERTrend-style baseline label stored next to every topic observation.
"""

from __future__ import annotations

import csv
import json
import logging
import time
import urllib.error
import urllib.parse
import urllib.request
import uuid
from collections.abc import Callable, Iterable, Sequence
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Protocol

from pymongo.database import Database

from trend_processor.storage.processing import TOPIC_OBSERVATIONS, TREND_OBSERVATIONS

logger = logging.getLogger("trend_processor.backtest")
TERMINAL = frozenset({"COMPLETED", "FAILED", "CANCELLED", "UNKNOWN"})
RUN_COUNTERS = ("documents_selected", "documents_eligible", "embeddings_created", "documents_off_query", "documents_clustered", "clusters", "outliers", "topics_created",
                "topics_matched", "topics_evaluated", "trends_created", "trends_rising", "trends_peaked", "trends_falling",
                "trends_ended", "trends_dismissed", "trends_candidate")


class BackendClient(Protocol):
    """Pipeline endpoints the backtest uses."""

    def create_evaluate(self, evaluated_at: datetime, key: str) -> dict:
        """Create an EVALUATE run and return it."""

    def get_run(self, run_id: str) -> dict:
        """Return the current state of a run."""


class HttpBackend:
    """Minimal JSON client of `/api/v1/admin/pipeline` (standard library only)."""

    def __init__(self, base_url: str, timeout: float = 30.0, token: str = "") -> None:
        """Store the Backend base URL, e.g. `http://server:8080`.

        Args:
            base_url: Backend origin without a trailing path.
            timeout: Per-request timeout in seconds.
            token: `SERVER_SERVICE_TOKEN`, sent as a bearer token because every admin route needs sign-in
                (plan v0.8 3.15); empty sends none (a dev stack with AUTH_MODE=off).

        Raises:
            ValueError: base_url is not an http(s) URL; urllib would otherwise also open file: URLs.
        """

        if urllib.parse.urlsplit(base_url).scheme not in {"http", "https"}:
            raise ValueError(f"backend URL must be http or https: {base_url}")
        self._base = base_url.rstrip("/")
        self._timeout = timeout
        self._auth = {"Authorization": f"Bearer {token}"} if token else {}

    def _request(self, method: str, path: str, body: dict | None = None, headers: dict[str, str] | None = None) -> dict:
        """Send one request and return the success envelope's data.

        Raises:
            RuntimeError: The Backend answered with an error envelope or a non-JSON body.
        """

        data = json.dumps(body).encode() if body is not None else None
        request = urllib.request.Request(self._base + path, data=data, method=method,  # noqa: S310 - scheme checked in __init__
                                         headers={"Content-Type": "application/json", **self._auth, **(headers or {})})
        try:
            with urllib.request.urlopen(request, timeout=self._timeout) as response:  # noqa: S310 - scheme checked in __init__
                return json.loads(response.read())["data"]
        except urllib.error.HTTPError as error:
            payload = error.read().decode(errors="replace")
            raise RuntimeError(f"{method} {path} failed with HTTP {error.code}: {payload[:300]}") from error

    def create_evaluate(self, evaluated_at: datetime, key: str) -> dict:
        """Create an EVALUATE run with an idempotency key."""

        at = evaluated_at.astimezone(timezone.utc).isoformat().replace("+00:00", "Z")
        return self._request("POST", "/api/v1/admin/pipeline/runs", {"kind": "EVALUATE", "evaluated_at": at}, {"Idempotency-Key": key})

    def get_run(self, run_id: str) -> dict:
        """Fetch one run."""

        return self._request("GET", f"/api/v1/admin/pipeline/runs/{run_id}")


def evaluation_times(start: datetime, end: datetime, step: timedelta) -> list[datetime]:
    """Return times from `start` to `end` inclusive, `step` apart.

    Args:
        start: First evaluation time (timezone-aware).
        end: Last evaluation time (inclusive).
        step: Positive spacing, usually the trend window.

    Returns:
        Ascending evaluation times.

    Raises:
        ValueError: Naive times, a non-positive step or `end` before `start`.
    """

    if start.tzinfo is None or end.tzinfo is None:
        raise ValueError("backtest times must include a timezone")
    if step <= timedelta(0) or end < start:
        raise ValueError("step must be positive and end must not precede start")
    times, current = [], start
    while current <= end:
        times.append(current)
        current += step
    return times


def run_counts(run: dict) -> dict[str, int]:
    """Merge the counters of the latest completed attempt of every step."""

    counts: dict[str, int] = {}
    for stage in run.get("stages", []):
        for step in stage.get("steps", []):
            completed = [attempt for attempt in step.get("attempts", []) if attempt.get("status") == "COMPLETED"]
            if completed and completed[-1].get("counts"):
                counts.update(completed[-1]["counts"])
    return counts


def run_backtest(
    client: BackendClient,
    times: Sequence[datetime],
    *,
    poll_seconds: float = 5.0,
    timeout_seconds: float = 3600.0,
    sleep: Callable[[float], None] = time.sleep,
    clock: Callable[[], float] = time.monotonic,
) -> list[dict]:
    """Evaluate each time in order, waiting for every run to finish; stop at the first unsuccessful run.

    Args:
        client: Backend client.
        times: Ascending evaluation times.
        poll_seconds: Delay between status polls.
        timeout_seconds: Maximum wait per run.
        sleep: Sleep function (tests inject a no-op).
        clock: Monotonic clock.

    Returns:
        One row per attempted time: evaluated_at, run_id, status, seconds and run counters.
    """

    rows = []
    for evaluated_at in times:
        started = clock()
        run = client.create_evaluate(evaluated_at, str(uuid.uuid7()))
        while run["status"] not in TERMINAL:
            if clock() - started > timeout_seconds:
                raise TimeoutError(f"run {run['id']} did not finish within {timeout_seconds} s")
            sleep(poll_seconds)
            run = client.get_run(run["id"])
        counts = run_counts(run)
        row = {"evaluated_at": evaluated_at.astimezone(timezone.utc).isoformat().replace("+00:00", "Z"), "run_id": run["id"],
               "status": run["status"], "seconds": round(clock() - started, 1),
               "error": (run.get("error") or {}).get("code", ""), **{name: counts.get(name, 0) for name in RUN_COUNTERS}}
        rows.append(row)
        logger.info("backtest evaluation finished", extra={"run_id": run["id"], "status": run["status"], "counts": counts})
        if run["status"] != "COMPLETED":
            break
    return rows


def export_observations(db: Database, run_ids: Iterable[str], output: Path) -> dict[str, int]:
    """Write topic and trend observations of the backtest runs as CSV.

    Args:
        db: Processor database.
        run_ids: Runs to export.
        output: Existing output directory.

    Returns:
        Row counts per written file.
    """

    ids = list(run_ids)
    topic_rows = [{
        "observed_at": row["observed_at"].isoformat(), "topic_id": row["topic_id"], "status": row["status"],
        "direction": row["direction"], "items": row["items"], "previous_items": row.get("previous_items"),
        "baseline": row.get("baseline"), "channels": row["channels"], "outside_channels": row["outside_channels"],
        "platforms": row["platforms"], "trend_id": row.get("trend_id"),
        "bertrend_signal": ((row.get("evaluation") or {}).get("bertrend") or {}).get("signal"),
        "bertrend_popularity": ((row.get("evaluation") or {}).get("bertrend") or {}).get("popularity"),
    } for row in db[TOPIC_OBSERVATIONS].find({"run_id": {"$in": ids}}).sort([("observed_at", 1), ("topic_id", 1)])]
    trend_rows = [{
        "observed_at": row["observed_at"].isoformat(), "trend_id": row["trend_id"], "topic_id": row["topic_id"],
        "status": row["status"], "score": row.get("score"), "burst": row.get("burst"), "velocity": row.get("velocity"),
        "spread": row.get("spread"), "items": row["items"], "reasons": "|".join(row.get("reasons", [])),
    } for row in db[TREND_OBSERVATIONS].find({"run_id": {"$in": ids}}).sort([("observed_at", 1), ("trend_id", 1)])]
    write_csv(output / "topic_observations.csv", topic_rows)
    write_csv(output / "trend_observations.csv", trend_rows)
    return {"topic_observations": len(topic_rows), "trend_observations": len(trend_rows)}


def write_csv(path: Path, rows: Sequence[dict]) -> None:
    """Write rows with a header taken from the first row (an empty file when there are none).

    Args:
        path: Target file.
        rows: Rows sharing the same keys.
    """

    with path.open("w", newline="", encoding="utf-8") as handle:
        if not rows:
            return
        writer = csv.DictWriter(handle, fieldnames=list(rows[0]))
        writer.writeheader()
        writer.writerows(rows)
