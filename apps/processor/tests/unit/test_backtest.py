"""Unit tests for the backtest driver with a fake Backend."""

from __future__ import annotations

import csv
import tempfile
import unittest
from datetime import datetime, timedelta, timezone
from pathlib import Path

from trend_processor.backtest import (
    HttpBackend,
    evaluation_times,
    run_backtest,
    run_counts,
    write_csv,
)

T = datetime(2026, 11, 1, tzinfo=timezone.utc)


class FakeBackend:
    """Runs complete after one poll; a chosen time fails."""

    def __init__(self, failing: datetime | None = None) -> None:
        """Remember the failing time and created runs."""

        self.failing = failing
        self.created: list[datetime] = []
        self.runs: dict[str, dict] = {}

    def create_evaluate(self, evaluated_at: datetime, key: str) -> dict:
        """Create a RUNNING run."""

        self.created.append(evaluated_at)
        run_id = f"run-{len(self.created)}"
        final = "FAILED" if evaluated_at == self.failing else "COMPLETED"
        step = {"name": "DISCOVER_TOPICS", "attempts": [{"status": "COMPLETED", "counts": {"clusters": 3, "topics_created": 1}}]}
        self.runs[run_id] = {"id": run_id, "status": final, "stages": [{"steps": [step]}],
                             "error": {"code": "STEP_FAILED"} if final == "FAILED" else None}
        return {"id": run_id, "status": "RUNNING"}

    def get_run(self, run_id: str) -> dict:
        """Return the finished run."""

        return self.runs[run_id]


class BacktestTests(unittest.TestCase):
    """Evaluation series, polling and CSV output."""

    def test_evaluation_times(self) -> None:
        """Times are inclusive and validated."""

        self.assertEqual(evaluation_times(T, T + timedelta(hours=12), timedelta(hours=6)), [T, T + timedelta(hours=6), T + timedelta(hours=12)])
        with self.assertRaises(ValueError):
            evaluation_times(T.replace(tzinfo=None), T, timedelta(hours=6))
        with self.assertRaises(ValueError):
            evaluation_times(T, T - timedelta(hours=1), timedelta(hours=6))

    def test_runs_in_order_and_stops_at_failure(self) -> None:
        """Each time waits for its run; a failed run stops the series."""

        backend = FakeBackend(failing=T + timedelta(hours=6))
        rows = run_backtest(backend, evaluation_times(T, T + timedelta(hours=18), timedelta(hours=6)), sleep=lambda _: None)
        self.assertEqual([row["status"] for row in rows], ["COMPLETED", "FAILED"])
        self.assertEqual(rows[0]["evaluated_at"], "2026-11-01T00:00:00Z")
        self.assertEqual((rows[0]["clusters"], rows[0]["topics_created"], rows[1]["error"]), (3, 1, "STEP_FAILED"))
        self.assertEqual(len(backend.created), 2)
        self.assertEqual(run_counts({"stages": []}), {})

    def test_write_csv(self) -> None:
        """CSV has a header from the first row; no rows give an empty file."""

        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "rows.csv"
            write_csv(path, [{"a": 1, "b": "x"}])
            with path.open(encoding="utf-8") as handle:
                self.assertEqual(list(csv.DictReader(handle)), [{"a": "1", "b": "x"}])
            write_csv(path, [])
            self.assertEqual(path.read_text(encoding="utf-8"), "")


class HttpBackendTest(unittest.TestCase):
    """The HTTP client only accepts http(s) Backend URLs."""

    def test_accepts_http_and_https(self) -> None:
        HttpBackend("http://server:8080")
        HttpBackend("https://backend.example.com/")

    def test_rejects_other_schemes(self) -> None:
        for url in ("file:///etc/passwd", "ftp://server/", "server:8080"):
            with self.subTest(url=url), self.assertRaises(ValueError):
                HttpBackend(url)

    def test_sends_service_token_as_bearer(self) -> None:
        """Admin routes need sign-in, so the CLI authenticates with SERVER_SERVICE_TOKEN."""

        from unittest import mock

        sent = {}

        class Response:
            def __enter__(self):
                return self

            def __exit__(self, *_):
                return False

            def read(self):
                return b'{"data": {"ok": true}}'

        def fake_urlopen(request, timeout):
            sent.update(request.headers)
            return Response()

        with mock.patch("urllib.request.urlopen", fake_urlopen):
            HttpBackend("http://server:8080", token="secret-token")._request("GET", "/api/v1/admin/pipeline/runs")
            self.assertEqual(sent.get("Authorization"), "Bearer secret-token")
            sent.clear()
            HttpBackend("http://server:8080")._request("GET", "/api/v1/admin/pipeline/runs")
            self.assertNotIn("Authorization", sent)


if __name__ == "__main__":
    unittest.main()
