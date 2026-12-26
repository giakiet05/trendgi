"""Turn the labels of every seed into the numbers of the report. Offline, needs only NumPy.

Usage: python summarise.py STORED.jsonl PROD.jsonl LABELLED.jsonl KOSMIK.jsonl TRACES.jsonl OUT.json
"""

from __future__ import annotations

import base64
import json
import sys
from collections import Counter, defaultdict
from collections.abc import Iterable
from itertools import permutations
from pathlib import Path

import numpy as np
from measures import (
    best_group,
    checks_met,
    event_scores,
    fate,
    own_cluster,
    spread,
)

HERE = Path(__file__).resolve().parent
TRUTH = HERE.parent / "ground-truth" / "sets" / "benchmark-66k-v2"
FATES = ("kept", "glued", "split", "dissolved")
STORED_SEED, FIRST_MIN, BOTH_MIN = 42, 100, 40


def lines(path: str) -> list[dict]:
    """Read a JSON lines file."""

    return [json.loads(line) for line in Path(path).read_text(encoding="utf-8").splitlines() if line.strip()]


def unpack(text: str) -> np.ndarray:
    """Read labels packed by `cluster_seeds.py`."""

    return np.frombuffer(base64.b64decode(text), dtype=np.int16).astype(int)


def both_passes(first: np.ndarray, second: np.ndarray) -> np.ndarray:
    """Join two passes: a post with a second-pass cluster takes it, under a label unused by the first pass."""

    return np.where(second >= 0, second + first.max() + 1, first)


def truth_of(items: list[str], labels: dict[str, str]) -> np.ndarray:
    """Return the event label of every post; an empty string is unsure or unlabelled."""

    return np.array([labels.get(item, "") for item in items])


def share_table(outcomes: Iterable[str]) -> dict:
    """Count the four outcomes and give their shares."""

    counts = Counter(outcomes)
    total = sum(counts.values())
    return {"clusters": total, **{name: {"count": counts[name], "share": round(counts[name] / total, 3) if total else None} for name in FATES}}


def topic_fates(stored: dict, jobs: list[dict]) -> dict:
    """Compare every topic cluster of the stored runs with each other seed.

    Args:
        stored: Stored runs by number.
        jobs: Lines of `cluster_seeds.py` of one series.

    Returns:
        Outcomes overall, by seed, by run and by cluster size, plus how many topic clusters survive every seed.
    """

    by_seed, by_run, by_size, history = defaultdict(list), defaultdict(list), defaultdict(list), defaultdict(list)
    for job in jobs:
        if job["seed"] == STORED_SEED:
            continue
        run, labels = stored[job["run"]], unpack(job["labels"])
        first = unpack(run["first"])
        for label in run["topics_first"]:
            old = first == label
            result = fate(old, labels)
            by_seed[job["seed"]].append(result)
            by_run[job["run"]].append(result)
            by_size["100-199" if old.sum() < 200 else "200-499" if old.sum() < 500 else "500+"].append(result)
            history[job["run"], label].append(result)
    kept = [sum(value == "kept" for value in values) / len(values) for values in history.values()]
    return {"all": share_table(value for values in by_seed.values() for value in values),
            "by_seed": {seed: share_table(values) for seed, values in sorted(by_seed.items())},
            "by_run": {run: share_table(values) for run, values in sorted(by_run.items())},
            "by_size": {size: share_table(values) for size, values in sorted(by_size.items())},
            "topic_clusters": len(kept), "kept_in_every_seed": sum(value == 1 for value in kept),
            "kept_in_half_or_less": sum(value <= 0.5 for value in kept),
            "clusters_per_run": {seed: spread([int(unpack(job["labels"]).max()) + 1 for job in jobs if job["seed"] == seed])["mean"]
                                 for seed in sorted({job["seed"] for job in jobs})}}


def every_pair(jobs: list[dict]) -> dict:
    """Compare every seed with every other, on all clusters, to tell whether the stored seed is unusual.

    Args:
        jobs: Lines of `cluster_seeds.py` of one series.

    Returns:
        For each seed, the share of its clusters the other seeds kept, and its number of clusters over the runs.
    """

    runs: dict[int, dict[int, np.ndarray]] = defaultdict(dict)
    for job in jobs:
        runs[job["run"]][job["seed"]] = unpack(job["labels"])
    outcomes, clusters = defaultdict(list), Counter()
    for by_seed in runs.values():
        for seed, labels in by_seed.items():
            clusters[seed] += int(labels.max()) + 1
        for one, two in permutations(by_seed, 2):
            outcomes[one].extend(fate(by_seed[one] == label, by_seed[two]) for label in range(by_seed[one].max() + 1))
    return {seed: {"clusters": clusters[seed], "kept_by_other_seeds": share_table(outcomes[seed])["kept"]["share"]} for seed in sorted(outcomes)}


def labelled_events(stored: dict, jobs: list[dict], truth: dict[str, str], limits: dict[str, dict], second_pass: bool) -> dict:
    """Score the labelled events for every seed.

    Args:
        stored: Stored runs by number.
        jobs: Lines of `cluster_seeds.py` for the labelled series.
        truth: Event label per content item; unsure posts are missing.
        limits: Clustering expectations per event.
        second_pass: Score both passes together instead of the first alone.

    Returns:
        Per seed the events with a cluster of their own and the expectations met, and per event how often seeds agree.
    """

    smallest = BOTH_MIN if second_pass else FIRST_MIN
    found: dict[tuple[int, str], dict[int, bool]] = defaultdict(dict)
    windows: dict[int, dict[str, list]] = defaultdict(lambda: defaultdict(list))
    for job in jobs:
        labels = unpack(job["labels"])
        if second_pass:
            labels = both_passes(labels, unpack(job["second"]))
        names = truth_of(stored[job["run"]]["items"], truth)
        known = names != ""
        for event in limits:
            mask = names == event
            if mask.sum() >= smallest:
                found[job["run"], event][job["seed"]] = own_cluster(labels, mask, known)[0]
                windows[job["seed"]][event].append((labels, mask, known))
    seeds = sorted(windows)
    scores = {seed: {event: event_scores(windows[seed][event]) for event in windows[seed]} for seed in seeds}
    met = {seed: {event: checks_met(scores[seed][event], limits[event]) for event in scores[seed]} for seed in seeds}
    cases = list(found.values())
    return {
        "cases": len(cases), "events": len(windows[seeds[0]]), "expectations": 3 * len(windows[seeds[0]]),
        "found_by_seed": {seed: sum(case[seed] for case in cases) for seed in seeds},
        "found": spread([sum(case[seed] for case in cases) for seed in seeds]),
        "same_answer_in_every_seed": sum(len(set(case.values())) == 1 for case in cases),
        "always_found": sum(all(case.values()) for case in cases), "never_found": sum(not any(case.values()) for case in cases),
        "events_ever_found_by_seed": {seed: len({event for (_, event), case in found.items() if case[seed]}) for seed in seeds},
        "met_by_seed": {seed: sum(met[seed].values()) for seed in seeds}, "met": spread([sum(met[seed].values()) for seed in seeds]),
        "met_by_event": {event: [met[seed][event] for seed in seeds] for event in sorted(windows[seeds[0]])},
        "scores_by_event": {event: {"coverage": spread([scores[seed][event][0] for seed in seeds]),
                                    "purity": spread([scores[seed][event][1] for seed in seeds])} for event in sorted(windows[seeds[0]])},
        "found_by_event": {event: {seed: sum(case[seed] for (_, name), case in found.items() if name == event) for seed in seeds}
                           | {"runs": sum(name == event for _, name in found)} for event in sorted(windows[seeds[0]])},
    }


def stories_by_seed(stored: dict, jobs: list[dict], kosmik: list[dict], specs: dict) -> dict:
    """Tell in which seeds each mixed story got a clean cluster of its own.

    Args:
        stored: Stored prod runs by number.
        jobs: First-pass labels of the prod series.
        kosmik: Second-pass labels of the KOSMIK run.
        specs: `stories.json`.

    Returns:
        Best cluster per seed and the number of other seeds that isolate the story.
    """

    result = {}
    for key, spec in specs.items():
        field, source = ("second", kosmik) if spec["pass"] == "second" else ("labels", jobs)
        story = np.zeros(len(unpack(stored[spec["run"]]["first"])), dtype=bool)
        story[stored[spec["run"]]["stories"][key]] = True
        seeds = {}
        for job in source:
            if job["run"] != spec["run"]:
                continue
            labels = unpack(job[field])
            # -2 marks posts the second pass never saw; they cannot be found there.
            reachable = story & (labels > -2)
            inside = np.bincount(labels[(labels >= 0) & reachable], minlength=labels.max() + 1)
            seeds[job["seed"]] = best_group(np.bincount(labels[labels >= 0]), inside, int(reachable.sum()), min_size=1)
        others = [entry["separable"] for seed, entry in seeds.items() if seed != STORED_SEED]
        result[key] = {"other_seeds": len(others), "separated_in": sum(others), "by_seed": seeds}
    return result


def main() -> None:
    """Read every input and write the summary."""

    stored_path, prod_path, labelled_path, kosmik_path, trace_path, out = sys.argv[1:7]
    stored: dict[str, dict] = defaultdict(dict)
    following = defaultdict(list)
    for line in lines(stored_path):
        if line["kind"] == "run":
            stored[line["series"]][line["run"]] = line
        else:
            following[line["series"]].extend(line["fates"])
    truth = {row["content_item_id"]: row["label"] for row in lines(str(TRUTH / "labels.jsonl")) if not row["unsure"]}
    events = json.loads((TRUTH / "benchmark.json").read_text(encoding="utf-8"))["events"]
    limits = {name: entry["clustering"] for name, entry in events.items() if entry["tier"] == "core"}
    prod, labelled, kosmik = lines(prod_path), lines(labelled_path), lines(kosmik_path)
    summary = {
        "jobs": {"prod": len(prod), "labelled": len(labelled), "kosmik": len(kosmik)},
        "stored_seed_reproduced": {"prod": [job["same_as_stored"] for job in prod if job["seed"] == STORED_SEED],
                                   "labelled": [job["same_as_stored"] for job in labelled if job["seed"] == STORED_SEED]},
        "seconds": {"prod": spread([job["seconds"] for job in prod]), "labelled": spread([job["seconds"] for job in labelled])},
        "topic_clusters": {"prod": topic_fates(stored["overhaul3-prod"], prod),
                           "labelled": topic_fates(stored["overhaul3-regroup"], labelled)},
        "all_clusters_every_pair_of_seeds": {"prod": every_pair(prod), "labelled": every_pair(labelled)},
        "next_run_same_seed": {name: share_table(values) for name, values in following.items()},
        "events_first_pass": labelled_events(stored["overhaul3-regroup"], labelled, truth, limits, second_pass=False),
        "events_both_passes": labelled_events(stored["overhaul3-regroup"], labelled, truth, limits, second_pass=True),
        "mixed_by_seed": stories_by_seed(stored["overhaul3-prod"], prod, kosmik, json.loads((HERE / "stories.json").read_text(encoding="utf-8"))),
        "mixed_traces": lines(trace_path),
    }
    Path(out).write_text(json.dumps(summary, ensure_ascii=False, indent=1) + "\n", encoding="utf-8")


if __name__ == "__main__":
    main()
