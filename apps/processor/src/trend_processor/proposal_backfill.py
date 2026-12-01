"""Give keyword proposals written before ADR-0038 the topic namespace of the run that created them.

Proposals used to be stored without a namespace, so backtest proposals reached the live approval queue. The
backfill reads `parameters.topic_namespace` of each proposal's `created_by_run_id` in `pipeline_runs` and adds
`namespace` (the series name, or null for a live run). It only adds the field: nothing is deleted, statuses and
revisions are kept, and proposals that already have the field are skipped, so running it twice changes nothing.
"""

from __future__ import annotations

import logging
from collections import Counter

from pymongo import UpdateMany
from pymongo.database import Database

from trend_processor.storage.processing import KEYWORD_PROPOSALS

logger = logging.getLogger("trend_processor.proposal_backfill")

RUNS = "pipeline_runs"
LIVE = "(live)"


def backfill_proposal_namespace(db: Database, *, dry_run: bool = False) -> dict[str, object]:
    """Add `namespace` to proposals that lack it, from the namespace of their creating run.

    Args:
        db: Processor database holding `keyword_proposals` and `pipeline_runs`.
        dry_run: Count what would change without writing.

    Returns:
        `missing` proposals without the field, `updated` proposals written (0 in a dry run), `unknown_run`
        proposals whose run is not in `pipeline_runs` (left untouched), and `by_namespace` with the count per
        namespace (`(live)` for live runs) and per status.

    Raises:
        pymongo.errors.PyMongoError: A read or write failed.
    """

    missing = {"namespace": {"$exists": False}}
    proposals = list(db[KEYWORD_PROPOSALS].find(missing, projection={"created_by_run_id": 1, "status": 1}))
    run_ids = sorted({proposal.get("created_by_run_id") for proposal in proposals if proposal.get("created_by_run_id")})
    namespaces = {run["_id"]: (run.get("parameters") or {}).get("topic_namespace") or None
                  for run in db[RUNS].find({"_id": {"$in": run_ids}}, projection={"parameters.topic_namespace": 1})}
    by_namespace: Counter[str] = Counter()
    unknown = 0
    for proposal in proposals:
        run_id = proposal.get("created_by_run_id")
        if run_id not in namespaces:
            unknown += 1
            continue
        by_namespace[f"{namespaces[run_id] or LIVE} {proposal.get('status')}"] += 1
    updated = 0
    if not dry_run:
        writes = [UpdateMany({"created_by_run_id": run_id, **missing}, {"$set": {"namespace": namespace}})
                  for run_id, namespace in namespaces.items()]
        if writes:
            updated = db[KEYWORD_PROPOSALS].bulk_write(writes, ordered=False).modified_count
        logger.info("proposal namespaces backfilled", extra={"updated": updated, "unknown_run": unknown})
    return {"missing": len(proposals), "updated": updated, "unknown_run": unknown, "by_namespace": dict(sorted(by_namespace.items()))}
