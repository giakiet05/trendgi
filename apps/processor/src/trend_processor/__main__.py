"""Command-line entry point; each command is a thin adapter over reusable functions.

A future HTTP/UI adapter should call the same `ExecutionService`, `preprocess_jsonl`
and `replay_jsonl` functions instead of re-implementing them.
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
from trend_processor.signals import ProcessInterrupted, effective_error, interruptible

logger = logging.getLogger("trend_processor.cli")

EXIT_OK, EXIT_FAILED, EXIT_INVALID, EXIT_BUSY = 0, 1, 2, 3


def _parser() -> argparse.ArgumentParser:
    """Build the CLI argument parser."""

    parser = argparse.ArgumentParser(prog="trend-processor", description="Run preprocessing jobs.")
    commands = parser.add_subparsers(dest="command", required=True)
    commands.add_parser("ingest", help="Seal new Kafka offsets, ingest them and build documents (Spark + MongoDB).")
    reprocess = commands.add_parser("reprocess", help="Rebuild documents of items last seen in a time window.")
    reprocess.add_argument("--from", dest="last_seen_from", required=True, help="Inclusive UTC ISO timestamp.")
    reprocess.add_argument("--until", dest="last_seen_until", required=True, help="Exclusive UTC ISO timestamp.")
    reprocess.add_argument("--source", dest="sources", action="append", help="Limit to a source; repeatable.")
    retry = commands.add_parser("retry", help="Resume a failed run from its first incomplete step.")
    retry.add_argument("run_id")
    local = commands.add_parser("preprocess-jsonl", help="Preprocess a raw-event JSONL file in plain Python (no Spark/Kafka/MongoDB).")
    local.add_argument("input", type=Path)
    local.add_argument("--output", type=Path, required=True, help="New directory for items, documents and report.")
    replay = commands.add_parser("replay-jsonl", help="Publish a raw-event JSONL file to an isolated Kafka broker.")
    replay.add_argument("input", type=Path)
    replay.add_argument("--partitions", type=int, default=1, help="Partitions for newly created raw topics.")
    return parser


def main(argv: list[str] | None = None) -> int:
    """Run one CLI command and print its result as JSON.

    Args:
        argv: Arguments excluding the program name; defaults to `sys.argv[1:]`.

    Returns:
        0 success, 1 run failure, 2 invalid input or environment, 3 another run active,
        128 + signal number when SIGTERM/SIGINT interrupted a run.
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
    return _run_pipeline(args)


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


def _run_pipeline(args: argparse.Namespace) -> int:
    """Create or resume a Spark/MongoDB processing run."""

    # Imported lazily so file-mode commands do not need Spark, MongoDB or Kafka settings.
    from trend_processor.app import build_application
    from trend_processor.config import Settings
    from trend_processor.execution.models import RunInProgressError, RunKind
    from trend_processor.preprocessing.compose import PREPROCESSING_VERSION
    from trend_processor.preprocessing.selection import parse_utc

    try:
        settings = Settings.from_env()
        criteria = None
        if args.command == "reprocess":
            criteria = {
                "sources": args.sources,
                "last_seen_from": parse_utc(args.last_seen_from),
                "last_seen_until": parse_utc(args.last_seen_until),
            }
            if criteria["last_seen_from"] >= criteria["last_seen_until"]:
                raise ValueError("--from must be earlier than --until")
    except ValueError as error:
        logger.error("invalid processor input: %s", error)
        return EXIT_INVALID

    app = build_application(settings)
    run_id = args.run_id if args.command == "retry" else None
    try:
        with interruptible():
            if run_id is None:
                kind = RunKind.INGEST if args.command == "ingest" else RunKind.REPROCESS
                run_id = app.service.create_run(kind, version=PREPROCESSING_VERSION, criteria=criteria)
            run = app.service.execute(run_id)
    except ProcessInterrupted as error:
        # Steps record their own failure; this also covers interruptions between steps.
        if run_id is not None:
            app.service.abort(run_id, error)
        logger.warning("processor run interrupted; lock released", extra={"run_id": run_id})
        return 128 + error.signal_number
    except RunInProgressError as error:
        logger.error("processor run rejected: %s", error)
        return EXIT_BUSY
    except Exception as error:
        cause = effective_error(error)
        if isinstance(cause, ProcessInterrupted):
            # A library (e.g. py4j) re-wrapped the signal outside a step attempt.
            if run_id is not None:
                app.service.abort(run_id, cause)
            logger.warning("processor run interrupted; lock released", extra={"run_id": run_id})
            return 128 + cause.signal_number
        logger.exception("processor run failed")
        return EXIT_FAILED
    finally:
        app.close()
    _print(run)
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
