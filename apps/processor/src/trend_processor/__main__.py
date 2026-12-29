"""Command-line entry point.

`serve` runs the private job worker; the Backend creates and orchestrates pipeline
runs. The file commands work on JSONL exports and never create runs. Commands that write to the
pipeline database run only after its name is confirmed. Series of past times are created by the
Backend (`/backtests`), never from here.
"""

from __future__ import annotations

import argparse
import json
import logging
import os
import sys
from datetime import datetime, timedelta, timezone
from pathlib import Path

from trend_processor.logs import configure_logging, log_level_from_env

DISPLAY_ZONE = timezone(timedelta(hours=7))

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
    backfill = commands.add_parser("import-transcripts",
                                   help="Add backfilled transcripts to the pipeline database as synthetic observations.")
    backfill.add_argument("--file", type=Path, required=True, help="Raw-event JSONL with content.transcript (backfill output).")
    backfill.add_argument("--confirm-database", required=True,
                          help="Must equal PROCESSOR_MONGODB_DATABASE; guards against writing to the wrong database.")
    backfill.add_argument("--dry-run", action="store_true", help="Count what would be inserted without writing.")
    profile_help = "Embedding profile name from trend_contracts/embedding_profiles.json."
    confirm_help = "Must equal PROCESSOR_MONGODB_DATABASE; guards against writing to the wrong database."
    backfill_model = commands.add_parser("backfill-embedding-model",
                                         help="Record the readable embedding model on topics and run clusters written before v0.8.")
    backfill_model.add_argument("--confirm-database", required=True, help=confirm_help)
    backfill_model.add_argument("--dry-run", action="store_true", help="Count without writing.")
    backfill_namespace = commands.add_parser("backfill-proposal-namespace",
                                             help="Add the creating run's namespace to keyword proposals written before ADR-0038.")
    backfill_namespace.add_argument("--confirm-database", required=True, help=confirm_help)
    backfill_namespace.add_argument("--dry-run", action="store_true", help="Count without writing.")
    clean_news = commands.add_parser("clean-news-history",
                                     help="Count News observations that repeat the one before them; --delete removes them.")
    clean_news.add_argument("--confirm-database", required=True, help=confirm_help)
    clean_news.add_argument("--delete", action="store_true", help="Delete them. Run it while no pipeline run is active, after a backup.")
    clean_news.add_argument("--keep-days", type=int, default=2, help="Keep every observation of the last days (default 2).")
    clean_news.add_argument("--after", default=None, help="Continue after this item ID, as printed by the progress log.")
    clean_news.add_argument("--pause-seconds", type=float, default=0.2, help="Rest between batches that deleted something (default 0.2).")
    embed_corpus = commands.add_parser("embed-corpus",
                                       help="Encode every eligible document of a window with one profile before a backtest series.")
    embed_corpus.add_argument("--profile", required=True, help=profile_help)
    embed_corpus.add_argument("--from", dest="start", required=True, type=datetime.fromisoformat, help="Earliest publication time (ISO 8601 with offset).")
    embed_corpus.add_argument("--to", dest="end", required=True, type=datetime.fromisoformat, help="Latest publication time (ISO 8601 with offset).")
    embed_corpus.add_argument("--confirm-database", required=True, help=confirm_help)
    embed_corpus.add_argument("--dry-run", action="store_true", help="Count missing vectors without calling the encoder.")
    rekey = commands.add_parser("rekey-topics", help="Move ACTIVE/DORMANT topics to another embedding profile (run embed-corpus first).")
    rekey.add_argument("--profile", required=True, help=profile_help)
    rekey.add_argument("--namespace", default=None, help="Topic namespace (backtest series); omit for production topics.")
    rekey.add_argument("--confirm-database", required=True, help=confirm_help)
    rekey.add_argument("--dry-run", action="store_true", help="Count without writing.")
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
    if args.command == "import-transcripts":
        return _import_transcripts(args)
    if args.command in ("backfill-embedding-model", "embed-corpus", "rekey-topics"):
        return _embedding_admin(args)
    if args.command == "backfill-proposal-namespace":
        return _backfill_proposal_namespace(args)
    if args.command == "clean-news-history":
        return _clean_news_history(args)
    return _serve()


def _embedding_admin(args: argparse.Namespace) -> int:
    """Run one embedding-profile maintenance command against the pipeline database.

    Args:
        args: Parsed `backfill-embedding-model`, `embed-corpus` or `rekey-topics` arguments.

    Returns:
        0 success, 1 MongoDB or encoder failure, 2 invalid input or an unconfirmed database.
    """

    from trend_processor.config import Settings, with_profile
    from trend_processor.embedding_admin import (
        backfill_embedding_model,
        embed_corpus,
        rekey_topics,
    )
    from trend_processor.storage.mongo import connect

    try:
        settings = Settings.from_env()
        if args.confirm_database != settings.mongo.database:
            raise ValueError(f"--confirm-database {args.confirm_database!r} does not match the configured database "
                             f"{settings.mongo.database!r}")
        embedding = None
        if args.command != "backfill-embedding-model":
            if settings.embedding is None:
                raise ValueError("EMBEDDING_PROVIDER is required to encode or rekey")
            embedding = with_profile(settings.embedding, args.profile)
        if args.command == "embed-corpus" and (args.start.tzinfo is None or args.end.tzinfo is None):
            raise ValueError("--from and --to must include a timezone offset")
    except (ValueError, KeyError) as error:
        logger.error("invalid embedding command: %s", error)
        return EXIT_INVALID
    try:
        with connect(settings.mongo) as client:
            db = client[settings.mongo.database]
            if args.command == "backfill-embedding-model":
                result: dict = backfill_embedding_model(db, dry_run=args.dry_run)
            elif args.command == "embed-corpus":
                result = embed_corpus(db, embedding, start=args.start, end=args.end, dry_run=args.dry_run)
            else:
                outcome = rekey_topics(db, embedding, namespace=args.namespace, dry_run=args.dry_run)
                result = {"rekeyed": outcome.rekeyed, "without_vectors": outcome.without_vectors, "already": outcome.already}
    except Exception:
        logger.exception("embedding command failed", extra={"command": args.command})
        return EXIT_FAILED
    _print({"command": args.command, "database": settings.mongo.database, "dry_run": args.dry_run,
            "profile": getattr(args, "profile", None), "result": result})
    return EXIT_OK




def _backfill_proposal_namespace(args: argparse.Namespace) -> int:
    """Add the creating run's namespace to keyword proposals that lack it (ADR-0038).

    Args:
        args: Parsed `backfill-proposal-namespace` arguments.

    Returns:
        0 success, 1 MongoDB failure, 2 invalid settings or an unconfirmed database.
    """

    from trend_processor.config import Settings
    from trend_processor.proposal_backfill import backfill_proposal_namespace
    from trend_processor.storage.mongo import connect

    try:
        settings = Settings.from_env()
        if args.confirm_database != settings.mongo.database:
            raise ValueError(f"--confirm-database {args.confirm_database!r} does not match the configured database "
                             f"{settings.mongo.database!r}")
    except (ValueError, KeyError) as error:
        logger.error("invalid backfill-proposal-namespace command: %s", error)
        return EXIT_INVALID
    try:
        with connect(settings.mongo) as client:
            result = backfill_proposal_namespace(client[settings.mongo.database], dry_run=args.dry_run)
    except Exception:
        logger.exception("backfill-proposal-namespace failed")
        return EXIT_FAILED
    _print({"command": args.command, "database": settings.mongo.database, "dry_run": args.dry_run, "result": result})
    return EXIT_OK


def _clean_news_history(args: argparse.Namespace) -> int:
    """Count or delete repeated News observations (plan v0.9.31).

    Args:
        args: Parsed `clean-news-history` arguments.

    Returns:
        0 success, 1 MongoDB failure, 2 invalid settings or an unconfirmed database.
    """

    from trend_processor.config import Settings
    from trend_processor.news_cleanup import clean_news_history
    from trend_processor.storage.mongo import connect

    try:
        settings = Settings.from_env()
        if args.confirm_database != settings.mongo.database:
            raise ValueError(f"--confirm-database {args.confirm_database!r} does not match the configured database "
                             f"{settings.mongo.database!r}")
        if args.keep_days < 0 or args.pause_seconds < 0:
            raise ValueError("--keep-days and --pause-seconds must not be negative")
    except (ValueError, KeyError) as error:
        logger.error("invalid clean-news-history command: %s", error)
        return EXIT_INVALID
    try:
        with connect(settings.mongo) as client:
            result = clean_news_history(client[settings.mongo.database], delete=args.delete, keep_days=args.keep_days,
                                        after=args.after, pause_seconds=args.pause_seconds)
    except Exception:
        logger.exception("clean-news-history failed; run it again to continue")
        return EXIT_FAILED
    _print({"command": args.command, "database": settings.mongo.database, "deleted": args.delete, "result": result})
    return EXIT_OK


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

    from trend_processor.replay import (
        ALLOW_REPLAY_ENV,
        ReplayNotAllowedError,
        replay_jsonl,
    )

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




def _import_transcripts(args: argparse.Namespace) -> int:
    """Insert backfilled transcripts into the pipeline database (PROCESSOR_MONGODB_*) after confirmation.

    Args:
        args: Parsed `import-transcripts` arguments.

    Returns:
        0 success, 1 MongoDB failure, 2 invalid input or an unconfirmed database.
    """

    from trend_processor.config import Settings
    from trend_processor.transcript_backfill import import_transcripts

    try:
        settings = Settings.from_env()
        if args.confirm_database != settings.mongo.database:
            raise ValueError(f"--confirm-database {args.confirm_database!r} does not match the configured database "
                             f"{settings.mongo.database!r}")
        if not args.file.is_file():
            raise FileNotFoundError(f"backfill file not found: {args.file}")
    except (ValueError, FileNotFoundError) as error:
        logger.error("invalid import input: %s", error)
        return EXIT_INVALID
    try:
        counts = import_transcripts(settings.mongo, args.file, ingest_run_id="import-transcripts", dry_run=args.dry_run)
    except ValueError as error:
        logger.error("invalid backfill file: %s", error)
        return EXIT_INVALID
    except Exception:
        logger.exception("transcript import failed")
        return EXIT_FAILED
    _print({"database": settings.mongo.database, "dry_run": args.dry_run, "transcripts": counts})
    return EXIT_OK


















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
    uvicorn.run(app, host="0.0.0.0", port=settings.http_port, log_config=None, access_log=False)  # noqa: S104 - container service; Docker networking limits exposure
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
