"""Run the second pass with the posts the pipeline uses today, and again with the loose posts it sets aside.

Read only on MongoDB, no language model. The first pass keeps its stored clusters. Prints one line per run with what is
needed to tell hot clusters, then one line per seed and set of posts.

Usage (behind `cluster_seeds.py` without its last block):
    ... | docker exec -i overhaul-processor-1 python - SERIES RUN,RUN SEED,SEED MIN_FREE_MB > loose.jsonl
"""

from __future__ import annotations

from datetime import timedelta

CURRENT, WITH_LOOSE = "current", "with_loose"


def logged_posts(db: Database, run_id: str) -> int | None:
    """Return how many posts the stored run logged for its second pass, or None without a log line."""

    row = db.run_logs.find_one({"run_id": run_id, "message": "leftover posts clustered again"}, sort=[("at", -1)])
    return row["fields"]["documents"] if row else None


def codes(values: list[str | None]) -> np.ndarray:
    """Number distinct values from 0; a missing value is -1."""

    order = {value: index for index, value in enumerate(sorted({value for value in values if value}))}
    return np.array([order.get(value, -1) for value in values], dtype=np.int32)


def details(db: Database, run_id: str, rows: list[dict]) -> dict:
    """Describe the posts of a run without text: recent or not, source, channel, stored second-pass cluster.

    Args:
        db: Lab database.
        run_id: Run.
        rows: Post rows from `load_window`.

    Returns:
        Packed arrays in the order of `rows`.
    """

    fields = {"document_id": 1, "published_at": 1, "source": 1, "channel": 1, "evaluated_at": 1}
    full = list(db.run_documents.find({"run_id": run_id, "excluded_reason": None}, fields).sort("document_id", 1))
    if [row["document_id"] for row in full] != [row["document_id"] for row in rows]:
        raise RuntimeError(f"posts of {run_id} changed while reading")
    end = full[0]["evaluated_at"]
    recent = np.array([end - timedelta(hours=24) < row["published_at"] <= end for row in full], dtype=np.int8)
    topics = {int(row["label"]) for row in db.run_clusters.find({"run_id": run_id, "regrouped": True, "decision.topic_id": {"$ne": None}}, {"label": 1})}
    return {"recent": pack(recent), "source": pack(codes([row["source"] for row in full])), "channel": pack(codes([row.get("channel") for row in full])),
            "stored_second": pack(np.array([-1 if row.get("regroup_label") is None else row["regroup_label"] for row in rows], dtype=np.int16)),
            "stored_second_topics": sorted(topics)}


def compare_pools() -> None:
    """Run every seed on both sets of posts, one job at a time."""

    name, run_list, seed_list, needed = sys.argv[1:5]
    db = MongoClient(os.environ["PROCESSOR_MONGODB_URI"])[os.environ["PROCESSOR_MONGODB_DATABASE"]]
    series = db.backtest_series.find_one({"name": name})
    base = ProcessingParameters.model_validate(series["parameters"])
    small = {"min_cluster_size": base.matching.regroup_min_cluster_size}
    for number in map(int, run_list.split(",")):
        run_id = series["run_ids"][number - 1]
        wait_for_memory(int(needed))
        rows, vectors = load_window(db, run_id)
        settled, _ = settled_labels(db, run_id)
        current = exact_leftovers(db, series, base, number, rows, vectors)
        everything = np.array([index for index, row in enumerate(rows) if row["cluster_label"] not in settled])
        logged = logged_posts(db, run_id)
        print(json.dumps({"kind": "run", "series": name, "run": number, "current": len(current), "with_loose": len(everything),
                          "logged": logged, **details(db, run_id, rows)}), flush=True)
        if logged != len(current):
            print(f"run {number} skipped: {len(current)} posts rebuilt, {logged} logged", file=sys.stderr, flush=True)
            continue
        for seed in map(int, seed_list.split(",")):
            for pool, chosen in ((CURRENT, current), (WITH_LOOSE, everything)):
                free, started = wait_for_memory(int(needed)), time.perf_counter()
                labels = np.full(len(rows), NOT_ASKED, dtype=np.int16)
                labels[chosen], _ = group(vectors[chosen], base.model_copy(update={**small, "seed": seed}))
                seconds = round(time.perf_counter() - started, 1)
                print(json.dumps({"kind": "job", "series": name, "run": number, "seed": seed, "pool": pool, "labels": pack(labels), "seconds": seconds}),
                      flush=True)
                print(f"run {number} seed {seed} {pool} {seconds} s, {free} MB free", file=sys.stderr, flush=True)
                gc.collect()


if __name__ == "__main__":
    compare_pools()
