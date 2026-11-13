"""Command-line entry point.

`serve` runs the private job worker; the Backend creates and orchestrates pipeline
runs. The file commands work on JSONL exports and never create runs; `backtest` asks
the Backend to create EVALUATE runs for a series of past times.
"""

from __future__ import annotations

import argparse
import json
import logging
import os
import sys
from datetime import datetime
from pathlib import Path

from trend_processor.logs import configure_logging, log_level_from_env

logger = logging.getLogger("trend_processor.cli")

EXIT_OK, EXIT_FAILED, EXIT_INVALID = 0, 1, 2


def _parser() -> argparse.ArgumentParser:
    """Build the CLI argument parser."""

    parser = argparse.ArgumentParser(prog="trend-processor", description="Run the job worker or process JSONL exports.")
    commands = parser.add_subparsers(dest="command", required=True)
    commands.add_parser("serve", help="Run the private job worker used by the Backend pipeline.")
    local = commands.add_parser("preprocess-jsonl", help="Preprocess a raw-event JSONL file in plain Python (no Spark/Kafka/MongoDB).")
    local.add_argument("input", type=Path)
    local.add_argument("--output", type=Path, required=True, help="New directory for items, documents and report.")
    replay = commands.add_parser("replay-jsonl", help="Publish a raw-event JSONL file to an isolated Kafka broker.")
    replay.add_argument("input", type=Path)
    replay.add_argument("--partitions", type=int, default=1, help="Partitions for newly created raw topics.")
    backtest = commands.add_parser("backtest", help="Create EVALUATE runs through the Backend for past times and export CSV.")
    backtest.add_argument("--server", required=True, help="Backend origin, e.g. http://server:8080.")
    backtest.add_argument("--from", dest="start", required=True, type=datetime.fromisoformat, help="First evaluation time (ISO 8601 with offset).")
    backtest.add_argument("--to", dest="end", required=True, type=datetime.fromisoformat, help="Last evaluation time (inclusive).")
    backtest.add_argument("--step-hours", type=int, default=6, help="Spacing between evaluation times; usually the trend window.")
    backtest.add_argument("--output", type=Path, required=True, help="New directory for runs.csv and observation CSVs.")
    return parser


def main(argv: list[str] | None = None) -> int:
    """Run one CLI command and print its result as JSON.

    Args:
        argv: Arguments excluding the program name; defaults to `sys.argv[1:]`.

    Returns:
        0 success, 1 failure, 2 invalid input or configuration.
    """

    try:
        level = log_level_from_env()
    except ValueError as error:
        configure_logging(logging.INFO)
        logger.error("invalid processor input: %s", error)
        return EXIT_INVALID
    configure_logging(level)
    args = _parser().parse_args(argv)
    if args.command == "preprocess-jsonl":
        return _preprocess_jsonl(args)
    if args.command == "replay-jsonl":
        return _replay_jsonl(args)
    if args.command == "backtest":
        return _backtest(args)
    return _serve()


def _preprocess_jsonl(args: argparse.Namespace) -> int:
    """Run file-mode preprocessing."""

    from trend_processor.jsonl import preprocess_jsonl

    try:
        report = preprocess_jsonl(args.input, args.output)
    except (FileNotFoundError, FileExistsError) as error:
        logger.error("invalid preprocess-jsonl input: %s", error)
        return EXIT_INVALID
    except Exception:
        logger.exception("preprocess-jsonl failed")
        return EXIT_FAILED
    _print({key: report[key] for key in ("run_id", "preprocessing_version", "counts", "timings_seconds")})
    return EXIT_OK


def _replay_jsonl(args: argparse.Namespace) -> int:
    """Publish a JSONL export into Kafka."""

    from trend_processor.replay import ALLOW_REPLAY_ENV, ReplayNotAllowedError, replay_jsonl

    bootstrap = os.environ.get("KAFKA_BOOTSTRAP_SERVERS", "").strip()
    if not bootstrap:
        logger.error("invalid replay-jsonl input: KAFKA_BOOTSTRAP_SERVERS is required")
        return EXIT_INVALID
    try:
        counts = replay_jsonl(args.input, bootstrap, partitions=args.partitions,
                              allowed=os.environ.get(ALLOW_REPLAY_ENV) == "1")
    except (ReplayNotAllowedError, FileNotFoundError, ValueError) as error:
        logger.error("invalid replay-jsonl input: %s", error)
        return EXIT_INVALID
    except Exception:
        logger.exception("replay-jsonl failed")
        return EXIT_FAILED
    _print(counts)
    return EXIT_OK


def _backtest(args: argparse.Namespace) -> int:
    """Drive EVALUATE runs through the Backend and export results; MongoDB export uses PROCESSOR_MONGODB_* settings."""

    from datetime import timedelta

    from trend_processor.backtest import HttpBackend, evaluation_times, export_observations, run_backtest, write_csv
    from trend_processor.config import Settings
    from trend_processor.storage.mongo import connect

    try:
        times = evaluation_times(args.start, args.end, timedelta(hours=args.step_hours))
        settings = Settings.from_env()
        args.output.mkdir(parents=True, exist_ok=False)
    except (ValueError, FileExistsError) as error:
        logger.error("invalid backtest input: %s", error)
        return EXIT_INVALID
    try:
        rows = run_backtest(HttpBackend(args.server), times)
        write_csv(args.output / "runs.csv", rows)
        with connect(settings.mongo) as client:
            exported = export_observations(client[settings.mongo.database], [row["run_id"] for row in rows], args.output)
    except Exception:
        logger.exception("backtest failed")
        return EXIT_FAILED
    completed = sum(row["status"] == "COMPLETED" for row in rows)
    _print({"evaluations": len(rows), "completed": completed, "planned": len(times), **exported, "output": str(args.output)})
    return EXIT_OK if completed == len(times) else EXIT_FAILED


def _serve() -> int:
    """Run the private job worker until uvicorn receives SIGTERM/SIGINT.

    Uvicorn turns the signal into a graceful shutdown; the lifespan then
    interrupts the running job (reported as FAILED/INTERRUPTED) and stops Spark.
    """

    import uvicorn

    from trend_processor.app import build_runtime
    from trend_processor.config import Settings
    from trend_processor.worker.api import create_app

    try:
        settings = Settings.from_env()
    except ValueError as error:
        logger.error("invalid processor input: %s", error)
        return EXIT_INVALID
    app = create_app(lambda: build_runtime(settings))
    uvicorn.run(app, host="0.0.0.0", port=settings.http_port, log_config=None, access_log=False)
    return EXIT_OK


def _print(value: object) -> None:
    """Print a result as one JSON line."""

    print(json.dumps(value, ensure_ascii=False, default=_json_default))


def _json_default(value: object) -> str:
    """Serialize datetimes for CLI output."""

    if isinstance(value, datetime):
        return value.isoformat().replace("+00:00", "Z")
    raise TypeError(f"cannot serialize {type(value).__name__}")


if __name__ == "__main__":
    sys.exit(main())
