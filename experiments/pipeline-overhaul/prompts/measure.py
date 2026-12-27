"""Measure the topic prompts with the production code: cluster verdicts, writing, updating, domains and the review.

Runs inside the processor image, see README.md. Post texts stay in the work folder, which is never committed; only
`score` prints numbers that may go to a report.

    python measure.py clusters|topics|first|update|domain|review|score OUT_FOLDER
"""

from __future__ import annotations

import json
import os
import sys
import time
from collections.abc import Callable, Iterable
from concurrent.futures import ThreadPoolExecutor
from dataclasses import asdict, replace
from pathlib import Path

from pymongo import MongoClient
from trend_processor.config import LLMSettings
from trend_processor.processing.cluster_judge import ClusterInput, ExistingTopic, LLMClusterJudge
from trend_processor.processing.topic_review import LLMTopicReviewer, ReviewInput
from trend_processor.processing.topic_writer import EvidencePost, Identity, LLMTopicWriter, TopicEvidence, render_posts
from trend_processor.steps.analyze_topics import load_evidence

WORK = Path("/work")
LAB = Path("/lab")
SERIES = "overhaul-b-nollm"
TOPICS_WANTED = 60
CONCURRENCY = 16
THRESHOLD = 0.7


def read(path: Path) -> list[dict]:
    """Read a JSON lines file."""

    return [json.loads(line) for line in path.read_text().splitlines()]


def run(name: str, items: Iterable, call: Callable, out: Path) -> list[dict]:
    """Call the model for every item at once and store one line per item; a failed call is stored with its error."""

    def one(item: dict) -> dict:
        started = time.time()
        try:
            row = call(item)
        except Exception as error:
            row = {"error": f"{type(error).__name__}: {error}"[:300]}
        return {"id": item["id"], **row, "seconds": round(time.time() - started, 2)}

    started = time.time()
    with ThreadPoolExecutor(CONCURRENCY) as pool:
        rows = list(pool.map(one, items))
    (out / f"{name}.jsonl").write_text("".join(json.dumps(row, ensure_ascii=False) + "\n" for row in rows))
    usage = [row["usage"] for row in rows if row.get("usage")]
    print(name, len(rows), "calls", sum("error" in row for row in rows), "errors", round(time.time() - started), "s",
          {key: sum(entry.get(key, 0) for entry in usage) for key in ("input_tokens", "output_tokens")}, flush=True)
    return rows


def judge_clusters(settings: LLMSettings, out: Path) -> None:
    """Judge the 58 labelled clusters and the 29 advertising clusters."""

    judge = LLMClusterJudge(settings)

    def call(case: dict) -> dict:
        topics = [ExistingTopic(str(n), topic["name"], topic.get("summary"), topic.get("anchors") or ())
                  for n, topic in enumerate(case["candidates"], start=1) if topic.get("name")]
        result = judge.judge(ClusterInput(case["size"], case["posts"], topics))
        verdict = result.verdict
        return {"usage": result.usage, "verdict": asdict(verdict) if verdict else None}

    for name in ("old58", "ads"):
        run(f"clusters-{name}", json.loads((LAB / f"cases-{name}.json").read_text()), call, out)


def topic_of(cluster: dict, topic_id: str) -> dict:
    """Shape a topic document the way MATCH_TOPICS leaves it after one cluster."""

    return {"_id": topic_id, "representative_document_ids": cluster["representative_document_ids"],
            "sample_document_ids": cluster["sample_document_ids"], "events": []}


def pick_topics(settings: LLMSettings, out: Path) -> None:
    """Choose clusters judged to be one story that the same topic held again in the next run."""

    db = MongoClient(os.environ["PROCESSOR_MONGODB_URI"])[os.environ["PROCESSOR_MONGODB_DATABASE"]]
    judge = LLMClusterJudge(settings)
    runs = db.backtest_series.find_one({"name": SERIES})["run_ids"]
    chosen: dict[str, dict] = {}
    for first, second in zip(runs[1::2], runs[2::2]):
        later = {row["decision"]["topic_id"]: row for row in db.run_clusters.find({"run_id": second}) if row["decision"].get("topic_id")}
        for cluster in db.run_clusters.find({"run_id": first}).sort("label", 1):
            topic_id = cluster["decision"].get("topic_id")
            if topic_id in chosen or topic_id not in later:
                continue
            texts = [row["analysis_text"] for row in db.item_documents.find(
                {"_id": {"$in": [*cluster["representative_document_ids"], *cluster["sample_document_ids"]]}}, {"analysis_text": 1})]
            verdict = judge.judge(ClusterInput(cluster["size"], texts)).verdict
            if verdict and verdict.one_story >= THRESHOLD and verdict.advertising < THRESHOLD:
                # asdict rebuilds a Counter from pairs, which breaks it, so the counts become a plain dict first.
                pair = [asdict(replace(found, sources=dict(found.sources))) for found in (
                    load_evidence(db, topic_of(row, topic_id), run_id) for row, run_id in ((cluster, first), (later[topic_id], second)))]
                chosen[topic_id] = {"id": topic_id, "first": pair[0], "second": pair[1]}
            if len(chosen) >= TOPICS_WANTED - 2:
                break
        if len(chosen) >= TOPICS_WANTED - 2:
            break
    (WORK / "topics.jsonl").write_text("".join(json.dumps(row, ensure_ascii=False, default=str) + "\n" for row in chosen.values()))
    print("topics", len(chosen))


def evidence(data: dict, identity: dict | None = None, events: Iterable[dict] = ()) -> TopicEvidence:
    """Rebuild writer evidence from its stored form."""

    return TopicEvidence(**{**data, "posts": [EvidencePost(**post) for post in data["posts"]], "comments": (),
                            "posts_per_day": [tuple(day) for day in data["posts_per_day"]],
                            "identity": Identity(**identity) if identity else None, "events": list(events)})


def writing(result) -> dict:
    """Shape a writing for storage."""

    return {"usage": result.usage, "status": result.status, "identity": asdict(result.identity) if result.identity else None,
            "content": result.content}


def write_first(settings: LLMSettings, out: Path) -> None:
    """Write every topic for the first time."""

    writer = LLMTopicWriter(settings)
    run("first", read(WORK / "topics.jsonl"), lambda topic: writing(writer.write(evidence(topic["first"]))), out)


def write_update(settings: LLMSettings, out: Path) -> None:
    """Rewrite every topic with the posts of the later run and the events of the first writing."""

    writer = LLMTopicWriter(settings)
    first = {row["id"]: row for row in read(out / "first.jsonl") if row.get("status") == "OK"}
    run("update", [topic for topic in read(WORK / "topics.jsonl") if topic["id"] in first],
        lambda topic: writing(writer.write(evidence(topic["second"], first[topic["id"]]["identity"], first[topic["id"]]["content"]["new_events"]))), out)


def choose_domains(settings: LLMSettings, out: Path) -> None:
    """Write the 141 labelled topics from their stored name, summary and key points, to read the chosen domain."""

    writer = LLMTopicWriter(settings)

    def call(topic: dict) -> dict:
        parts = [f"{topic['name']}. {topic['summary']}", *topic["key_points"]]
        result = writer.write(TopicEvidence(topic["size"], {"news": topic["size"]},
                                            [EvidencePost(str(n), text, "news", None, "representative") for n, text in enumerate(parts)]))
        return {"usage": result.usage, "status": result.status, "domain": result.identity.domain if result.identity else None}

    run("domain", read(LAB / "domain-topics.jsonl"), call, out)


def review(settings: LLMSettings, out: Path) -> None:
    """Review every topic with all keywords in one call, then each keyword and the topic questions apart."""

    reviewer = LLMTopicReviewer(settings)
    first = {row["id"]: row for row in read(out / "first.jsonl") if row.get("status") == "OK"}

    def call(topic: dict) -> dict:
        written, posts = first[topic["id"]], render_posts(evidence(topic["first"]))
        queries = written["content"]["search_queries"]

        def ask(chosen: list[str]) -> dict:
            result = reviewer.review(ReviewInput(chosen, written["identity"]["name"], written["content"]["summary"], posts))
            return {"sentiment": result.sentiment, "risk": result.risk, "usage": result.usage,
                    "keywords": {entry.query: {"decision": entry.decision, **entry.flags} for entry in result.keywords}}

        together, alone = ask(queries), ask([])
        single = {key: value for query in queries for key, value in ask([query])["keywords"].items()}
        return {"usage": together["usage"], "together": together, "apart": {**alone, "keywords": single}}

    run("review", [topic for topic in read(WORK / "topics.jsonl") if topic["id"] in first], call, out)


def score(_settings: LLMSettings, out: Path) -> None:
    """Print the numbers the goals are stated in."""

    labels = {**json.loads((LAB / "labels.json").read_text()), **json.loads((LAB / "labels-holdout.json").read_text())}
    cases = {case["id"]: case for case in json.loads((LAB / "cases-old58.json").read_text())}
    judged = {row["id"]: row["verdict"] for row in read(out / "clusters-old58.jsonl") if row.get("verdict")}
    kept = {key for key, verdict in judged.items() if verdict["one_story"] >= THRESHOLD and verdict["advertising"] < THRESHOLD}
    kinds = [(labels[key][0] == "ONE") == (judged[key]["one_story"] >= THRESHOLD) for key in judged if labels[key][0] != "?"]
    pairs = [(want, judged[key]["same"].get(str(n), 0) >= THRESHOLD, key in kept) for key in judged
             for n, (topic, want) in enumerate(zip(cases[key]["candidates"], labels[key][1]), start=1) if topic.get("name") and want in "YN"]
    print("one story", sum(kinds), "/", len(kinds), "kept", len(kept), "/", len(judged))
    for name, rows in (("kept", [pair for pair in pairs if pair[2]]), ("all", pairs)):
        print(name, "same found", sum(got for want, got, _ in rows if want == "Y"), "/", sum(want == "Y" for want, *_ in rows),
              "wrongly joined", sum(got for want, got, _ in rows if want == "N"), "/", sum(want == "N" for want, *_ in rows))
    ads_labels = json.loads((LAB / "labels-ads.json").read_text())
    ads = {row["id"]: row["verdict"]["advertising"] for row in read(out / "clusters-ads.jsonl") if row.get("verdict")}
    for label in ("AD", "NOT"):
        rows = [value for key, value in ads.items() if ads_labels[key] == label]
        print("advertising", label, sum(value >= THRESHOLD for value in rows), "/", len(rows))
    if (out / "domain.jsonl").exists():
        wanted = {row["id"]: row for row in read(LAB / "domain-labels.jsonl")}
        rows = [(row["domain"], wanted[row["id"]]) for row in read(out / "domain.jsonl")]
        print("domain", sum(got == want["domain"] for got, want in rows), "/", len(rows),
              "accepting the second label", sum(got in (want["domain"], want["also"]) for got, want in rows))
        print([(want["domain"], got, want["name"][:60]) for got, want in rows if got not in (want["domain"], want["also"])])
    if (out / "review.jsonl").exists():
        same: list[bool] = []
        for row in read(out / "review.jsonl"):
            if "error" in row:
                continue
            left, right = row["together"], row["apart"]
            same += [left[key] == right[key] for key in ("sentiment", "risk")]
            same += [left["keywords"][query][key] == right["keywords"][query][key] for query in left["keywords"] for key in left["keywords"][query]]
        print("review together = apart", sum(same), "/", len(same))


COMMANDS = {"clusters": judge_clusters, "topics": pick_topics, "first": write_first, "update": write_update,
            "domain": choose_domains, "review": review, "score": score}

if __name__ == "__main__":
    folder = WORK / sys.argv[2]
    folder.mkdir(exist_ok=True)
    COMMANDS[sys.argv[1]](LLMSettings.from_env({**os.environ, "LLM_CACHE": "false"}), folder)
