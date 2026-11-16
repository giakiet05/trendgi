"""Calibrate the topic coherence judgement of ANALYZE_TOPICS against clusters of known purity.

Two kinds of input, both read from the lab database (never from the pipeline database):

synthetic  Clean clusters of a lab run (a target topic covers at least 75 % of their labeled documents)
           get k of their 13 shown posts replaced by posts of unrelated clusters, and the same share of
           their keywords replaced by those clusters' keywords. The off-subject share k/13 is then known
           exactly, which labeled real clusters (a handful of labeled posts each) cannot give.
real       Every cluster of a lab run as the pipeline would show it, scored against its labeled documents.

Each cluster is judged with the v2 and the v3 Decisions questions, so the prompt change is measured on
identical evidence. Results are appended to <out>/judgements.jsonl (rerunning skips what is already
there, so an interrupted run never pays twice); `report` prints the tables.

Run inside the processor image with the lab database, the repository source and OPENAI_API_KEY, e.g.
experiments/llm-calibration/run.sh synthetic --run <lab-run-id>.
"""

from __future__ import annotations

import argparse
import json
import logging
import os
import random
import sys
from collections import Counter, defaultdict
from collections.abc import Iterable, Mapping, Sequence
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass
from pathlib import Path

from pymongo import MongoClient

from trend_processor.processing.topic_analysis import QUESTIONS, TopicInput, judgement_from, render_evidence

logger = logging.getLogger("llm_calibration")

# Questions of prompt topic-analysis-v2, frozen here so the old prompt stays measurable after the change.
V2_QUESTIONS = [
    {
        "type": "choice",
        "name": "coherence",
        "instructions": (
            "The input describes one cluster of Vietnamese social media posts produced by automatic topic clustering: "
            "its top keywords, its size, and sample posts. Judge whether the posts discuss one shared subject."
        ),
        "choices": [
            {"value": "COHERENT", "description": "Nearly all posts discuss the same event, issue or subject."},
            {"value": "MIXED", "description": "A clear main subject exists, but a noticeable share of posts is about something else."},
            {"value": "INCOHERENT", "description": "No shared subject: unrelated posts, generic chit-chat or unrelated ads grouped together."},
        ],
    },
    QUESTIONS[1],
]
# Candidate v3 (coherence defined by the off-subject share). Measured on 2026-11-16 and not adopted,
# see README.md; frozen here so the comparison can be rerun.
V3_QUESTIONS = [
    {
        "type": "choice",
        "name": "coherence",
        "instructions": (
            "The input describes one cluster of Vietnamese social media posts produced by automatic topic clustering: "
            "its top keywords, its size, and sample posts. Find the subject most sample posts share (the main subject), "
            "then count how many sample posts are about something else. Judge by the posts, not by the keywords."
        ),
        "choices": [
            {"value": "COHERENT", "description": "At most about one sample post in ten is off the main subject."},
            {"value": "MIXED", "description": "The main subject covers at least half of the sample posts, but more than one in ten are off it."},
            {"value": "INCOHERENT", "description": "No subject covers half of the sample posts: unrelated posts, generic chit-chat or unrelated ads grouped together."},
        ],
    },
    QUESTIONS[1],
]
VERSIONS = {"v2": V2_QUESTIONS, "v3": V3_QUESTIONS}
POSTS_SHOWN = 13
KEYWORDS_SHOWN = 10
# Replaced posts out of 13 and the replicates per level (0 and 13 have nothing to vary but the donors).
LEVELS = {0: 1, 1: 2, 2: 2, 4: 2, 6: 2, 9: 2, 13: 2}
# 0.85 leaves only 4 of the 43 clusters of the t7-mcs100 run; 0.75 keeps 7 covering 7 target topics.
CLEAN_PURITY = 0.75
CLEAN_MIN_LABELED = 5
TARGETS = {"olympia", "france_unrest", "iphone_duo", "bigbang", "halloween", "organ_donation", "california_fitness",
           "finance_gold", "finance_stocks", "finance_crypto"}


@dataclass(frozen=True)
class Cluster:
    """One cluster of a lab run with its labeled composition.

    Attributes:
        label: HDBSCAN label.
        size: Member count.
        sources: Member count per platform.
        keywords: `(term, weight)` pairs, best first.
        posts: Analysis texts of the representative then sampled documents.
        labels: Scoring keys of the labeled, not-unsure members.
    """

    label: int
    size: int
    sources: Mapping[str, int]
    keywords: Sequence[tuple[str, float]]
    posts: Sequence[str]
    labels: Sequence[str]

    @property
    def majority(self) -> tuple[str | None, float]:
        """Return the most frequent labeled key and its share (None, 0 without labels)."""

        if not self.labels:
            return None, 0.0
        key, count = Counter(self.labels).most_common(1)[0]
        return key, count / len(self.labels)


def label_keys(directory: Path) -> dict[str, str]:
    """Map content item ID to scoring key (finance split by sub-label), skipping unsure labels.

    Args:
        directory: Labeled set directory with `labels.jsonl`.

    Returns:
        Scoring key per content item.
    """

    keys = {}
    for line in (directory / "labels.jsonl").read_text(encoding="utf-8").splitlines():
        row = json.loads(line)
        if not row["unsure"]:
            keys[row["content_item_id"]] = f"finance_{row['sub_label']}" if row["label"] == "finance" else row["label"]
    return keys


def load_clusters(db, run_id: str, keys: Mapping[str, str]) -> list[Cluster]:
    """Load the clusters of one run with texts and labeled members.

    Args:
        db: Lab database.
        run_id: Lab run ID.
        keys: Output of `label_keys`.

    Returns:
        Clusters ordered by label.

    Raises:
        SystemExit: The run has no clusters.
    """

    members: dict[int, list[str]] = defaultdict(list)
    for row in db.run_documents.find({"run_id": run_id, "cluster_label": {"$gte": 0}}, {"cluster_label": 1, "content_item_id": 1}):
        if row["content_item_id"] in keys:
            members[row["cluster_label"]].append(keys[row["content_item_id"]])
    rows = list(db.run_clusters.find({"run_id": run_id}).sort("label", 1))
    if not rows:
        raise SystemExit(f"run {run_id} has no clusters in the lab database")
    ids = [doc_id for row in rows for doc_id in [*row["representative_document_ids"], *row["sample_document_ids"]]]
    texts = {row["_id"]: row["analysis_text"] for row in db.item_documents.find({"_id": {"$in": ids}}, {"analysis_text": 1})}
    clusters = []
    for row in rows:
        shown = list(dict.fromkeys([*row["representative_document_ids"], *row["sample_document_ids"]]))
        clusters.append(Cluster(int(row["label"]), int(row["size"]), row["sources"],
                                [(entry["term"], entry["weight"]) for entry in row["keywords"]],
                                [texts[doc_id] for doc_id in shown if doc_id in texts], members[int(row["label"])]))
    return clusters


def contaminate(base: Cluster, donors: Sequence[Cluster], k: int, rng: random.Random) -> tuple[TopicInput, list[int]]:
    """Replace k of the base cluster's shown posts, and the same share of its keywords, with donor content.

    Each replaced post comes from a different donor cluster where possible, so the replacements share
    no subject among themselves; positions are random because representative posts are shown first.

    Args:
        base: Clean cluster.
        donors: Clusters about other subjects.
        k: Posts to replace (0 to `POSTS_SHOWN`).
        rng: Random source of this sample.

    Returns:
        Topic input and the donor cluster labels used.
    """

    posts = list(base.posts[:POSTS_SHOWN])
    chosen = rng.sample(list(donors), min(k, len(donors))) if k else []
    chosen += [rng.choice(list(donors)) for _ in range(k - len(chosen))]
    for position, donor in zip(rng.sample(range(len(posts)), k), chosen):
        posts[position] = rng.choice(list(donor.posts))
    keywords = list(base.keywords[:KEYWORDS_SHOWN])
    replaced = round(len(keywords) * k / POSTS_SHOWN)
    for index in range(replaced):
        donor = chosen[index % len(chosen)]
        keywords[len(keywords) - replaced + index] = donor.keywords[index // len(chosen) % len(donor.keywords)]
    return TopicInput(f"synthetic-{base.label}-{k}", keywords, base.size, base.sources, posts), [d.label for d in chosen]


def synthetic_cases(clusters: Sequence[Cluster], seed: int) -> list[dict]:
    """Build every contaminated variant of every clean cluster.

    Args:
        clusters: Clusters of the base run.
        seed: Seed of the random source.

    Returns:
        Cases with `key`, `kind`, `topic`, `off_share` and the base cluster's majority label.
    """

    clean = [c for c in clusters if c.majority[0] in TARGETS and c.majority[1] >= CLEAN_PURITY
             and len(c.labels) >= CLEAN_MIN_LABELED and len(c.posts) >= POSTS_SHOWN]
    cases = []
    for base in clean:
        donors = [c for c in clusters if c.label != base.label and c.labels and c.majority[0] != base.majority[0]]
        for k, replicates in LEVELS.items():
            for replicate in range(replicates):
                rng = random.Random(f"{seed}:{base.label}:{k}:{replicate}")
                topic, used = contaminate(base, donors, k, rng)
                cases.append({"key": f"synthetic:{base.label}:{k}:{replicate}", "kind": "synthetic", "topic": topic,
                              "base_label": base.label, "base_topic": base.majority[0], "off_share": k / POSTS_SHOWN,
                              "donors": used})
    return cases


def real_cases(clusters: Sequence[Cluster], run_id: str) -> list[dict]:
    """Build one case per cluster as the pipeline would show it.

    Args:
        clusters: Clusters of the run.
        run_id: Lab run ID (part of the case key).

    Returns:
        Cases with labeled composition.
    """

    cases = []
    for c in clusters:
        key, share = c.majority
        junk = sum(1 for label in c.labels if label == "out_of_scope") / len(c.labels) if c.labels else None
        cases.append({"key": f"real:{run_id}:{c.label}", "kind": "real", "run_id": run_id, "cluster": c.label, "size": c.size,
                      "topic": TopicInput(f"real-{c.label}", c.keywords, c.size, c.sources, list(c.posts)),
                      "labeled": len(c.labels), "majority": key, "majority_share": round(share, 3),
                      "junk_share": None if junk is None else round(junk, 3),
                      "keywords": [term for term, _ in c.keywords[:5]]})
    return cases


def judge(client, model: str, case: dict, version: str) -> dict:
    """Ask the Decisions questions of one prompt version about one case.

    Args:
        client: OpenAI client.
        model: Model ID.
        case: Case built by `synthetic_cases` or `real_cases`.
        version: `v2` or `v3`.

    Returns:
        Result row without the topic evidence.
    """

    decision = client.decisions.create(model=model, input=render_evidence(case["topic"]), questions=VERSIONS[version])
    answers = {answer.name: judgement_from(answer) for answer in decision.answers}
    row = {k: v for k, v in case.items() if k != "topic"}
    coherence, scope = answers.get("coherence"), answers.get("scope")
    row.update({"version": version, "model": model, "coherence": coherence.choice if coherence else None,
                "probabilities": coherence.probabilities if coherence else {}, "scope": scope.choice if scope else None,
                "input_tokens": decision.usage.input_tokens})
    return row


def run_cases(cases: Sequence[dict], out: Path, versions: Iterable[str], workers: int) -> None:
    """Judge every case with every version, skipping rows already in `judgements.jsonl`.

    Args:
        cases: Cases to judge.
        out: Output directory.
        versions: Prompt versions.
        workers: Concurrent requests.
    """

    from openai import OpenAI

    model = os.environ["LLM_MODEL"]
    path = out / "judgements.jsonl"
    done = set()
    if path.exists():
        done = {(row["key"], row["version"]) for row in map(json.loads, path.read_text(encoding="utf-8").splitlines())}
    todo = [(case, version) for case in cases for version in versions if (case["key"], version) not in done]
    logger.info("judging %d cases (%d already done)", len(todo), len(done))
    client = OpenAI(timeout=120.0)
    tokens = 0
    with ThreadPoolExecutor(workers) as pool, path.open("a", encoding="utf-8") as sink:
        for index, row in enumerate(pool.map(lambda item: judge(client, model, *item), todo), start=1):
            sink.write(json.dumps(row, ensure_ascii=False) + "\n")
            sink.flush()
            tokens += row["input_tokens"]
            if index % 20 == 0:
                logger.info("judged %d/%d, input tokens %d", index, len(todo), tokens)
    logger.info("done, input tokens %d", tokens)


def truth(off_share: float) -> str:
    """Return the v3 definition's level for a known off-subject share (a cluster of 13 shown posts)."""

    if off_share <= 0.1:
        return "COHERENT"
    return "MIXED" if off_share <= 0.5 else "INCOHERENT"


def report(rows: Sequence[dict]) -> str:
    """Render the calibration tables.

    Args:
        rows: Judgement rows.

    Returns:
        Plain-text report.
    """

    lines = []
    synthetic = [r for r in rows if r["kind"] == "synthetic"]
    for version in sorted({r["version"] for r in synthetic}):
        mine = [r for r in synthetic if r["version"] == version]
        lines.append(f"\n## synthetic, prompt {version} ({len(mine)} judgements, "
                     f"{len({r['base_label'] for r in mine})} clean clusters)")
        lines.append(f"{'off share':>10} {'truth':>11} {'n':>4} {'COH':>5} {'MIX':>5} {'INC':>5} {'mean P(INC)':>12} {'mean P(COH)':>12}")
        for share in sorted({r["off_share"] for r in mine}):
            level = [r for r in mine if r["off_share"] == share]
            counts = Counter(r["coherence"] for r in level)
            p_inc = sum(r["probabilities"].get("INCOHERENT", 0) for r in level) / len(level)
            p_coh = sum(r["probabilities"].get("COHERENT", 0) for r in level) / len(level)
            lines.append(f"{share:>10.2f} {truth(share):>11} {len(level):>4} {counts['COHERENT']:>5} {counts['MIXED']:>5} "
                         f"{counts['INCOHERENT']:>5} {p_inc:>12.3f} {p_coh:>12.3f}")
        accuracy = sum(r["coherence"] == truth(r["off_share"]) for r in mine) / len(mine)
        lines.append(f"choice matches the v3 definition: {accuracy:.3f}")
        lines.append("flag = P(INCOHERENT) >= t, junk = off share > 0.5:")
        lines.append(f"{'t':>6} {'flagged':>8} {'precision':>10} {'recall':>8} {'clean flagged':>14}")
        for t in (0.1, 0.2, 0.3, 0.4, 0.5, 0.6, 0.7):
            flagged = [r for r in mine if r["probabilities"].get("INCOHERENT", 0) >= t]
            junk = [r for r in mine if r["off_share"] > 0.5]
            hits = [r for r in flagged if r["off_share"] > 0.5]
            clean = [r for r in flagged if r["off_share"] <= 0.1]
            precision = len(hits) / len(flagged) if flagged else float("nan")
            lines.append(f"{t:>6.1f} {len(flagged):>8} {precision:>10.3f} {len(hits) / len(junk):>8.3f} {len(clean):>14}")
    real = [r for r in rows if r["kind"] == "real"]
    for run_id in sorted({r["run_id"] for r in real}):
        lines.append(f"\n## real clusters of run {run_id}")
        by_cluster: dict[int, dict[str, dict]] = defaultdict(dict)
        for r in real:
            if r["run_id"] == run_id:
                by_cluster[r["cluster"]][r["version"]] = r
        lines.append(f"{'cl':>3} {'size':>5} {'lab':>4} {'majority':>18} {'share':>6} {'junk':>5}  "
                     f"{'v2':>10} {'P(INC)':>7}  {'v3':>10} {'P(INC)':>7}  keywords")
        for label in sorted(by_cluster):
            versions = by_cluster[label]
            any_row = next(iter(versions.values()))
            cells = []
            for version in ("v2", "v3"):
                r = versions.get(version)
                cells.append(f"{(r or {}).get('coherence') or '-':>10} {(r['probabilities'].get('INCOHERENT', 0) if r else 0):>7.3f}")
            junk = "-" if any_row["junk_share"] is None else f"{any_row['junk_share']:.2f}"
            lines.append(f"{label:>3} {any_row['size']:>5} {any_row['labeled']:>4} {str(any_row['majority']):>18} "
                         f"{any_row['majority_share']:>6.2f} {junk:>5}  {cells[0]}  {cells[1]}  {', '.join(any_row['keywords'])}")
        for version in ("v2", "v3"):
            counts = Counter(v[version]["coherence"] for v in by_cluster.values() if version in v)
            lines.append(f"{version}: {dict(counts)}")
    return "\n".join(lines)


def main(argv: Sequence[str] | None = None) -> int:
    """Parse arguments and run one command.

    Args:
        argv: Command-line arguments.

    Returns:
        Process exit code.
    """

    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("command", choices=("synthetic", "real", "report"))
    parser.add_argument("--run", action="append", default=[], help="lab run ID (repeat for `real`)")
    parser.add_argument("--labels", type=Path, default=Path("/gt/sets/topic-labels-20261105"))
    parser.add_argument("--out", type=Path, default=Path("/out"))
    parser.add_argument("--mongodb-uri", default=os.environ.get("LAB_MONGODB_URI", "mongodb://lab-mongo:27017"))
    parser.add_argument("--database", default="lab")
    parser.add_argument("--versions", default="v2,v3")
    parser.add_argument("--seed", type=int, default=20261116)
    parser.add_argument("--workers", type=int, default=6)
    parser.add_argument("--dry-run", action="store_true", help="build the cases and print their count only")
    args = parser.parse_args(argv)
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
    args.out.mkdir(parents=True, exist_ok=True)
    if args.command == "report":
        rows = [json.loads(line) for line in (args.out / "judgements.jsonl").read_text(encoding="utf-8").splitlines()]
        text = report(rows)
        (args.out / "report.txt").write_text(text + "\n", encoding="utf-8")
        print(text)
        return 0
    if args.database != "lab":
        raise SystemExit("calibration reads the lab database only")
    keys = label_keys(args.labels)
    cases = []
    with MongoClient(args.mongodb_uri) as client:
        db = client[args.database]
        for run_id in args.run:
            clusters = load_clusters(db, run_id, keys)
            cases += synthetic_cases(clusters, args.seed) if args.command == "synthetic" else real_cases(clusters, run_id)
    versions = [v for v in args.versions.split(",") if v]
    logger.info("%d cases x %d versions", len(cases), len(versions))
    if args.command == "synthetic":
        logger.info("clean clusters: %s", sorted({(c["base_label"], c["base_topic"]) for c in cases}))
    if not args.dry_run:
        run_cases(cases, args.out, versions, args.workers)
    return 0


if __name__ == "__main__":
    sys.exit(main())
