"""Cluster stored windows of a lab series again with other seeds, using the processor's own code.

Read only on MongoDB, no language model. Same posts, same vectors, same centring and parameters; only the seed changes.
Each job prints one JSON line. Labels are base64 int16 in ascending document ID order, so no post text leaves MongoDB.

Modes:
    first   Cluster the whole window (the CLUSTER_DOCUMENTS step).
    both    Also cluster the leftovers again (the second pass of MATCH_TOPICS). No language model judges the clusters of
            a new seed, so a cluster counts as settled when at least half of its posts sat in settled clusters of the
            stored run. Everything else goes to the leftovers.
    second  Keep the leftovers of the stored run and change only the seed of the second pass.

Usage (jobs run one after another in one process):
    docker exec -i overhaul-processor-1 python - SERIES MODE RUN,RUN SEED,SEED MIN_FREE_MB < cluster_seeds.py > labels.jsonl
"""

from __future__ import annotations

import base64
import gc
import json
import os
import sys
import time

import numpy as np
from pymongo import MongoClient
from pymongo.database import Database

from trend_processor.processing.clustering import (
    center,
    cluster,
    reduce,
    renumber_by_size,
    unit_rows,
)
from trend_processor.processing.matching import assign_loose_posts
from trend_processor.steps.match_topics import topic_centroid
from trend_processor.worker.schemas import ProcessingParameters

IDENTITY = "597763011bd251f5"
WAIT_SECONDS, WAIT_ROUNDS = 30, 40
# Second-pass label of a post that never reached the second pass; -1 means it did and found no cluster.
NOT_ASKED = -2


def free_mb() -> int:
    """Return the memory the kernel can still hand out, in MB."""

    with open("/proc/meminfo", encoding="ascii") as handle:
        return next(int(line.split()[1]) // 1024 for line in handle if line.startswith("MemAvailable"))


def wait_for_memory(needed: int) -> int:
    """Block until enough memory is free.

    Args:
        needed: Free memory required, in MB.

    Returns:
        Free memory when the job may start.

    Raises:
        MemoryError: The machine stayed short of memory for twenty minutes.
    """

    for _ in range(WAIT_ROUNDS):
        if (free := free_mb()) >= needed:
            return free
        print(f"waiting for memory: {free} MB free, {needed} needed", file=sys.stderr, flush=True)
        time.sleep(WAIT_SECONDS)
    raise MemoryError(f"less than {needed} MB free")


def load_window(db: Database, run_id: str) -> tuple[list[dict], np.ndarray]:
    """Load the clustered posts of a run in the order the processor used, with their vectors.

    Args:
        db: Lab database.
        run_id: Run.

    Returns:
        Post rows ordered by document ID and the matching unit vectors.
    """

    fields = {"document_id": 1, "cluster_label": 1, "regroup_label": 1, "topic_id": 1, "assigned_by": 1}
    rows = list(db.run_documents.find({"run_id": run_id, "excluded_reason": None}, fields).sort("document_id", 1))
    position = {row["document_id"]: index for index, row in enumerate(rows)}
    vectors = np.zeros((len(rows), 1024), dtype=np.float32)
    found, ids = 0, list(position)
    for start in range(0, len(ids), 2000):
        chunk = [f"{document_id}:{IDENTITY}" for document_id in ids[start:start + 2000]]
        for entry in db.document_embeddings.find({"_id": {"$in": chunk}}, {"document_id": 1, "vector": 1}):
            vectors[position[entry["document_id"]]] = np.frombuffer(entry["vector"], dtype="<f4")
            found += 1
    if found != len(rows):
        raise RuntimeError(f"{len(rows) - found} posts of {run_id} have no vector")
    return rows, vectors


def settled_labels(db: Database, run_id: str) -> tuple[set[int], set[str]]:
    """Tell which first-pass clusters the stored run settled, and which topics they fed.

    Args:
        db: Lab database.
        run_id: Run.

    Returns:
        Labels whose posts never reached the second pass, and the topics that got a first-pass cluster.
    """

    settled, topics = set(), set()
    for row in db.run_clusters.find({"run_id": run_id, "regrouped": {"$ne": True}}, {"label": 1, "decision": 1}):
        decision = row.get("decision") or {}
        if decision.get("topic_id"):
            topics.add(decision["topic_id"])
        if decision.get("topic_id") or decision.get("reason") != "NOT_ONE_STORY":
            settled.add(row["label"])
    return settled, topics


def leftover_mask(rows: list[dict], labels: np.ndarray, settled: set[int], topics: set[str]) -> np.ndarray:
    """Return which posts go to the second pass for a new set of first-pass labels.

    Args:
        rows: Post rows of the stored run.
        labels: First-pass labels of the new seed.
        settled: Settled labels of the stored run.
        topics: Topics that had a first-pass cluster in the stored run.

    Returns:
        Boolean mask over the posts.
    """

    stored = np.array([row["cluster_label"] in settled for row in rows])
    kept = [label for label in range(labels.max() + 1) if stored[labels == label].mean() >= 0.5]
    claimed = np.array([row.get("assigned_by") == "LOOSE" and row.get("topic_id") in topics for row in rows])
    return ~np.isin(labels, kept) & ~claimed


def merged(keep: tuple[int, int, np.ndarray], drop: tuple[int, int, np.ndarray]) -> tuple[int, int, np.ndarray]:
    """Join the state of two topics the way REVIEW_TOPICS does.

    Args:
        keep: Surviving topic as (latest run, posts, centroid).
        drop: Topic merged into it.

    Returns:
        The more recent state, or the size-weighted mean when both had a cluster in the same run.
    """

    if keep[0] != drop[0]:
        return max(keep, drop, key=lambda state: state[0])
    mean = np.average(np.stack([keep[2], drop[2]]), axis=0, weights=[keep[1], drop[1]])
    return keep[0], keep[1] + drop[1], (mean / np.linalg.norm(mean)).astype(np.float32)


def exact_leftovers(db: Database, series: dict, base: ProcessingParameters, number: int, rows: list[dict], vectors: np.ndarray) -> np.ndarray:
    """Rebuild the exact posts the stored run sent to its second pass.

    Final assignments may have been changed by later steps, so the topics are put back as they stood when MATCH_TOPICS
    ran, and the processor's own rule for single posts decides again.

    Args:
        db: Lab database.
        series: Backtest series.
        base: Parameters of the series.
        number: Run number, from 1.
        rows: Post rows of the run.
        vectors: Their stored vectors.

    Returns:
        Ascending positions into `rows`.
    """

    runs = series["run_ids"][:number]
    # Topic ID to (index of its latest run with a cluster, posts in those clusters, centroid).
    state: dict[str, tuple[int, int, np.ndarray]] = {}
    closed: set[str] = set()
    now: set[str] = set()
    for index, run_id in enumerate(runs):
        own: dict[str, list[dict]] = {}
        # The second pass of the run itself had not happened yet.
        wanted = {"run_id": run_id, "decision.topic_id": {"$ne": None}, **({"regrouped": {"$ne": True}} if index == number - 1 else {})}
        for row in db.run_clusters.find(wanted, {"decision": 1, "size": 1, "label": 1, "centroid": 1}):
            own.setdefault(row["decision"]["topic_id"], []).append(row)
        for topic_id, clusters in own.items():
            ordered = sorted(clusters, key=lambda row: (-row["size"], row["label"]))
            state[topic_id] = (index, sum(row["size"] for row in ordered), np.frombuffer(bytes(topic_centroid(ordered)), dtype="<f4"))
        now = set(own)
        if index == number - 1:
            break
        for check in db.topic_checks.find({"run_id": run_id}, {"kind": 1, "topic_id": 1, "other_topic_id": 1, "outcome": 1}).sort("order", 1):
            keep, drop = check["topic_id"], check.get("other_topic_id")
            if check["kind"] == "MATTER":
                (closed.add if check["outcome"] in ("WATCH", "REMOVED") else closed.discard)(keep)
            elif check["outcome"] == "MERGED":
                state[keep] = merged(state[keep], state.pop(drop))
    ids = sorted(topic_id for topic_id in state if topic_id not in closed)
    centroids = [state[topic_id][2] for topic_id in ids]
    settled, _ = settled_labels(db, runs[-1])
    left = [index for index, row in enumerate(rows) if row["cluster_label"] not in settled]
    claimed = assign_loose_posts(vectors[left], ids, np.stack(centroids), vectors.mean(axis=0), base.matching)
    return np.array([index for index, topic_id in zip(left, claimed, strict=True) if topic_id not in now])


def group(vectors: np.ndarray, params: ProcessingParameters) -> tuple[np.ndarray, np.ndarray]:
    """Centre, reduce and cluster vectors exactly like the processor.

    Args:
        vectors: Stored unit vectors.
        params: Run parameters, including the seed.

    Returns:
        Final labels and the reduced vectors.
    """

    reduced = reduce(center(unit_rows(vectors))[0], params)
    return np.asarray(renumber_by_size(cluster(reduced, params)), dtype=np.int16), reduced


def pack(values: np.ndarray) -> str:
    """Return an array as base64 text."""

    return base64.b64encode(values.tobytes()).decode("ascii")


def main() -> None:
    """Run every requested job in order and print one line each."""

    series_name, mode, run_list, seed_list, needed = sys.argv[1:6]
    db = MongoClient(os.environ["PROCESSOR_MONGODB_URI"])[os.environ["PROCESSOR_MONGODB_DATABASE"]]
    series = db.backtest_series.find_one({"name": series_name})
    base = ProcessingParameters.model_validate(series["parameters"])
    small = {"min_cluster_size": base.matching.regroup_min_cluster_size}
    for number in map(int, run_list.split(",")):
        run_id = series["run_ids"][number - 1]
        wait_for_memory(int(needed))
        rows, vectors = load_window(db, run_id)
        settled, topics = settled_labels(db, run_id)
        stored = np.array([row["cluster_label"] if row["cluster_label"] is not None else -1 for row in rows], dtype=np.int16)
        for seed in map(int, seed_list.split(",")):
            free, started = wait_for_memory(int(needed)), time.perf_counter()
            params = base.model_copy(update={"seed": seed})
            line = {"series": series_name, "run": number, "seed": seed, "posts": len(rows), "free_mb": free}
            labels = stored
            if mode != "second":
                labels, _ = group(vectors, params)
                line["labels"] = pack(labels)
                line["same_as_stored"] = bool(np.array_equal(labels, stored))
            if mode != "first":
                left = (exact_leftovers(db, series, base, number, rows, vectors) if mode == "second"
                        else np.flatnonzero(leftover_mask(rows, labels, settled, topics)))
                second = np.full(len(rows), NOT_ASKED, dtype=np.int16)
                second[left], _ = group(vectors[left], params.model_copy(update=small))
                line.update(second=pack(second), leftovers=len(left))
            line["seconds"] = round(time.perf_counter() - started, 1)
            print(json.dumps(line), flush=True)
            print(f"run {number} seed {seed} {line['seconds']} s, {free} MB free, same {line.get('same_as_stored')}", file=sys.stderr, flush=True)
            gc.collect()
        del rows, vectors
        gc.collect()


if __name__ == "__main__":
    main()
