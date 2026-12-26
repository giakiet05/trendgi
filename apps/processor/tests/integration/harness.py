"""Run the real worker over HTTP and drive steps the way the Backend will."""

from __future__ import annotations

import json
import socket
import threading
import time
import urllib.error
import urllib.request
from dataclasses import replace
from uuid import uuid7

import uvicorn
from trend_processor.app import build_runtime
from trend_processor.config import Settings
from trend_processor.worker.api import create_app

TERMINAL = {"COMPLETED", "FAILED", "CANCELLED"}


def free_port() -> int:
    """Return an unused local TCP port."""

    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        return sock.getsockname()[1]


def http(base: str, method: str, path: str, body: dict | None = None) -> tuple[int, dict]:
    """Send one JSON request and return status and decoded body."""

    data = json.dumps(body).encode() if body is not None else None
    request = urllib.request.Request(base + path, data=data, method=method, headers={"Content-Type": "application/json"})
    try:
        with urllib.request.urlopen(request, timeout=30) as response:
            return response.status, json.loads(response.read())
    except urllib.error.HTTPError as error:
        return error.code, json.loads(error.read())


def ingest_input(step: str, offsets: list[dict]) -> dict:
    """Return the INGEST input of a step that reads sealed offsets; only STORE_OBSERVATIONS needs the run parameters."""

    return {"kind": "INGEST", "offsets": offsets, **({"parameters": {}} if step == "STORE_OBSERVATIONS" else {})}


class WorkerHarness:
    """In-process uvicorn worker bound to its own MongoDB database."""

    def __init__(self, database: str) -> None:
        """Start the worker and wait until it accepts requests.

        Args:
            database: Isolated MongoDB database for this test class.
        """

        settings = Settings.from_env()
        self.settings = replace(settings, mongo=replace(settings.mongo, database=database))
        port = free_port()
        self.base = f"http://127.0.0.1:{port}"
        config = uvicorn.Config(create_app(lambda: build_runtime(self.settings)), host="127.0.0.1", port=port, log_config=None, access_log=False)
        self.server = uvicorn.Server(config)
        self.thread = threading.Thread(target=self.server.run, daemon=True)
        self.thread.start()
        deadline = time.monotonic() + 30
        while not self.server.started:
            if time.monotonic() > deadline:
                raise RuntimeError("worker did not start")
            time.sleep(0.05)

    def close(self) -> None:
        """Shut down the worker (stops Spark and closes MongoDB)."""

        self.server.should_exit = True
        self.thread.join(60)

    def submit(self, run_id: str, step: str, job_input: dict, attempt: int = 1, job_id: str | None = None) -> tuple[int, dict]:
        """Submit one job."""

        body = {"job_id": job_id or str(uuid7()), "run_id": run_id, "step": step, "attempt_number": attempt, "input": job_input}
        return http(self.base, "POST", "/internal/jobs", body)

    def wait(self, job_id: str, states: set[str] = TERMINAL, timeout: float = 300) -> dict:
        """Poll a job until it reaches one of `states`."""

        deadline = time.monotonic() + timeout
        while time.monotonic() < deadline:
            status, snapshot = http(self.base, "GET", f"/internal/jobs/{job_id}")
            if status == 200 and snapshot["state"] in states:
                return snapshot
            time.sleep(0.1)
        raise AssertionError(f"job {job_id} did not reach {states}")

    def run(self, run_id: str, step: str, job_input: dict) -> dict:
        """Submit a job and wait for its terminal snapshot."""

        status, snapshot = self.submit(run_id, step, job_input)
        if status != 202:
            raise AssertionError(f"submit {step} returned {status}: {snapshot}")
        return self.wait(snapshot["job_id"])

    def ingest_pipeline(self, previous_offsets: list[dict]) -> tuple[str, list[dict], dict[str, dict]]:
        """Run SEAL_INPUT to BUILD_DOCUMENTS like the Backend orchestrator.

        Returns:
            Run ID, sealed offsets and counts per step.
        """

        run_id = str(uuid7())
        seal = self.run(run_id, "SEAL_INPUT", {"kind": "INGEST", "previous_offsets": previous_offsets})
        assert seal["state"] == "COMPLETED", seal
        offsets = seal["result"]["output"]["offsets"]
        counts = {"SEAL_INPUT": seal["result"]["counts"]}
        for step in ("STORE_OBSERVATIONS", "EXTRACT_OCR", "BUILD_DOCUMENTS"):
            snapshot = self.run(run_id, step, ingest_input(step, offsets))
            assert snapshot["state"] == "COMPLETED", snapshot
            counts[step] = snapshot["result"]["counts"]
        return run_id, offsets, counts
