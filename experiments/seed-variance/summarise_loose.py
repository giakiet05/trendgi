"""Compare the second pass with and without the loose posts set aside, next to what a new seed alone does.

Usage: python summarise_loose.py LOOSE.jsonl STORED.jsonl OUT.json
"""

from __future__ import annotations

import base64
import json
import sys
from collections import defaultdict
from itertools import combinations
from pathlib import Path

import numpy as np
from measures import fate, hot_clusters, matched, own_cluster, spread
from summarise import TRUTH, lines, share_table, truth_of, unpack

CURRENT, WITH_LOOSE, EVENT_MIN = "current", "with_loose", 40


def packed(text: str, dtype: type) -> np.ndarray:
    """Read an array packed with another integer type than labels."""

    return np.frombuffer(base64.b64decode(text), dtype=dtype)


def fates(old: np.ndarray, new: np.ndarray, chosen: set[int]) -> list[str]:
    """Return what happened to the chosen old clusters, on the posts both clusterings saw."""

    shared = (old > -2) & (new > -2)
    return [fate(old[shared] == label, new[shared]) for label in sorted(chosen)]


def kept_share(outcomes: list[str]) -> float | None:
    """Return the share of clusters kept, or None without clusters."""

    return sum(value == "kept" for value in outcomes) / len(outcomes) if outcomes else None


def compare_series(runs: dict[int, dict], jobs: list[dict], items: dict[int, list[str]], truth: dict[str, str], events: set[str]) -> dict:
    """Summarise one series.

    Args:
        runs: Description of every run by number.
        jobs: Labels per run, seed and set of posts.
        items: Content item IDs per run; empty for a series without event labels.
        truth: Event label per content item.
        events: Labelled events.

    Returns:
        Cluster counts, fates against another seed and against the other set of posts, new clusters and labelled events.
    """

    table: dict[int, dict[tuple[str, int], np.ndarray]] = defaultdict(dict)
    for job in jobs:
        table[job["run"]][job["pool"], job["seed"]] = unpack(job["labels"])
    seeds = sorted({job["seed"] for job in jobs})
    count = {pool: {seed: 0 for seed in seeds} for pool in (CURRENT, WITH_LOOSE)}
    hot_count = {pool: {seed: 0 for seed in seeds} for pool in (CURRENT, WITH_LOOSE)}
    by_pool, by_pair = defaultdict(list), defaultdict(lambda: defaultdict(list))
    fresh = defaultdict(int)
    cases: dict[tuple[int, str], dict[tuple[str, int], bool]] = defaultdict(dict)
    stored_topics, lost = [], []
    for number, labels in sorted(table.items()):
        run = runs[number]
        recent, source, channel = packed(run["recent"], np.int8) > 0, packed(run["source"], np.int32), packed(run["channel"], np.int32)
        hot = {key: hot_clusters(value, recent, source, channel) for key, value in labels.items()}
        for (pool, seed), value in labels.items():
            count[pool][seed] += int(value.max()) + 1
            hot_count[pool][seed] += len(hot[pool, seed])
        for seed in seeds:
            old, new = labels[CURRENT, seed], labels[WITH_LOOSE, seed]
            by_pool["all"] += fates(old, new, set(range(old.max() + 1)))
            by_pool["hot"] += fates(old, new, hot[CURRENT, seed])
            same = matched(old, new, old > -2)
            loose = (new > -2) & (old == -2)
            fresh["loose_posts"] += int(loose.sum())
            fresh["loose_posts_in_clusters"] += int((loose & (new >= 0)).sum())
            for label in range(new.max() + 1):
                members = new == label
                mostly_loose, is_hot = loose[members].mean() >= 0.5, label in hot[WITH_LOOSE, seed]
                fresh["new"] += label not in same
                fresh["new_hot"] += label not in same and is_hot
                fresh["mostly_loose"] += bool(mostly_loose)
                fresh["mostly_loose_hot"] += bool(mostly_loose and is_hot)
        for one, two in combinations(seeds, 2):
            for first, second in ((one, two), (two, one)):
                old, new = labels[CURRENT, first], labels[CURRENT, second]
                by_pair["all"][one, two] += fates(old, new, set(range(old.max() + 1)))
                by_pair["hot"][one, two] += fates(old, new, hot[CURRENT, first])
                # The same count of new clusters when only the seed changes, twenty ordered pairs instead of five seeds.
                same = matched(old, new, old > -2)
                fresh["new_other_seed_only"] += len(set(range(new.max() + 1)) - set(same))
                fresh["new_hot_other_seed_only"] += len(hot[CURRENT, second] - set(same))
        stored = unpack(run["stored_second"])
        for seed in seeds:
            for pool in (CURRENT, WITH_LOOSE):
                seen = labels[pool, seed]
                stored_topics += [(pool, seed, value) for value in fates(stored, seen, set(run["stored_second_topics"]))]
        outcome = dict(zip(sorted(run["stored_second_topics"]), fates(stored, labels[WITH_LOOSE, 42], set(run["stored_second_topics"])), strict=True))
        lost += [{"run": number, "cluster": label, "outcome": value} for label, value in outcome.items() if value != "kept"]
        if items:
            names = truth_of(items[number], truth)
            for event in events:
                for key, value in labels.items():
                    mask = (names == event) & (value > -2)
                    if mask.sum() >= EVENT_MIN:
                        cases[number, event][key] = own_cluster(value, mask, (names != "") & (value > -2))[0]
    result = {"runs": sorted(table), "seeds": seeds, "clusters": {pool: spread(list(count[pool].values())) for pool in count},
              "hot_clusters": {pool: spread(list(hot_count[pool].values())) for pool in hot_count}}
    for kind in ("all", "hot"):
        pairs = [kept_share(outcomes) for outcomes in by_pair[kind].values()]
        result[f"{kind}_clusters_other_pool_same_seed"] = share_table(by_pool[kind])
        result[f"{kind}_clusters_same_pool_other_seed"] = share_table(value for outcomes in by_pair[kind].values() for value in outcomes)
        result[f"{kind}_kept_share_by_seed_pair"] = spread([share for share in pairs if share is not None])
    result["totals_over_seeds_and_runs"] = dict(fresh)
    result["stored_topic_clusters"] = {pool: {"stored_seed": share_table(value for name, seed, value in stored_topics if name == pool and seed == 42),
                                              "other_seeds": share_table(value for name, seed, value in stored_topics if name == pool and seed != 42)}
                                       for pool in (CURRENT, WITH_LOOSE)}
    result["stored_topic_clusters_changed_at_stored_seed"] = lost
    if items:
        result["events"] = events_table(cases, seeds)
    return result


def events_table(cases: dict[tuple[int, str], dict[tuple[str, int], bool]], seeds: list[int]) -> dict:
    """Count the labelled events found with each set of posts and list those that changed.

    Args:
        cases: For each run and event, whether it was found per set of posts and seed; missing when too few posts.
        seeds: Seeds.

    Returns:
        Found events per seed, and per run and event the seeds in which it was found with each set of posts.
    """

    found = {pool: {seed: sum(case.get((pool, seed), False) for case in cases.values()) for seed in seeds} for pool in (CURRENT, WITH_LOOSE)}
    rows = []
    for (number, event), case in sorted(cases.items()):
        counts = {pool: sum(case.get((pool, seed), False) for seed in seeds) for pool in (CURRENT, WITH_LOOSE)}
        rows.append({"run": number, "event": event, "enough_posts": {pool: (pool, seeds[0]) in case for pool in counts}, "found_in_seeds": counts})
    return {"found_by_seed": found, "found": {pool: spread(list(values.values())) for pool, values in found.items()}, "cases": rows}


def main() -> None:
    """Read the jobs and write the summary."""

    loose, stored, out = sys.argv[1:4]
    runs, jobs = defaultdict(dict), defaultdict(list)
    for line in lines(loose):
        if line["kind"] == "run":
            runs[line["series"]][line["run"]] = line
        else:
            jobs[line["series"]].append(line)
    items = {line["run"]: line["items"] for line in lines(stored) if line["kind"] == "run" and "items" in line}
    truth = {row["content_item_id"]: row["label"] for row in lines(str(TRUTH / "labels.jsonl")) if not row["unsure"]}
    events = set(json.loads((TRUTH / "benchmark.json").read_text(encoding="utf-8"))["events"])
    summary = {name: {"posts": {number: {key: run[key] for key in ("current", "with_loose", "logged")} for number, run in runs[name].items()},
                      **compare_series(runs[name], jobs[name], items if name == "overhaul3-regroup" else {}, truth, events)}
               for name in jobs}
    Path(out).write_text(json.dumps(summary, ensure_ascii=False, indent=1) + "\n", encoding="utf-8")


if __name__ == "__main__":
    main()
