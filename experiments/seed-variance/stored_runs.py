"""Export what the seed study needs from the stored runs: labels, topic clusters, event labels and story masks.

Read only on MongoDB. Prints one JSON line per run with IDs, numbers and masks, never post text. The last lines compare
every two consecutive runs of a series at the fixed seed, on the posts both runs hold.

Usage (behind `cluster_seeds.py` without its last block, and `measures.py`):
    ... | docker exec -i -e STORIES="$(cat stories.json)" overhaul-processor-1 python - > stored.jsonl
"""

from __future__ import annotations

SERIES_RUNS = {"overhaul3-regroup": [5, 11, 17, 23, 29, 35, 41, 47, 53, 59], "overhaul3-prod": [2, 4, 9, 14, 21, 26, 28]}


def topic_clusters(db: Database, run_id: str) -> tuple[list[int], list[int]]:
    """Return the first-pass and second-pass clusters of a run that fed a topic."""

    first, second = [], []
    for row in db.run_clusters.find({"run_id": run_id, "decision.topic_id": {"$ne": None}}, {"label": 1, "regrouped": 1}).sort("label", 1):
        (second if row.get("regrouped") else first).append(int(row["label"]))
    return first, second


def labels_of(db: Database, run_id: str) -> tuple[list[dict], np.ndarray, np.ndarray]:
    """Return the clustered posts of a run in document order with their first-pass and second-pass labels."""

    fields = {"_id": 0, "document_id": 1, "content_item_id": 1, "cluster_label": 1, "regroup_label": 1}
    rows = list(db.run_documents.find({"run_id": run_id, "excluded_reason": None}, fields).sort("document_id", 1))
    first, second = (np.array([-1 if row.get(name) is None else row[name] for row in rows], dtype=np.int16)
                     for name in ("cluster_label", "regroup_label"))
    return rows, first, second


def story_positions(db: Database, rows: list[dict], pattern: str, chars: int) -> list[int]:
    """Return the positions of the posts whose opening matches a story."""

    return np.flatnonzero(story_mask(db, rows, pattern, chars)).tolist()


def export() -> None:
    """Print the chosen runs, then the comparison of consecutive runs."""

    db = MongoClient(os.environ["PROCESSOR_MONGODB_URI"])[os.environ["PROCESSOR_MONGODB_DATABASE"]]
    stories = json.loads(os.environ["STORIES"])
    for name, chosen in SERIES_RUNS.items():
        runs = db.backtest_series.find_one({"name": name})["run_ids"]
        before: dict[str, int] = {}
        kept_before: list[int] = []
        for number, run_id in enumerate(runs, start=1):
            rows, first, second = labels_of(db, run_id)
            in_first, in_second = topic_clusters(db, run_id)
            if number in chosen:
                line = {"kind": "run", "series": name, "run": number, "first": pack(first), "second": pack(second),
                        "topics_first": in_first, "topics_second": in_second}
                if name == "overhaul3-regroup":
                    line["items"] = [row["content_item_id"] for row in rows]
                else:
                    line["stories"] = {key: story_positions(db, rows, spec["pattern"], spec["chars"])
                                       for key, spec in stories.items() if spec["run"] == number}
                print(json.dumps(line), flush=True)
            if before:
                shared = np.array([before.get(row["document_id"], -2) for row in rows])
                here = shared > -2
                old, new = shared[here], first[here]
                outcomes = [fate(old == label, new) for label in kept_before if (old == label).any()]
                print(json.dumps({"kind": "next", "series": name, "run": number, "shared_posts": int(here.sum()), "fates": outcomes}), flush=True)
            before = {row["document_id"]: int(label) for row, label in zip(rows, first, strict=True)}
            kept_before = in_first


if __name__ == "__main__":
    export()
