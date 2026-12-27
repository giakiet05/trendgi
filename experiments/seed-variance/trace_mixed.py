"""Find the step that glued other posts to a story: vectors, UMAP, the HDBSCAN size limit or its choice of cluster.

Read only on MongoDB, no language model. Runs inside the processor container behind `measures.py` and
`cluster_seeds.py`, whose functions it uses. Prints one JSON line per story, without any post text.

Usage:
    (sed '/^if __name__/,$d' cluster_seeds.py; cat measures.py trace_mixed.py | grep -v '^from __future__') |
        docker exec -i -e STORIES="$(cat stories.json)" overhaul-processor-1 python - SERIES MIN_FREE_MB > traces.jsonl
"""

from __future__ import annotations

import re
import unicodedata

NEIGHBOURS, SMALLEST_BRANCH = 10, 20


def story_mask(db: Database, rows: list[dict], pattern: str, chars: int) -> np.ndarray:
    """Mark the posts whose opening matches the keywords of a story.

    Args:
        db: Lab database.
        rows: Post rows.
        pattern: Regular expression over lower-case text.
        chars: Characters read from the start of a post.

    Returns:
        Boolean mask over the posts.
    """

    position, search = {row["document_id"]: index for index, row in enumerate(rows)}, re.compile(pattern).search
    result, ids = np.zeros(len(rows), dtype=bool), list(position)
    for start in range(0, len(ids), 2000):
        for entry in db.item_documents.find({"_id": {"$in": ids[start:start + 2000]}}, {"analysis_text": 1}):
            text = " ".join(unicodedata.normalize("NFC", entry.get("analysis_text") or "").lower().split())
            result[position[entry["_id"]]] = bool(search(text[:chars]))
    return result


def neighbour_shares(points: np.ndarray, story: np.ndarray, cluster_mask: np.ndarray, *, cosine: bool) -> dict:
    """Describe the ten nearest posts of every story post.

    Args:
        points: Vectors of every post that was clustered.
        story: Mask of the story.
        cluster_mask: Mask of the mixed cluster.
        cosine: Compare unit vectors by cosine instead of euclidean distance.

    Returns:
        Shares of neighbours that are the same story, other posts of the mixed cluster, and posts outside it.
    """

    asked = np.flatnonzero(story)
    if cosine:
        near = points[asked] @ points.T
    else:
        near = -((points[asked][:, None, :] - points[None, :, :]) ** 2).sum(axis=2) if len(points) < 2000 else np.stack(
            [-((points - points[index]) ** 2).sum(axis=1) for index in asked])
    near[np.arange(len(asked)), asked] = -np.inf
    top = np.argpartition(-near, NEIGHBOURS, axis=1)[:, :NEIGHBOURS]
    return {"same_story": round(float(story[top].mean()), 3), "stranger_in_cluster": round(float((~story & cluster_mask)[top].mean()), 3),
            "outside": round(float((~story & ~cluster_mask)[top].mean()), 3)}


def tree_branch(points: np.ndarray, story: np.ndarray, *, cosine: bool) -> dict:
    """Merge the given posts bottom up by mean distance and return the branch isolating the story best."""

    from scipy.cluster.hierarchy import linkage

    merges = linkage(points.astype(np.float64), method="average", metric="cosine" if cosine else "euclidean")
    return best_branch(merges[:, :2], story, min_size=SMALLEST_BRANCH)


def condensed_nodes(model: object, story: np.ndarray) -> tuple[dict, np.ndarray, np.ndarray]:
    """Count the story inside every branch of the condensed tree HDBSCAN chooses clusters from.

    Args:
        model: Fitted HDBSCAN model.
        story: Mask of the story.

    Returns:
        Position of each branch by its tree ID, posts per branch, story posts per branch.
    """

    tree = model.condensed_tree_.to_numpy()
    count = len(story)
    branches = sorted({int(value) for value in tree["parent"]} | {int(value) for value in tree["child"] if value >= count})
    where = {branch: index for index, branch in enumerate(branches)}
    sizes, hits = np.zeros(len(branches), dtype=int), np.zeros(len(branches), dtype=int)
    parent_of = {int(row["child"]): int(row["parent"]) for row in tree if row["child"] >= count}
    for row in tree[tree["child"] < count]:
        branch = int(row["parent"])
        while branch is not None:
            sizes[where[branch]] += 1
            hits[where[branch]] += bool(story[int(row["child"])])
            branch = parent_of.get(branch)
    return where, sizes, hits


def trace(db: Database, series: dict, base: ProcessingParameters, key: str, spec: dict) -> dict:
    """Follow one story through every clustering step of its run.

    Args:
        db: Lab database.
        series: Backtest series.
        base: Parameters of the series.
        key: Name of the story.
        spec: Its entry in `stories.json`.

    Returns:
        Measurements of the four steps, all counts and shares.
    """

    from hdbscan import HDBSCAN

    run_id = series["run_ids"][spec["run"] - 1]
    rows, vectors = load_window(db, run_id)
    params, field = base, "cluster_label"
    if spec["pass"] == "second":
        left = exact_leftovers(db, series, base, spec["run"], rows, vectors)
        rows, vectors = [rows[index] for index in left], vectors[left]
        params, field = base.model_copy(update={"min_cluster_size": base.matching.regroup_min_cluster_size}), "regroup_label"
    story = story_mask(db, rows, spec["pattern"], spec["chars"])
    mixed = np.array([row.get(field) == spec["cluster"] for row in rows])
    centred = center(unit_rows(vectors))[0]
    del vectors
    gc.collect()
    result = {"story": key, "posts": len(rows), "cluster_size": int(mixed.sum()), "story_posts": int(story.sum()),
              "story_in_cluster": int((story & mixed).sum()), "near_in_vectors": neighbour_shares(centred, story, mixed, cosine=True)}
    around = np.flatnonzero(story | mixed)
    result["vectors"] = tree_branch(centred[around], story[around], cosine=True)
    reduced = reduce(centred, params)
    result["near_after_umap"] = neighbour_shares(reduced, story, mixed, cosine=False)
    result["umap"] = tree_branch(reduced[around], story[around], cosine=False)
    model = HDBSCAN(min_cluster_size=params.min_cluster_size, min_samples=params.min_samples, metric="euclidean",
                    cluster_selection_method=params.cluster_selection_method, prediction_data=True).fit(reduced)
    labels = np.asarray(model.labels_, dtype=int)
    chosen = np.bincount(labels[mixed & (labels >= 0)]).argmax() if (labels[mixed] >= 0).any() else -1
    result["same_cluster_again"] = bool(chosen >= 0 and np.array_equal(labels == chosen, mixed))
    _, sizes, hits = condensed_nodes(model, story)
    result["hdbscan_tree"] = best_group(sizes, hits, int(story.sum()), min_size=params.min_cluster_size)
    finer = {}
    for size in (60, 40, 20):
        if size < params.min_cluster_size:
            small = HDBSCAN(min_cluster_size=size, min_samples=params.min_samples, metric="euclidean").fit(reduced)
            _, sizes, hits = condensed_nodes(small, story)
            finer[size] = best_group(sizes, hits, int(story.sum()), min_size=size)
    result["hdbscan_tree_with_smaller_limit"] = finer
    counts = np.bincount(labels[labels >= 0])
    inside = np.bincount(labels[(labels >= 0) & story], minlength=len(counts))
    result["chosen"] = best_group(counts, inside, int(story.sum()), min_size=params.min_cluster_size)
    result["story_outside"] = {"own_other_clusters": int((story & ~mixed & (labels >= 0)).sum()), "alone": int((story & ~mixed & (labels < 0)).sum())}
    return result


def trace_all() -> None:
    """Trace every story of `stories.json`, one after another."""

    db = MongoClient(os.environ["PROCESSOR_MONGODB_URI"])[os.environ["PROCESSOR_MONGODB_DATABASE"]]
    series = db.backtest_series.find_one({"name": sys.argv[1]})
    base = ProcessingParameters.model_validate(series["parameters"])
    for key, spec in json.loads(os.environ["STORIES"]).items():
        wait_for_memory(int(sys.argv[2]))
        print(json.dumps(trace(db, series, base, key, spec)), flush=True)
        gc.collect()


if __name__ == "__main__":
    trace_all()
