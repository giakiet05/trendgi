"""Run the processor's current topic and trend prompts on dumped evidence (plan v0.9 3.4 step 6).

Reads the replay dump of `dump_inputs.py`, rebuilds each `TopicInput` / `TrendInput`, and calls the processor's
own OpenAI analyzers, so the output is exactly what ANALYZE_TOPICS / ANALYZE_TRENDS would store for that
evidence under the prompt versions of the code in the container. Nothing is written to MongoDB: the analysis
cache is bypassed and results go to a JSONL file only.

- Trends run in naming mode (no locked story), the evidence a trend's opening analysis sees, because that is
  where the title is written.
- Before any API call, each rebuilt input is compared with the dumped one; a mismatch stops the run, so every
  prompt version reads the same posts and metrics (a new version may render them differently).
- Item selection is deterministic: every trend, every topic that tracks a trend label, and a seeded sample of
  the other topics. Running another prompt version with the same arguments selects the same items.
- The output file is appended to and items already in it are skipped, so a failed run resumes without paying
  twice.

Run inside the processor container (it reads `OPENAI_API_KEY` and the `LLM_*` settings from its environment).
To run prompt code that is not in the image yet, copy the branch's `apps/processor/src` into the container and
put it first on `PYTHONPATH`; each output line records the prompt version that produced it.

    docker cp experiments/analysis-judge/run_prompts.py deploy-processor-1:/tmp/judge/run_prompts.py
    docker exec -w /tmp/judge deploy-processor-1 python run_prompts.py --inputs inputs.jsonl \
        --output outputs-current.jsonl --noise-sample 15 --dry-run
"""

from __future__ import annotations

import argparse
import json
import logging
import random
import re
import sys
import threading
from collections import Counter
from collections.abc import Callable, Iterable, Mapping, Sequence
from concurrent.futures import ThreadPoolExecutor, as_completed
from datetime import datetime
from typing import Any

logging.basicConfig(level=logging.INFO, format='{"time":"%(asctime)s","level":"%(levelname)s","msg":"%(message)s"}')
logger = logging.getLogger("run_prompts")

SAMPLE_SEED = 20261202
_ISO_DATETIME = re.compile(r"^\d{4}-\d{2}-\d{2}T\d{2}:\d{2}(:\d{2}(\.\d+)?)?([+-]\d{2}:\d{2}|Z)?$")


def revive(value: Any) -> Any:
    """Turn ISO 8601 datetime strings of a dumped input back into datetimes, recursively.

    `dump_inputs.to_json` wrote every datetime as an ISO string; day labels such as `03/11` do not match and stay
    strings.
    """

    if isinstance(value, str) and _ISO_DATETIME.match(value):
        return datetime.fromisoformat(value)
    if isinstance(value, Mapping):
        return {key: revive(item) for key, item in value.items()}
    if isinstance(value, list):
        return [revive(item) for item in value]
    return value


def select_items(records: Sequence[Mapping[str, Any]], noise_sample: int, seed: int = SAMPLE_SEED) -> list[Mapping[str, Any]]:
    """Pick the items to run: every trend, every labeled topic, and a seeded sample of unlabeled topics.

    Args:
        records: Dump records.
        noise_sample: Unlabeled topics to add.
        seed: Random seed of the sample.

    Returns:
        Selected records in dump order.
    """

    unlabeled = sorted(record["item_id"] for record in records if record["kind"] == "topic" and record.get("label") is None)
    sampled = set(random.Random(seed).sample(unlabeled, min(noise_sample, len(unlabeled))))
    return [record for record in records
            if record["kind"] == "trend" or record.get("label") is not None or record["item_id"] in sampled]


def topic_input(data: Mapping[str, Any]) -> Any:
    """Rebuild a `TopicInput` from its dumped form."""

    from trend_processor.processing.topic_analysis import TopicEvidencePost, TopicInput

    data = revive(data)
    posts = [TopicEvidencePost(**post) if isinstance(post, Mapping) else post for post in data["posts"]]
    return TopicInput(topic_id=data["topic_id"], keywords=[tuple(pair) for pair in data["keywords"]], size=data["size"],
                      sources=data["sources"], posts=posts, channels=data.get("channels"),
                      top_channel_counts=tuple(data.get("top_channel_counts") or ()),
                      posts_per_day=[tuple(pair) for pair in data.get("posts_per_day") or ()],
                      previous_name=data.get("previous_name"))


def trend_input(data: Mapping[str, Any], *, keep_identity: bool = False) -> Any:
    """Rebuild a `TrendInput` from its dumped form, in naming mode (`keep_identity=False`) or follow-up mode."""

    from trend_processor.processing.trend_analysis import TrendEvidencePost, TrendInput

    data = revive(data)
    extra = {"current_title": data.get("current_title") if keep_identity else None} if "current_title" in TrendInput.__dataclass_fields__ else {}
    return TrendInput(trend_id=data["trend_id"], topic_name=data["topic_name"], topic_summary=data.get("topic_summary"),
                      topic_scope=data.get("topic_scope"), keywords=[tuple(pair) for pair in data["keywords"]],
                      status=data["status"], created_at=data.get("created_at"), detection=data.get("detection"),
                      sources=data.get("sources") or {}, posts=[TrendEvidencePost(**post) for post in data["posts"]],
                      wave=data.get("wave"), waves=data.get("waves") or (), dynamics=data.get("dynamics"),
                      identity=data.get("identity") if keep_identity else None, **extra)


class Runner:
    """Rebuild inputs, verify their rendering, and call the analyzers."""

    def __init__(self, llm: Any, topic_analyzer: Any, trend_analyzer: Any, *, keep_identity: bool = False) -> None:
        """Keep the LLM settings and analyzers.

        Args:
            llm: Processor `LLMSettings`.
            topic_analyzer: Topic analyzer (OpenAI in production runs).
            trend_analyzer: Trend analyzer.
            keep_identity: Preserve locked trend `identity` and `current_title` (follow-up mode) instead of naming mode.
        """

        self._llm = llm
        self._topics = topic_analyzer
        self._trends = trend_analyzer
        self._keep_identity = keep_identity

    @staticmethod
    def prepare(record: Mapping[str, Any], *, keep_identity: bool = False) -> tuple[Any, str]:
        """Rebuild one record's input, check it equals the dumped one, and render it with the current prompt code.

        The check compares inputs, not rendered text, so it holds for any prompt version: a new prompt may render
        the same evidence differently, but it must read the same posts and metrics.

        Returns:
            The input and its rendered evidence.

        Raises:
            ValueError: When the rebuilt input differs from the dump.
        """

        from dump_inputs import to_json
        from trend_processor.processing import topic_analysis
        from trend_processor.processing.trend_analysis import render_trend_evidence

        if record["kind"] == "topic":
            built = topic_input(record["input"])
            expected = {"previous_name": None, **record["input"]}
            render_fn = getattr(topic_analysis, "render_describe_input", topic_analysis.render_evidence)
            rendered = render_fn(built)
        else:
            built = trend_input(record["input"], keep_identity=keep_identity)
            has_current_title = hasattr(built, "current_title")
            if keep_identity:
                expected = ({"current_title": None, **record["input"]} if has_current_title
                            else {k: v for k, v in record["input"].items() if k != "current_title"})
            else:
                expected = ({**record["input"], "identity": None, "current_title": None} if has_current_title
                            else {k: v for k, v in record["input"].items() if k != "current_title"} | {"identity": None})
            rendered = render_trend_evidence(built)
        if to_json(built) != expected:
            raise ValueError(f"{record['kind']} {record['item_id']}: rebuilt input differs from the dump")
        return built, rendered

    def run(self, record: Mapping[str, Any]) -> dict[str, Any]:
        """Analyze one record and return its output line.

        Raises:
            openai.APIError: A call failed after the SDK's retries.
        """

        from trend_processor.steps.analyze_topics import analysis_document
        from trend_processor.steps.analyze_trends import trend_analysis_document

        built, _ = self.prepare(record, keep_identity=self._keep_identity)
        if record["kind"] == "topic":
            result = self._topics.analyze(built)
            document = analysis_document(result, self._topics.identity, run_id="replay", flag_min=self._llm.incoherent_flag_min)
        else:
            result = self._trends.analyze(built)
            document = trend_analysis_document(result, self._trends.identity, run_id="replay")
        document = json.loads(json.dumps(document, default=str))
        return {"item_id": record["item_id"], "kind": record["kind"], "namespace": record["namespace"],
                "label": record.get("label"), "card_label": record.get("card_label"), "flagged": bool(document.get("flagged")),
                "prompt_version": document["prompt_version"], "model": document["model"], "output": document}


def run_all(records: Iterable[Mapping[str, Any]], work: Callable[[Mapping[str, Any]], dict[str, Any]], out: Any,
            concurrency: int) -> Counter[str]:
    """Run `work` on every record with a thread pool and append each result line to `out` as it completes.

    A failed item is logged and counted, and the others keep running; rerunning resumes the failed ones.

    Returns:
        Counts of `ok`, `failed` and summed token usage.
    """

    counts: Counter[str] = Counter()
    lock = threading.Lock()
    with ThreadPoolExecutor(max_workers=concurrency) as pool:
        futures = {pool.submit(work, record): record for record in records}
        for future in as_completed(futures):
            record = futures[future]
            try:
                line = future.result()
            except Exception:
                logger.exception("analysis failed for %s %s", record["kind"], record["item_id"])
                counts["failed"] += 1
                continue
            with lock:
                out.write(json.dumps(line, ensure_ascii=False) + "\n")
                out.flush()
            counts["ok"] += 1
            for key, value in (line["output"].get("usage") or {}).items():
                counts[key] += int(value or 0)
    return counts


def done_ids(path: str) -> set[str]:
    """Item IDs already written to the output file, or an empty set when it does not exist yet."""

    try:
        with open(path, encoding="utf-8") as handle:
            return {json.loads(line)["item_id"] for line in handle if line.strip()}
    except FileNotFoundError:
        return set()


def main(argv: Sequence[str] | None = None) -> int:
    """Select, verify and run the items; `--dry-run` stops after verification and reports the evidence size.

    Returns:
        0 on success, 1 when some item failed or an input did not verify.
    """

    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--inputs", required=True, help="replay dump of dump_inputs.py")
    parser.add_argument("--output", required=True, help="JSONL file the outputs are appended to")
    parser.add_argument("--noise-sample", type=int, default=15, help="unlabeled topics to include")
    parser.add_argument("--kind", choices=("topic", "trend"), help="run only topics or only trends")
    parser.add_argument("--trend-mode", choices=("naming", "followup"), default="naming",
                        help="naming strips locked identity; followup keeps locked identity for trends that have one")
    parser.add_argument("--limit", type=int, help="run at most this many pending items (trial runs)")
    parser.add_argument("--dry-run", action="store_true", help="verify inputs and report sizes without calling the API")
    args = parser.parse_args(argv)
    keep_identity = args.trend_mode == "followup"

    with open(args.inputs, encoding="utf-8") as handle:
        records = [json.loads(line) for line in handle if line.strip()]
    selected = [record for record in select_items(records, args.noise_sample) if not args.kind or record["kind"] == args.kind]
    if keep_identity:
        selected = [record for record in selected if record["kind"] == "trend" and record["input"].get("identity")]
    finished = done_ids(args.output)
    pending = [record for record in selected if record["item_id"] not in finished][: args.limit]

    try:
        sizes = Counter()
        for record in pending:
            _, rendered = Runner.prepare(record, keep_identity=keep_identity)
            sizes[f"{record['kind']} items"] += 1
            sizes[f"{record['kind']} evidence chars"] += len(rendered)
    except ValueError:
        logger.exception("input verification failed")
        return 1
    logger.info("selected %d, already done %d, pending %s", len(selected), len(finished & {r["item_id"] for r in selected}), dict(sizes))
    if args.dry_run or not pending:
        return 0

    from trend_processor.config import Settings
    from trend_processor.processing.topic_analysis import build_analyzer
    from trend_processor.processing.trend_analysis import build_trend_analyzer

    llm = Settings.from_env().llm
    if llm is None:
        logger.error("no LLM provider configured in this environment")
        return 1
    runner = Runner(llm, build_analyzer(llm), build_trend_analyzer(llm), keep_identity=keep_identity)
    with open(args.output, "a", encoding="utf-8") as out:
        counts = run_all(pending, runner.run, out, llm.concurrency)
    logger.info("run finished: %s", dict(counts))
    return 1 if counts["failed"] else 0


if __name__ == "__main__":
    sys.exit(main())
