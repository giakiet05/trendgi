"""Command-line entry point.

`serve` runs the private job worker; the Backend creates and orchestrates pipeline
runs. The file commands work on JSONL exports and never create runs; `backtest` asks
the Backend to create EVALUATE runs for a series of past times; `lab` replays Processing in a
disposable MongoDB for experiments and never writes to the pipeline database; `import-transcripts`
adds backfilled transcripts to the pipeline database after the database name is confirmed.
"""

from __future__ import annotations

import argparse
import json
import logging
import os
import statistics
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
    cluster_map = commands.add_parser("backfill-cluster-map", help="Build a display map from stored vectors; no LLM calls.")
    cluster_map.add_argument("--run-id", required=True)
    cluster_map.add_argument("--replay-stages", action="store_true", help="Replay clustering and verify membership before recording macro lineage.")
    cluster_map.add_argument("--projection", choices=["pca_2d", "umap_2d"], default="umap_2d")
    cluster_map.add_argument("--update-projections", action="store_true", help="Add both layouts to an existing map without changing metadata or replaying clustering.")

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
    lab = commands.add_parser("lab", help="Experiments in a disposable MongoDB (LAB_MONGODB_URI, database 'lab').")
    lab_commands = lab.add_subparsers(dest="lab_command", required=True)
    lab_commands.add_parser("snapshot", help="Copy the collections Processing reads from the pipeline database into the lab.")
    lab_commands.add_parser("import-embeddings",
                            help="Copy lab vectors of the current encoder into the pipeline database for documents without one, matched by analysis text.")
    lab_build = lab_commands.add_parser("build", help="Build documents of one version in the lab for the window of a base run.")
    lab_build.add_argument("--base-run", required=True, help="Pipeline run whose window defines the items.")
    lab_build.add_argument("--version", required=True, help="Document version, e.g. v3 or an experiment variant.")
    lab_build.add_argument("--since", type=datetime.fromisoformat, help="Earlier window start (ISO time with zone) for backtest series.")
    lab_ocr = lab_commands.add_parser("ocr", help="OCR the images of a few items of a base run's window (lab only).")
    lab_ocr.add_argument("--base-run", required=True, help="Pipeline run whose window bounds the items.")
    lab_ocr.add_argument("--limit", type=int, default=20, help="Maximum number of items whose images are read.")
    lab_ocr.add_argument("--items-file", type=Path, help="JSON Lines with content_item_id to prefer, e.g. a labeled sample.")
    lab_transcripts = lab_commands.add_parser("import-transcripts", help="Add backfilled transcripts to the lab as synthetic observations.")
    lab_transcripts.add_argument("--file", type=Path, required=True, help="Raw-event JSONL with content.transcript (backfill output).")
    lab_evaluate = lab_commands.add_parser("evaluate", help="Run EVALUATE_TRENDS over a lab series, writing trends into the lab.")
    lab_evaluate.add_argument("--runs-file", type=Path, required=True, help="runs.jsonl of a `lab run --from/--to` series.")
    lab_evaluate.add_argument("--set", dest="overrides", action="append", default=[], metavar="KEY=VALUE",
                              help="Parameter override, JSON value, dotted keys for nested groups (repeatable).")
    lab_evaluate.add_argument("--analyze", action="store_true", help="Run ANALYZE_TOPICS (calls the LLM) before each evaluation.")
    lab_evaluate.add_argument("--skip-trend-analysis", action="store_true",
                              help="With --analyze, skip ANALYZE_TRENDS so only topics are analyzed.")
    lab_detect = lab_commands.add_parser("detect", help="Score trend detectors on a lab backtest series against benchmark events.")
    lab_detect.add_argument("--runs-file", type=Path, required=True, help="runs.jsonl of a `lab run --from/--to` series.")
    lab_detect.add_argument("--events", type=Path, required=True, help="Benchmark events JSON (experiments/trend-detection/events.json).")
    lab_detect.add_argument("--output", type=Path, required=True, help="Report directory.")
    lab_detect.add_argument("--budget", type=float, default=2.0, help="False alarms per day allowed when picking the best setting.")
    lab_detect.add_argument("--grid", choices=("full", "production"), default="full",
                            help="full: the 180-setting parameter grid; production: only the production setting (fast).")
    lab_detect.add_argument("--split-at", type=datetime.fromisoformat, default=None,
                            help="Also score the runs up to and from this time (both inclusive) into first-half/ and second-half/; "
                                 "the whole series goes to full/.")
    lab_rematch = lab_commands.add_parser("rematch", help="Replay only MATCH_TOPICS over a finished series' clusters (seconds, no LLM).")
    rematch_source = lab_rematch.add_mutually_exclusive_group(required=True)
    rematch_source.add_argument("--runs-file", type=Path, help="runs.jsonl of a `lab run --from/--to` series.")
    rematch_source.add_argument("--pipeline-series", default=None,
                                help="Name of a backtest series of the pipeline database, read only (`POST /pipeline/backtests`); "
                                     "detections then borrow the scope of the original topics.")
    lab_rematch.add_argument("--events", type=Path, required=True, help="Benchmark events JSON (experiments/trend-detection/events.json).")
    lab_rematch.add_argument("--output", type=Path, required=True, help="Report directory; one folder per setting plus summary.csv.")
    lab_rematch.add_argument("--thresholds", default="0.75", help="Comma-separated cosine thresholds for centroid mode; empty skips it.")
    lab_rematch.add_argument("--min-overlaps", default="0.1,0.2,0.3,0.5",
                             help="Comma-separated minimum overlaps for shared_items mode; empty skips it.")
    lab_rematch.add_argument("--join-overlaps", default="none",
                             help="Many-to-one: comma-separated join overlaps for shared_items mode, `none` keeps one-to-one.")
    lab_rematch.add_argument("--supersede-shares", default="none",
                             help="Comma-separated shares from which an untaken topic is retired (SUPERSEDED), `none` never.")
    lab_rematch.add_argument("--join-cos", default="none",
                             help="Comma-separated minimum centred cosine between a joining cluster and the cluster that kept the "
                                  "topic, `none` skips it.")
    lab_rematch.add_argument("--join-union", default="yes",
                             help="Comma-separated yes/no: whether joined clusters add their items to the topic for later runs.")
    lab_rematch.add_argument("--anchors", default="none",
                             help="Comma-separated minimum centred cosine to the topic's birth centroid, `none` disables the anchor.")
    lab_rematch.add_argument("--sticky", default="none",
                             help="Sticky membership (plan v0.7 section 3.9): comma-separated join shares for items without a topic, "
                                  "`none` skips it.")
    lab_rematch.add_argument("--owners", default="id",
                             help="Comma list of item owner rules for shared_items and guard settings: id (smallest topic ID, "
                                  "current pipeline), recent (topic seen last), oldest (topic created first); plan v0.7 3.11.")
    lab_rematch.add_argument("--stored", action="store_true",
                             help="Also measure the series' own stored assignments (no replay), e.g. a series run with the merge guard.")
    lab_rematch.add_argument("--guards", default="none",
                             help="Merge guard over the deploy matcher (min overlap 0.2, join 0.5, join cos 0.5): comma-separated "
                                  "items:share pairs such as 20:0.2, optionally items:share:join:join_cos (30:0.3:0.5:0.4) "
                                  "to guard over another join, `none` skips it.")
    lab_rematch.add_argument("--sticky-outliers", default="yes",
                             help="Comma-separated yes/no: whether sticky items stay in their topic while HDBSCAN marks them as outliers.")
    lab_drift = lab_commands.add_parser("drift", help="Measure stored trends against the story they opened on and replay "
                                                      "TOPIC_DRIFTED closing rules (plan v0.7 3.11 step 3, read only).")
    lab_drift.add_argument("--pipeline-series", required=True, help="Backtest series of the pipeline database, read only.")
    lab_drift.add_argument("--labels", type=Path, default=None,
                           help='JSON list of {"match": substring of the opening topic name, "expect": "close"|"live"}.')
    lab_drift.add_argument("--min-cos", default="0.5,0.6,0.7,0.8", help="Comma-separated story cosine thresholds to replay.")
    lab_drift.add_argument("--confirm", default="1,2", help="Comma-separated consecutive runs below the threshold needed to close.")
    lab_drift.add_argument("--output", type=Path, required=True, help="Report directory (points.csv, rules.csv).")
    lab_view = lab_commands.add_parser("view", help="Render a lab series' topics and trends into one static HTML page.")
    lab_view.add_argument("--runs-file", type=Path, required=True, help="runs.jsonl of a `lab run --from/--to` series.")
    lab_view.add_argument("--output", type=Path, required=True, help="HTML file to write.")
    lab_view.add_argument("--name", default="", help="Title of the page; default: the runs file's folder name.")
    lab_view.add_argument("--trend-namespace", default=None, help="Show the trends of this `lab evaluate` namespace.")
    lab_waves = lab_commands.add_parser("waves", help="Propose lifecycle waves of the benchmark events from daily shares of matching documents.")
    lab_waves.add_argument("--runs-file", type=Path, required=True, help="runs.jsonl of a `lab run --from/--to` series (window grid, data end).")
    lab_waves.add_argument("--events", type=Path, required=True, help="Benchmark events JSON (experiments/trend-detection/events.json).")
    lab_waves.add_argument("--version", default="v3", help="Preprocessing version of the documents counted.")
    lab_waves.add_argument("--since", type=datetime.fromisoformat, default=datetime.fromisoformat("2026-10-14T00:00:00+07:00"),
                           help="Earliest publication time counted.")
    lab_waves.add_argument("--output", type=Path, required=True, help="Directory for waves.json and window-counts.csv.")
    lab_lifecycle = lab_commands.add_parser("lifecycle", help="Score a series' stored trend lifecycles against the events' waves.")
    lab_lifecycle.add_argument("--runs-file", type=Path, required=True, help="runs.jsonl of a series evaluated with `lab evaluate`.")
    lab_lifecycle.add_argument("--events", type=Path, required=True, help="Benchmark events JSON with reviewed `waves`.")
    lab_lifecycle.add_argument("--output", type=Path, required=True, help="Directory for waves.csv, events.csv and summary.json.")
    lab_lifecycle.add_argument("--replay", action="store_true",
                               help="Replay trend opening and lifecycle v2 in memory instead of scoring the stored trends.")
    lab_lifecycle.add_argument("--set", dest="overrides", action="append", default=[], metavar="KEY=VALUE",
                               help="Lifecycle parameter override for --replay, e.g. end_peak_fraction=0.2 (repeatable).")
    lab_lifecycle.add_argument("--trend-namespace", default=None,
                               help="Score the stored trends of this namespace (a `lab evaluate --set topic_namespace=...`).")
    lab_lifecycle.add_argument("--grid", action="store_true", help="With --replay, also score every setting of the v2 grid into grid.csv.")
    lab_lifecycle.add_argument("--split-at", type=datetime.fromisoformat, default=None,
                               help="Also score runs up to and from this time into first-half/ and second-half/.")
    lab_run = lab_commands.add_parser("run", help="Replay SELECT_DOCUMENTS..MATCH_TOPICS in the lab with overrides and seeds.")
    lab_run.add_argument("--base-run", required=True, help="Pipeline run whose evaluation time and parameters are replayed.")
    lab_run.add_argument("--name", required=True, help="Experiment name; results go to <output>/<name>/.")
    lab_run.add_argument("--set", dest="overrides", action="append", default=[], metavar="KEY=VALUE",
                         help="Parameter override, JSON value, dotted keys for nested groups (repeatable).")
    lab_run.add_argument("--seeds", default="", help="Comma-separated seeds, e.g. 42,43,44; empty keeps the base seed.")
    lab_run.add_argument("--version", default="", help="Document version to select; default: this worker's version.")
    lab_run.add_argument("--allow-embed", action="store_true", help="Encode documents without a vector (calls Modal).")
    lab_run.add_argument("--analyze", action="store_true", help="Also run ANALYZE_TOPICS (calls the LLM).")
    lab_run.add_argument("--output", type=Path, required=True, help="Directory holding experiment folders and the UMAP cache.")
    lab_run.add_argument("--from", dest="series_from", type=datetime.fromisoformat,
                         help="Backtest series: first evaluation time (ISO with zone); replaces the base run's time.")
    lab_run.add_argument("--to", dest="series_to", type=datetime.fromisoformat, help="Backtest series: last evaluation time.")
    lab_run.add_argument("--step-hours", type=int, default=6, help="Backtest series: hours between evaluation times.")
    promote = commands.add_parser("promote-namespace", help="Promote a validated backtest namespace to live (plan v0.9.18).")
    promote.add_argument("--namespace", required=True, help="Backtest namespace to promote to live (namespace: None).")
    promote.add_argument("--archive", default=None, help="Archive namespace for current live data; default: archive-<UTC>.")
    promote.add_argument("--confirm-database", required=True, help="Must match PROCESSOR_MONGODB_DATABASE.")
    promote.add_argument("--dry-run", action="store_true", help="Report document counts without modifying MongoDB.")
    rollback = commands.add_parser("rollback-namespace", help="Restore an archived namespace back to live (plan v0.9.18).")
    rollback.add_argument("--archive", required=True, help="Archive namespace to restore as live.")
    rollback.add_argument("--displaced", default=None, help="Namespace to move current live data into; default: rollback-<UTC>.")
    rollback.add_argument("--confirm-database", required=True, help="Must match PROCESSOR_MONGODB_DATABASE.")
    rollback.add_argument("--dry-run", action="store_true", help="Report document counts without modifying MongoDB.")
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
    if args.command == "backfill-cluster-map":
        from trend_processor.cluster_map_admin import (
            backfill_cluster_map,
            upgrade_cluster_map_projections,
        )
        from trend_processor.config import Settings
        from trend_processor.storage.mongo import connect
        try:
            settings = Settings.from_env()
            with connect(settings.mongo) as client:
                if args.update_projections:
                    if args.replay_stages:
                        raise ValueError("updating projections cannot replay clustering")
                    result = upgrade_cluster_map_projections(client[settings.mongo.database], settings, args.run_id)
                else:
                    result = backfill_cluster_map(client[settings.mongo.database], settings, args.run_id,
                                                  replay_stages=args.replay_stages, projection=args.projection)
            print(json.dumps({"run_id": args.run_id, "sampled_documents": result["sampled_documents"],
                              "lineage_available": result["lineage_available"]}))
            return EXIT_OK
        except Exception:
            logger.exception("cluster map backfill failed", extra={"run_id": args.run_id})
            return EXIT_FAILED
    if args.command == "preprocess-jsonl":
        return _preprocess_jsonl(args)
    if args.command == "replay-jsonl":
        return _replay_jsonl(args)
    if args.command == "backtest":
        return _backtest(args)
    if args.command == "lab":
        return _lab(args)
    if args.command == "import-transcripts":
        return _import_transcripts(args)
    if args.command in ("backfill-embedding-model", "embed-corpus", "rekey-topics"):
        return _embedding_admin(args)
    if args.command == "backfill-proposal-namespace":
        return _backfill_proposal_namespace(args)
    if args.command in ("promote-namespace", "rollback-namespace"):
        return _promote_admin(args)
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


def _promote_admin(args: argparse.Namespace) -> int:
    """Promote a validated backtest namespace to live or roll back an archive namespace (plan v0.9.18).

    Args:
        args: Parsed `promote-namespace` or `rollback-namespace` arguments.

    Returns:
        0 success, 1 MongoDB or active-run failure, 2 invalid input or unconfirmed database.
    """

    from trend_processor.config import Settings
    from trend_processor.promote import promote_namespace, rollback_namespace
    from trend_processor.storage.mongo import connect

    try:
        settings = Settings.from_env()
        if args.confirm_database != settings.mongo.database:
            raise ValueError(f"--confirm-database {args.confirm_database!r} does not match the configured database "
                             f"{settings.mongo.database!r}")
    except ValueError as error:
        logger.error("invalid promote command: %s", error)
        return EXIT_INVALID
    try:
        with connect(settings.mongo) as client:
            db = client[settings.mongo.database]
            if args.command == "promote-namespace":
                result = promote_namespace(db, args.namespace, archive_namespace=args.archive, dry_run=args.dry_run)
            else:
                result = rollback_namespace(db, args.archive, displaced_namespace=args.displaced, dry_run=args.dry_run)
    except ValueError as error:
        logger.error("invalid promote request: %s", error)
        return EXIT_INVALID
    except Exception:
        logger.exception("promote command failed", extra={"command": args.command})
        return EXIT_FAILED
    _print({"command": args.command, "database": settings.mongo.database, "result": result})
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


def _backtest(args: argparse.Namespace) -> int:
    """Drive EVALUATE runs through the Backend and export results; MongoDB export uses PROCESSOR_MONGODB_* settings."""

    from datetime import timedelta

    from trend_processor.backtest import (
        HttpBackend,
        evaluation_times,
        export_observations,
        run_backtest,
        write_csv,
    )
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
        rows = run_backtest(HttpBackend(args.server, token=os.environ.get("SERVER_SERVICE_TOKEN", "").strip()), times)
        write_csv(args.output / "runs.csv", rows)
        with connect(settings.mongo) as client:
            exported = export_observations(client[settings.mongo.database], [row["run_id"] for row in rows], args.output)
    except Exception:
        logger.exception("backtest failed")
        return EXIT_FAILED
    completed = sum(row["status"] == "COMPLETED" for row in rows)
    _print({"evaluations": len(rows), "completed": completed, "planned": len(times), **exported, "output": str(args.output)})
    return EXIT_OK if completed == len(times) else EXIT_FAILED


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


def _lab(args: argparse.Namespace) -> int:
    """Copy data into the lab or replay Processing there; reads PROCESSOR_MONGODB_* and LAB_MONGODB_URI."""

    from trend_processor.config import Settings
    from trend_processor.lab import (
        CachingReducer,
        LabRunOptions,
        build_documents,
        evaluate_runs,
        evaluation_series,
        import_embeddings,
        import_transcripts,
        lab_settings,
        lab_target,
        ocr_items,
        parse_overrides,
        run_experiment,
        series_overrides,
        snapshot,
    )
    from trend_processor.steps.base import StepError

    try:
        settings = Settings.from_env()
        target = lab_target(settings.mongo, os.environ)
        if args.lab_command == "snapshot":
            _print({"copied": snapshot(settings.mongo, target)})
            return EXIT_OK
        if args.lab_command == "import-embeddings":
            from trend_processor.processing.embedding import identity_of

            if settings.embedding is None:
                raise ValueError("EMBEDDING_* settings are required to know which vectors to import")
            _print({"embeddings": import_embeddings(target, settings.mongo, identity_of(settings.embedding).key)})
            return EXIT_OK
        if args.lab_command == "ocr":
            preferred = [json.loads(line)["content_item_id"] for line in args.items_file.read_text(encoding="utf-8").splitlines()
                         if line.strip()] if args.items_file else []
            _print({"ocr": ocr_items(lab_settings(settings, target), args.base_run, limit=args.limit, item_ids=preferred)})
            return EXIT_OK
        if args.lab_command == "import-transcripts":
            _print({"transcripts": import_transcripts(lab_settings(settings, target), args.file)})
            return EXIT_OK
        if args.lab_command == "evaluate":
            run_ids = [json.loads(line)["run_id"] for line in args.runs_file.read_text(encoding="utf-8").splitlines() if line.strip()]
            records = evaluate_runs(lab_settings(settings, target), run_ids, parse_overrides(args.overrides), analyze=args.analyze,
                                    analyze_trends=not args.skip_trend_analysis)
            llm = [record["analysis"] for record in records if record["analysis"]]
            _print({"runs": len(records), "trends_created": sum(record["counts"].get("trends_created", 0) for record in records),
                    "topics_analyzed": sum(counts.get("topics_analyzed", 0) for counts in llm),
                    "llm_input_tokens": sum(counts.get("llm_input_tokens", 0) for counts in llm),
                    "llm_output_tokens": sum(counts.get("llm_output_tokens", 0) for counts in llm),
                    "last": records[-1] if records else None})
            return EXIT_OK
        if args.lab_command == "detect":
            return _lab_detect(args, lab_settings(settings, target))
        if args.lab_command == "rematch":
            # A pipeline series is only read: the replay writes nothing to MongoDB.
            return _lab_rematch(args, settings if args.pipeline_series else lab_settings(settings, target))
        if args.lab_command == "view":
            return _lab_view(args, lab_settings(settings, target))
        if args.lab_command == "drift":
            # Reads the pipeline database only.
            return _lab_drift(args, settings)
        if args.lab_command == "waves":
            return _lab_waves(args, lab_settings(settings, target))
        if args.lab_command == "lifecycle":
            return _lab_lifecycle(args, lab_settings(settings, target))
        if args.lab_command == "build":
            _print({"version": args.version, "built": build_documents(lab_settings(settings, target), args.base_run, args.version,
                                                                      since=args.since)})
            return EXIT_OK
        seeds = tuple(int(seed) for seed in args.seeds.split(",") if seed.strip())
        times: list[datetime | None] = [None]
        overrides = parse_overrides(args.overrides)
        if args.series_from or args.series_to:
            if not (args.series_from and args.series_to):
                raise ValueError("--from and --to go together")
            times = list(evaluation_series(args.series_from, args.series_to, timedelta(hours=args.step_hours)))
            overrides = series_overrides(overrides, args.name)
        options = [LabRunOptions(base_run=args.base_run, name=args.name, seeds=seeds, overrides=overrides,
                                 version=args.version, allow_embed=args.allow_embed, analyze=args.analyze, evaluated_at=moment)
                   for moment in times]
        folder = args.output / args.name
        folder.mkdir(parents=True, exist_ok=False)
    except (ValueError, FileExistsError, FileNotFoundError) as error:
        logger.error("invalid lab input: %s", error)
        return EXIT_INVALID
    reducer = CachingReducer(args.output / "umap-cache")
    records: list[dict] = []
    # A series takes hours: write each run as it finishes, so a failure keeps the runs already done.
    with (folder / "runs.jsonl").open("w", encoding="utf-8") as handle:
        try:
            for option in options:
                for record in run_experiment(lab_settings(settings, target), option, reducer):
                    records.append(record)
                    handle.write(json.dumps(record, ensure_ascii=False) + "\n")
                    handle.flush()
        except (ValueError, StepError) as error:
            logger.error("lab run failed after %d runs: %s", len(records), error)
            return EXIT_FAILED
        except Exception:
            logger.exception("lab run failed after %d runs", len(records))
            return EXIT_FAILED
    _print({"name": args.name, "runs": [record["run_id"] for record in records], "umap_cache": {"hits": reducer.hits, "misses": reducer.misses},
            "output": str(folder)})
    return EXIT_OK


def _series_times(db: object, runs_file: Path) -> tuple[list[str], list[datetime]]:
    """Return the run IDs of a runs file and their evaluation times, ascending."""

    run_ids = [json.loads(line)["run_id"] for line in runs_file.read_text(encoding="utf-8").splitlines() if line.strip()]
    times = sorted(row["evaluated_at"] for row in db["pipeline_runs"].find({"_id": {"$in": run_ids}}, {"evaluated_at": 1}))
    return run_ids, [time if time.tzinfo else time.replace(tzinfo=timezone.utc) for time in times]


def _lab_waves(args: argparse.Namespace, settings: object) -> int:
    """Propose the waves of every benchmark event and write them with the window counts behind them."""

    from trend_processor.backtest import write_csv
    from trend_processor.detection_backtest import load_events
    from trend_processor.lifecycle_backtest import WINDOW, propose_waves, window_counts
    from trend_processor.storage.mongo import connect

    events, _ = load_events(args.events)
    with connect(settings.mongo) as client:
        db = client[settings.mongo.database]
        _, times = _series_times(db, args.runs_file)
        if not times:
            logger.error("no runs found for %s", args.runs_file)
            return EXIT_INVALID
        counts, totals = window_counts(db, events, version=args.version, anchor=times[0], since=args.since, until=times[-1])
    data_end = times[-1] - WINDOW
    proposals = {event.id: [{"start": wave.start.astimezone(DISPLAY_ZONE).isoformat(), "peak": wave.peak.astimezone(DISPLAY_ZONE).isoformat(),
                             "end": wave.end.astimezone(DISPLAY_ZONE).isoformat() if wave.end else None}
                            for wave in propose_waves(counts.get(event.id, {}), totals, onset=event.start, data_end=data_end)]
                 for event in events if event.start}
    args.output.mkdir(parents=True, exist_ok=True)
    (args.output / "waves.json").write_text(json.dumps(proposals, ensure_ascii=False, indent=2), encoding="utf-8")
    write_csv(args.output / "window-counts.csv",
              [{"window_start": window.astimezone(DISPLAY_ZONE).isoformat(), "total": totals[window],
                **{event.id: counts.get(event.id, {}).get(window, 0) for event in events}} for window in sorted(totals)])
    _print({"waves": proposals, "output": str(args.output)})
    return EXIT_OK


def _lab_lifecycle(args: argparse.Namespace, settings: object) -> int:
    """Score trend lifecycles of a series against the events' reviewed waves: stored trends, or a v2 replay."""

    import itertools

    from trend_processor.backtest import write_csv
    from trend_processor.detection_backtest import load_events, load_series
    from trend_processor.lab import parse_overrides
    from trend_processor.lifecycle_backtest import (
        LIFECYCLE_GRID,
        load_trend_paths,
        load_waves,
        replay_lifecycle,
        restrict,
        score_lifecycle,
    )
    from trend_processor.storage.mongo import connect

    events, share = load_events(args.events)
    waves = load_waves(args.events)
    if not waves:
        logger.error("no event in %s has waves", args.events)
        return EXIT_INVALID
    with connect(settings.mongo) as client:
        db = client[settings.mongo.database]
        run_ids, times = _series_times(db, args.runs_file)
        if not times:
            logger.error("no runs found for %s", args.runs_file)
            return EXIT_INVALID
        series = load_series(db, run_ids, events, share)
        stored = None if args.replay else load_trend_paths(db, series, args.trend_namespace)
    parts = {"full": (times[0], times[-1])}
    if args.split_at:
        split = args.split_at.astimezone(timezone.utc)
        parts |= {"first-half": (times[0], split), "second-half": (split, times[-1])}

    def lifecycle_params(overrides: dict) -> object:
        """Return the series' lifecycle parameters in v2 mode with overrides."""

        return series[0].params.lifecycle.model_copy(update={"mode": "v2", **overrides})

    def score_parts(paths: list) -> dict[str, tuple[list, list, dict]]:
        """Score each part of the series."""

        return {name: score_lifecycle(*restrict(waves, paths, since, until), until) for name, (since, until) in parts.items()}

    paths = stored if stored is not None else replay_lifecycle(series, lifecycle_params(parse_overrides(args.overrides)))
    scored = score_parts(paths)
    for name, (wave_rows, event_rows, summary) in scored.items():
        folder = args.output if len(parts) == 1 else args.output / name
        folder.mkdir(parents=True, exist_ok=True)
        write_csv(folder / "waves.csv", wave_rows)
        write_csv(folder / "events.csv", event_rows)
        (folder / "summary.json").write_text(json.dumps(summary, ensure_ascii=False, indent=2), encoding="utf-8")
    write_csv(args.output / "trends.csv", [{"trend_id": path.trend_id, "event": path.event,
                                            "statuses": " ".join(f"{time.astimezone(DISPLAY_ZONE):%d/%m %H}h:{status}"
                                                                 for time, status in path.statuses)} for path in paths])
    if args.replay and args.grid:
        rows = []
        for values in itertools.product(*LIFECYCLE_GRID.values()):
            setting = dict(zip(LIFECYCLE_GRID, values, strict=True))
            for name, (_, _, summary) in score_parts(replay_lifecycle(series, lifecycle_params(setting))).items():
                rows.append({**setting, "part": name, **summary})
        write_csv(args.output / "grid.csv", rows)
    _print({"summary": {name: summary for name, (_, _, summary) in scored.items()}, "output": str(args.output)})
    return EXIT_OK


def _lab_view(args: argparse.Namespace, settings: object) -> int:
    """Write the static HTML page of a lab series' topics and trends."""

    from trend_processor.lab_view import load_view, render_view
    from trend_processor.storage.mongo import connect

    run_ids = [json.loads(line)["run_id"] for line in args.runs_file.read_text(encoding="utf-8").splitlines() if line.strip()]
    name = args.name or args.runs_file.parent.name
    with connect(settings.mongo) as client:
        try:
            view = load_view(client[settings.mongo.database], name, run_ids, args.trend_namespace)
        except ValueError as error:
            logger.error("cannot render %s: %s", args.runs_file, error)
            return EXIT_INVALID
    args.output.parent.mkdir(parents=True, exist_ok=True)
    args.output.write_text(render_view(view), encoding="utf-8")
    _print({"series": name, "runs": len(view.run_times), "topics": len(view.topics), "trends": len(view.trends),
            "output": str(args.output)})
    return EXIT_OK


def _lab_drift(args: argparse.Namespace, settings: object) -> int:
    """Write per-run story signals of a series' trends and, per closing rule, when each trend would close."""

    from trend_processor.backtest import write_csv
    from trend_processor.drift_lab import drift_close_hours, load_trend_stories
    from trend_processor.storage.mongo import connect

    labels = json.loads(args.labels.read_text(encoding="utf-8")) if args.labels else []
    with connect(settings.mongo) as client:
        stories = load_trend_stories(client[settings.mongo.database], args.pipeline_series, labels)
    args.output.mkdir(parents=True, exist_ok=True)
    write_csv(args.output / "points.csv", [
        {"trend_id": story.trend_id, "title": story.title, "expect": story.expect, "evaluated_at": point.evaluated_at.isoformat(),
         "hours": round(point.hours, 1), "members": point.members, "item_share": round(point.item_share, 3),
         "story_cos": None if point.story_cos is None else round(point.story_cos, 3), "scope": point.scope}
        for story in stories for point in story.points])
    rules = [(None, 1, True, "latest"), (None, 1, True, "confident")] + [(cos, confirm, general, "latest") for cos, confirm, general in [(float(cos), int(confirm), general) for cos in args.min_cos.split(",") if cos.strip()
                                 for confirm in args.confirm.split(",") if confirm.strip() for general in (False, True)]]
    rows = []
    for story in stories:
        stored_hours = None if story.closed_at is None else round((story.closed_at - story.opened_at).total_seconds() / 3600, 1)
        row = {"trend_id": story.trend_id, "title": story.title, "expect": story.expect, "status": story.status,
               "scope_before_open": story.scope_before_open, "container_confident": story.container_confident,
               "stored_close_hours": stored_hours,
               "min_story_cos": min((p.story_cos for p in story.points if p.story_cos is not None and p.hours > 0), default=None)}
        for cos, confirm, general, container in rules:
            name = (("general" if container == "latest" else "general-confident") if cos is None
                    else f"cos<{cos:g}x{confirm}" + ("+general" if general else ""))
            hours = drift_close_hours(story, min_cos=cos, general_container=general, confirm=confirm, container_rule=container)
            row[name] = None if hours is None else round(hours, 1)
        rows.append(row)
    write_csv(args.output / "rules.csv", rows)
    _print({"trends": len(stories), "labelled": sum(story.expect is not None for story in stories), "output": str(args.output),
            "trends_detail": [{key: row[key] for key in ("title", "expect", "status", "scope_before_open", "min_story_cos")}
                              for row in rows]})
    return EXIT_OK


def _lab_rematch(args: argparse.Namespace, settings: object) -> int:
    """Replay MATCH_TOPICS with each matching setting over a finished series and write continuity and matching reports."""

    from trend_processor.backtest import write_csv
    from trend_processor.detection_backtest import (
        load_events,
        load_series,
        match_quality,
        topic_continuity,
    )
    from trend_processor.rematch import (
        RematchSetting,
        assignment_rows,
        borrowed_scopes,
        detected_topics,
        event_metrics,
        load_clusters,
        rematch_detail,
        topic_metrics,
        with_scopes,
    )
    from trend_processor.sticky import (
        GuardSetting,
        StickySetting,
        guard_setting,
        guarded_replay,
        load_outliers,
        merge_events,
        row_topic_metrics,
        sticky_replay,
        stored_rows,
    )
    from trend_processor.storage.mongo import connect

    def numbers(raw: str) -> list[float]:
        """Parse a comma-separated list of numbers."""

        return [float(part) for part in raw.split(",") if part.strip()]

    def optional(raw: str) -> list[float | None]:
        """Parse a comma-separated list of numbers where `none` means the knob is off."""

        return [None if part.strip().lower() == "none" else float(part) for part in raw.split(",") if part.strip()] or [None]

    unions = [part.strip().lower() != "no" for part in args.join_union.split(",") if part.strip()] or [True]
    owners = [part.strip().lower() for part in args.owners.split(",") if part.strip()] or ["id"]
    if any(owner not in {"id", "recent", "oldest"} for owner in owners):
        logger.error("--owners takes id, recent and/or oldest")
        return EXIT_INVALID
    shared = [RematchSetting("shared_items", min_overlap=overlap, join_overlap=join, supersede_share=supersede, anchor_min=anchor,
                             join_min_cos=join_cos, join_union=union, owner=owner)
              for owner in owners
              for overlap in numbers(args.min_overlaps) for join in optional(args.join_overlaps)
              for supersede in optional(args.supersede_shares) for anchor in optional(args.anchors)
              for join_cos in optional(args.join_cos) for union in unions
              if join is not None or (join_cos is None and union)]
    keep = [part.strip().lower() != "no" for part in args.sticky_outliers.split(",") if part.strip()] or [True]
    sticky = [StickySetting(share, keep_outliers=outliers) for share in optional(args.sticky) if share is not None for outliers in keep]
    guards = [guard_setting(part, owner) for owner in owners
              for part in args.guards.split(",") if part.strip() and part.strip().lower() != "none"]
    settings_to_try = ([RematchSetting("centroid", threshold=value) for value in numbers(args.thresholds)] + shared + sticky + guards
                       + (["stored"] if args.stored else []))
    if not settings_to_try:
        logger.error("give at least one threshold or min overlap")
        return EXIT_INVALID
    events, share = load_events(args.events)
    summary, event_rows, text_matches = [], [], {}
    with connect(settings.mongo) as client:
        db = client[settings.mongo.database]
        if args.pipeline_series:
            series_doc = db["backtest_series"].find_one({"name": args.pipeline_series}, projection={"run_ids": 1})
            if series_doc is None:
                logger.error("no backtest series named %s", args.pipeline_series)
                return EXIT_INVALID
            run_ids = list(series_doc["run_ids"])
        else:
            run_ids = [json.loads(line)["run_id"] for line in args.runs_file.read_text(encoding="utf-8").splitlines() if line.strip()]
        stored = load_clusters(db, run_ids)
        if not stored:
            logger.error("no clusters found for %s", args.pipeline_series or args.runs_file)
            return EXIT_INVALID
        scopes = borrowed_scopes(db, run_ids) if args.pipeline_series else None
        outliers = load_outliers(db, run_ids) if sticky else {}
        for setting in settings_to_try:
            if setting == "stored":
                rows = stored_rows(db, run_ids)
                metrics = row_topic_metrics(stored, rows)
                joined, superseded, new_items, contested = None, 0, None, None
            elif isinstance(setting, GuardSetting):
                guard_result = guarded_replay(stored, setting)
                rows, metrics = guard_result.rows, row_topic_metrics(stored, guard_result.rows)
                joined, superseded, new_items = None, 0, None
                contested = sum(guard_result.guarded_clusters.values())
            elif isinstance(setting, StickySetting):
                sticky_result = sticky_replay(stored, setting, outliers)
                rows, metrics = sticky_result.rows, row_topic_metrics(stored, sticky_result.rows)
                joined, superseded = None, 0
                new_items = sum(sticky_result.new_items_joined.values())
                contested = sum(sticky_result.contested_clusters.values())
            else:
                replay = rematch_detail(stored, setting)
                rows, metrics = assignment_rows(stored, replay.assigned), topic_metrics(stored, replay.assigned)
                joined, superseded, contested, new_items = sum(replay.joined.values()), len(replay.superseded), None, None
            merges = merge_events(stored, rows)
            series = load_series(db, run_ids, events, share, rows_by_run=rows, text_matches=text_matches)
            if scopes is not None:
                series = with_scopes(series, rows, scopes)
            continuity, matching = topic_continuity(series, events), match_quality(series)
            per_event = event_metrics(series, events)
            detected = detected_topics(series, events)
            name = setting if isinstance(setting, str) else setting.name
            folder = args.output / name.replace(":", "_").replace("=", "-").replace(",", "_")
            folder.mkdir(parents=True, exist_ok=True)
            write_csv(folder / "continuity.csv", continuity)
            write_csv(folder / "matching.csv", matching)
            write_csv(folder / "events.csv", per_event)
            write_csv(folder / "merges.csv", merges)
            after_own = [row["changes_after_own_topic"] for row in continuity if row["changes_after_own_topic"] is not None]
            overlaps = [row["median_overlap"] for row in matching if row["median_overlap"] is not None]
            main_topics = {row["event"]: row["main_topics"] for row in continuity}
            for row in per_event:
                event_rows.append({"setting": name, **row, "main_topics": main_topics.get(row["event"]),
                                   "detected_topics": detected["per_event"].get(row["event"], 0),
                                   "first_detection_hours": detected["first_detection_hours"].get(row["event"])})
            summary.append({"setting": name, "runs": len(series),
                            **metrics,
                            "new_topics": sum(row["new"] for row in matching),
                            "joined_clusters": joined, "superseded": superseded,
                            "merge_clusters": len(merges), "swallowed_topics": sum(event["swallowed"] for event in merges),
                            "contested_clusters": contested, "new_items_joined": new_items,
                            "suspect_links": sum(row["suspect_links"] for row in matching),
                            "median_overlap": round(statistics.median(overlaps), 3) if overlaps else None,
                            "main_topic_changes": sum(row["main_topic_changes"] for row in continuity),
                            "changes_after_own_topic": sum(after_own),
                            "events_broken_after_own_topic": sum(1 for value in after_own if value),
                            "detected_topics": detected["detected_topics"], "detected_unmatched": detected["unmatched"]})
    args.output.mkdir(parents=True, exist_ok=True)
    write_csv(args.output / "summary.csv", summary)
    write_csv(args.output / "events.csv", event_rows)
    _print({"settings": summary, "output": str(args.output)})
    return EXIT_OK


def _lab_detect(args: argparse.Namespace, settings: object) -> int:
    """Score the old rule, BERTrend and the new detector grid on a lab series and write the report."""

    from trend_processor.detection_backtest import (
        GRIDS,
        evaluate_series,
        load_events,
        load_series,
        match_quality,
        pick_best,
        scope_audit,
        topic_continuity,
        write_report,
    )
    from trend_processor.storage.mongo import connect

    run_ids = [json.loads(line)["run_id"] for line in args.runs_file.read_text(encoding="utf-8").splitlines() if line.strip()]
    events, share = load_events(args.events)
    with connect(settings.mongo) as client:
        runs = load_series(client[settings.mongo.database], run_ids, events, share)
    if not runs:
        logger.error("no lab runs found for %s", args.runs_file)
        return EXIT_INVALID
    parts = {"": runs}
    if args.split_at is not None:
        if args.split_at.tzinfo is None:
            logger.error("--split-at needs a timezone")
            return EXIT_INVALID
        parts = {"full": runs, "first-half": [run for run in runs if run.evaluated_at <= args.split_at],
                 "second-half": [run for run in runs if run.evaluated_at >= args.split_at]}
    report = {}
    for part, series in parts.items():
        summary, detail = evaluate_series(series, events, GRIDS[args.grid])
        best = pick_best(summary, args.budget)
        continuity = topic_continuity(series, events)
        matching = match_quality(series)
        output = args.output / part if part else args.output
        write_report(output, summary, detail, best, args.budget, audit=scope_audit(series, detail), continuity=continuity,
                     matching=matching)
        report[part or "series"] = {"runs": len(series), "from": series[0].evaluated_at.isoformat() if series else None,
                                    "to": series[-1].evaluated_at.isoformat() if series else None, "best_new": best,
                                    "reference": [row for row in summary if row["detector"] in ("old", "bertrend")],
                                    "scope": [row for row in summary if row["detector"].startswith("scope:")],
                                    "continuity": continuity,
                                    "matching": {"suspect_links": sum(row["suspect_links"] for row in matching),
                                                 "new_topics": sum(row["new"] for row in matching)},
                                    "output": str(output)}
    _print(report)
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
