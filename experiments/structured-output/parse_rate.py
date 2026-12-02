"""Count how often LLM calls return a complete answer that fits the schema (plan v0.9 P2).

The proposal asks for a "structured output parsing rate". Strict JSON schemas already guarantee the syntax,
so what can go wrong is a refusal or a truncated/empty answer. This script counts, per call site and call
type, the share of API calls that came back `OK`:

- ANALYZE_TOPICS: one Responses call (name, summary, lists) and Decisions answers `coherence`, `scope`.
- ANALYZE_TRENDS: one Responses call (title, summary, lists) and Decisions answers `sentiment`, `risk`.
- Keyword review: one Responses call; only run counters exist for failures (failed reviews are not stored).

Per-call outcomes come from the analysis history (`topic_analyses`, `trend_analyses`), which keeps one record
per analysis. Records with zero input tokens were served by `llm_analysis_cache` (which only stores complete
answers), so the API rate counts only records that spent tokens. Run counters of `pipeline_runs` are
reported next to it as a cross-check. Read only. Run inside the processor container:

    python parse_rate.py --namespace live --namespace bt-66k-v08-episode --output /tmp/parse-rate.json
"""

from __future__ import annotations

import argparse
import json
import logging
import sys
from collections import Counter
from collections.abc import Iterable, Mapping
from dataclasses import dataclass
from datetime import datetime, timezone

logging.basicConfig(level=logging.INFO, format='{"time":"%(asctime)s","level":"%(levelname)s","msg":"%(message)s"}')
logger = logging.getLogger("parse_rate")

LIVE = "live"
ALL = "all"
STATUSES = ("OK", "REFUSED", "INCOMPLETE")
RUN_COUNTERS = ("topics_analyzed", "topics_refused", "topics_incomplete", "trends_analyzed", "trends_refused",
                "trends_incomplete", "keyword_proposals_reviewed", "keyword_reviews_failed", "llm_cache_hits")


@dataclass(frozen=True)
class Site:
    """One LLM call site whose analyses are kept in a history collection.

    Attributes:
        step: Pipeline step name used in the report.
        collection: History collection with one record per analysis.
        judgements: Decisions question name -> history field holding its chosen answer.
    """

    step: str
    collection: str
    judgements: Mapping[str, str]


TOPIC_SITE = Site("ANALYZE_TOPICS", "topic_analyses", {"coherence": "coherence", "scope": "scope"})
TREND_SITE = Site("ANALYZE_TRENDS", "trend_analyses", {"sentiment": "sentiment_choice", "risk": "risk"})


def paid(record: Mapping[str, object]) -> bool:
    """Return whether the analysis spent input tokens, i.e. reached the API instead of the cache.

    Args:
        record: History record.

    Returns:
        True for an API call; False for a cache hit or a record without usage.
    """

    usage = record.get("usage") or {}
    return int(usage.get("input_tokens") or 0) > 0


def call_outcomes(record: Mapping[str, object], site: Site) -> list[tuple[str, str, str | None]]:
    """Split one analysis into the outcome of each call it made.

    Records written before the history kept `judgement_status` only have the chosen answer; a missing answer
    means the judgement was refused (a refused or missing Decisions answer is stored without a choice).

    Args:
        record: History record.
        site: Call site the record belongs to.

    Returns:
        `(call, status, incomplete_reason)` for the Responses call, then one per Decisions question.
    """

    outcomes = [(f"{site.step} responses", str(record.get("description_status") or "MISSING"), record.get("incomplete_reason"))]
    statuses = record.get("judgement_status") or {}
    # Stored statuses list every question actually asked (`on_story` only for trends with a locked story).
    questions = list(dict.fromkeys([*site.judgements, *statuses])) if statuses else list(site.judgements)
    for question in questions:
        field = site.judgements.get(question)
        status = statuses.get(question) or ("OK" if field and record.get(field) is not None else "REFUSED")
        outcomes.append((f"{site.step} decisions.{question}", str(status), None))
    return outcomes


def tally(records: Iterable[Mapping[str, object]], site: Site) -> dict[str, dict]:
    """Count call outcomes of a site's history records.

    Args:
        records: History records of one namespace.
        site: Call site.

    Returns:
        Call name -> `{"api": counts, "all": counts, "incomplete_reasons": {...}}`, where each counts mapping has
        `calls`, one key per status and `ok_rate`; `api` counts only records that reached the API.
    """

    counts: dict[str, dict[str, Counter]] = {}
    reasons: dict[str, Counter] = {}
    for record in records:
        scopes = ("api", "all") if paid(record) else ("all",)
        for call, status, reason in call_outcomes(record, site):
            entry = counts.setdefault(call, {"api": Counter(), "all": Counter()})
            for scope in scopes:
                entry[scope][status] += 1
            if status == "INCOMPLETE" and "api" in scopes:
                reasons.setdefault(call, Counter())[reason or "unknown"] += 1
    return {call: {"api": summarize(entry["api"]), "all": summarize(entry["all"]),
                   "incomplete_reasons": dict(reasons.get(call, {}))} for call, entry in counts.items()}


def summarize(counter: Counter) -> dict[str, object]:
    """Turn a status counter into totals and the OK rate.

    Args:
        counter: Status -> number of calls.

    Returns:
        `calls`, one key per known status (other statuses kept as they are) and `ok_rate` (None when empty).
    """

    calls = sum(counter.values())
    summary: dict[str, object] = {"calls": calls, **{status: counter.get(status, 0) for status in STATUSES}}
    summary.update({status: n for status, n in counter.items() if status not in STATUSES})
    summary["ok_rate"] = round(counter.get("OK", 0) / calls, 6) if calls else None
    return summary


def run_counters(runs: Iterable[Mapping[str, object]]) -> dict[str, int]:
    """Sum the outcome counters of the latest completed attempt of every step, over runs.

    Args:
        runs: `pipeline_runs` documents.

    Returns:
        Counter name -> total, for `RUN_COUNTERS` plus `runs`; counters include cache hits.
    """

    totals = Counter({"runs": 0})
    for run in runs:
        totals["runs"] += 1
        # Mongo keeps a flat `steps` list; the server API groups the same steps under `stages`.
        steps = list(run.get("steps") or []) + [step for stage in run.get("stages") or [] for step in stage.get("steps") or []]
        for step in steps:
            completed = [attempt for attempt in step.get("attempts") or [] if attempt.get("status") == "COMPLETED"]
            if not completed:
                continue
            for name, value in (completed[-1].get("counts") or {}).items():
                if name in RUN_COUNTERS:
                    totals[name] += int(value or 0)
    return dict(totals)


def namespace_filter(namespace: str, field: str) -> dict:
    """Build the Mongo filter selecting one namespace (`live` means no namespace).

    Args:
        namespace: Series name, `live`, or `all` (every namespace and live data together).
        field: Namespace field of the collection.

    Returns:
        Mongo filter.
    """

    if namespace == LIVE:
        return {"$or": [{field: None}, {field: {"$exists": False}}]}
    if namespace == ALL:
        return {}
    return {field: namespace}


def render_markdown(report: Mapping[str, object]) -> str:
    """Render the report as markdown tables, one per namespace.

    Args:
        report: Output of `build_report`.

    Returns:
        Markdown text.
    """

    lines = []
    for namespace, data in report["namespaces"].items():
        lines += [f"### {namespace}", "", "| Lời gọi | Gọi API | OK | REFUSED | INCOMPLETE | Tỷ lệ OK | Tính cả cache |",
                  "|---|---|---|---|---|---|---|"]
        for call, entry in data["calls"].items():
            api, every = entry["api"], entry["all"]
            rate = f"{api['ok_rate']:.2%}" if api["ok_rate"] is not None else "–"
            lines.append(f"| {call} | {api['calls']} | {api['OK']} | {api['REFUSED']} | {api['INCOMPLETE']} | {rate} | {every['calls']} |")
            if entry["incomplete_reasons"]:
                lines.append(f"|  ↳ lý do INCOMPLETE | {entry['incomplete_reasons']} | | | | | |")
        counters = data["run_counters"]
        lines += ["", "Bộ đếm run (gồm cả cache hit): " + ", ".join(f"`{name}` {counters.get(name, 0)}" for name in ("runs", *RUN_COUNTERS)), ""]
    return "\n".join(lines)


def build_report(db: object, namespaces: list[str]) -> dict[str, object]:
    """Read history records and runs of each namespace and count the outcomes.

    Args:
        db: Processor database (pymongo `Database`).
        namespaces: Series names or `live`.

    Returns:
        JSON-serializable report.
    """

    report: dict[str, object] = {"generated_at": datetime.now(timezone.utc).isoformat(), "namespaces": {}}
    projection = {"description_status": 1, "incomplete_reason": 1, "judgement_status": 1, "usage": 1, "coherence": 1,
                  "scope": 1, "sentiment_choice": 1, "risk": 1, "prompt_version": 1, "model": 1}
    for namespace in namespaces:
        calls: dict[str, dict] = {}
        versions: Counter = Counter()
        for site in (TOPIC_SITE, TREND_SITE):
            records = list(db[site.collection].find(namespace_filter(namespace, "namespace"), projection=projection))
            versions.update(f"{record.get('model')} / {record.get('prompt_version')}" for record in records)
            calls.update(tally(records, site))
        runs = db["pipeline_runs"].find(namespace_filter(namespace, "parameters.topic_namespace"), projection={"steps": 1})
        report["namespaces"][namespace] = {"calls": calls, "run_counters": run_counters(runs), "model_prompt": dict(versions)}
        logger.info(f"namespace {namespace} counted: {sum(entry['all']['calls'] for entry in calls.values())} call outcomes")
    return report


def parse_args(argv: list[str]) -> argparse.Namespace:
    """Parse command-line options."""

    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--namespace", action="append", default=None,
                        help="Series name, `live` for live data or `all` for everything; repeatable (default: live).")
    parser.add_argument("--output", required=True, help="JSON report path.")
    return parser.parse_args(argv)


def main(argv: list[str]) -> int:
    """Count call outcomes for the requested namespaces, write the JSON report and print markdown tables.

    Returns:
        Process exit code.
    """

    import os

    from trend_processor.config import Settings
    from trend_processor.storage.mongo import connect

    args = parse_args(argv)
    settings = Settings.from_env(os.environ)
    with connect(settings.mongo) as client:
        report = build_report(client[settings.mongo.database], args.namespace or [LIVE])
    with open(args.output, "w", encoding="utf-8") as handle:
        json.dump(report, handle, ensure_ascii=False, indent=2)
    print(render_markdown(report))
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
