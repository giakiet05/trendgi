"""Score every arm of the two-stage experiment against full clustering and the trend label set.

    python evaluate.py --runs data/runs --output results/quality.json

An arm is a group of run directories `<arm>-s<seed>` under `--runs` holding `labels.npy`. Each seed is one run of a
one-run lab-style series (one 7-day window, no trend detection: no LLM, so detection checks are not measured), scored
with `trend_scoring.score_series`. Per arm the report gives:
- ARI over all window documents against the full-clustering run of the same seed (outliers count as one label);
- the label-set scores per seed (each seed scored as its own one-run series, then averaged): share of expectations
  met, labels meeting all, per-label coverage, purity, fragments;
- the ECCO (label `ecco`) and Learjet (text mention) cases: main cluster, coverage and purity per seed;
- the acceptance rule of plan 3.6.4 against the `full` arm: at most 5 points lower and no label that met all its
  expectations under full clustering losing one.
"""

from __future__ import annotations

import argparse
import json
import logging
import re
import sys
from collections import Counter
from pathlib import Path

import numpy as np
from sklearn.metrics import adjusted_rand_score
from trend_scoring import RunResult, load_expectations, parse_labels, score_series

from twostage import load_window

logger = logging.getLogger("two_stage.evaluate")
MAX_DROP_POINTS = 5.0
OWN_CLUSTER_SHARE = 0.5


def read_jsonl(path: Path) -> list[dict]:
    """Read a JSON Lines file."""

    return [json.loads(line) for line in path.read_text(encoding="utf-8").splitlines() if line.strip()]


def group_runs(runs_dir: Path) -> dict[str, dict[int, Path]]:
    """Group run directories by arm.

    Args:
        runs_dir: Directory of `<arm>-s<seed>` run directories.

    Returns:
        Seed -> directory per arm, only directories holding `labels.npy`.
    """

    arms: dict[str, dict[int, Path]] = {}
    for directory in sorted(runs_dir.iterdir()):
        match = re.fullmatch(r"(.+)-s(\d+)", directory.name)
        if match and (directory / "labels.npy").exists():
            arms.setdefault(match.group(1), {})[int(match.group(2))] = directory
    return arms


def case_scores(labels: np.ndarray, members: np.ndarray, labeled: np.ndarray | None) -> dict:
    """Describe how one event's documents land in clusters.

    Args:
        labels: Cluster label per window document.
        members: Boolean mask of the event's documents.
        labeled: Boolean mask of documents the purity is measured on (labeled sample for ECCO), or None for all.

    Returns:
        Documents, main cluster, coverage (event documents in it), purity (event share of the cluster, over
        `labeled` when given), cluster size and whether the event has its own cluster (both shares >= 0.5).
    """

    clustered = labels[members & (labels >= 0)]
    if not len(clustered):
        return {"documents": int(members.sum()), "main_cluster": None, "coverage": 0.0, "purity": None, "cluster_size": 0,
                "own_cluster": False}
    main = Counter(clustered.tolist()).most_common(1)[0][0]
    inside = labels == main
    scope = inside if labeled is None else inside & labeled
    purity = float((scope & members).sum() / scope.sum()) if scope.sum() else None
    coverage = float((inside & members).sum() / members.sum())
    return {"documents": int(members.sum()), "main_cluster": int(main), "coverage": round(coverage, 3),
            "purity": None if purity is None else round(purity, 3), "cluster_size": int(inside.sum()),
            "own_cluster": coverage >= OWN_CLUSTER_SHARE and purity is not None and purity >= OWN_CLUSTER_SHARE}


def score_arm(name: str, runs: dict[int, Path], window, labels_by_item: dict, expectations: dict,
              full: dict[int, np.ndarray], ecco: np.ndarray, labeled: np.ndarray, learjet: np.ndarray) -> dict:
    """Score one arm over its seeds.

    Args:
        name: Arm name.
        runs: Seed -> run directory.
        window: Exported window.
        labels_by_item: Parsed trend labels.
        expectations: Expectation table.
        full: Seed -> full-clustering labels (ARI reference).
        ecco: Mask of window documents labeled `ecco`.
        labeled: Mask of window documents with a sure label.
        learjet: Mask of window documents mentioning Learjet.

    Returns:
        Arm report (label-set scores without per-run details, ARI and cases per seed, run facts).
    """

    items = [row["content_item_id"] for row in window.meta]
    seeds = {}
    for seed, directory in sorted(runs.items()):
        labels = np.load(directory / "labels.npy").astype(int)
        topic_of = {item: f"c{label}" for item, label in zip(items, labels.tolist(), strict=True) if label >= 0}
        # One single-run series per seed: cluster IDs of different seeds must never be pooled as one topic.
        report = score_series(labels_by_item, [RunResult(f"{name}-s{seed}", window.evaluated_at, window.present, topic_of)], None,
                              expectations)
        facts = json.loads((directory / "cluster.json").read_text(encoding="utf-8"))
        seeds[seed] = {"ari_vs_full": round(float(adjusted_rand_score(full[seed], labels)), 4) if seed in full else None,
                       "clusters": facts["clusters"], "outlier_share": round(facts["outliers"] / facts["documents"], 3),
                       "expectations_met": report["expectations_met"], "partition_ari_on_labels": report["partition"]["ari"],
                       "labels": {label: {key: entry[key] for key in ("coverage", "purity", "fragments", "all_met")}
                                  for label, entry in report["trends_by_label"].items()},
                       "ecco": case_scores(labels, ecco, labeled), "learjet": case_scores(labels, learjet, None)}
    aris = [entry["ari_vs_full"] for entry in seeds.values() if entry["ari_vs_full"] is not None]
    return {"arm": name, "seeds": sorted(runs),
            "expectations_met_percent": round(float(np.mean([entry["expectations_met"]["percent"] for entry in seeds.values()])), 2),
            "labels_all_met_mean": round(float(np.mean([entry["expectations_met"]["labels_all_met"] for entry in seeds.values()])), 2),
            "partition_ari_on_labels": round(float(np.mean([entry["partition_ari_on_labels"] for entry in seeds.values()])), 4),
            "ari_vs_full_mean": round(float(np.mean(aris)), 4) if aris else None,
            "ecco_own_cluster": sum(entry["ecco"]["own_cluster"] for entry in seeds.values()),
            "learjet_own_cluster": sum(entry["learjet"]["own_cluster"] for entry in seeds.values()),
            "per_seed": seeds}


def verdict(baseline: dict, candidate: dict) -> dict:
    """Apply the plan 3.6.4 acceptance rule (false positives are not measured without trend detection).

    The point change is the mean over seeds. A label regresses when it meets all its expectations under full
    clustering in a majority of seeds but under the candidate in fewer seeds than under full clustering.

    Args:
        baseline: Report of the `full` arm.
        candidate: Report of another arm.

    Returns:
        Point change, regressed labels and the pass flag.
    """

    change = round(candidate["expectations_met_percent"] - baseline["expectations_met_percent"], 2)
    seeds = [seed for seed in candidate["per_seed"] if seed in baseline["per_seed"]]
    regressed = []
    for label in baseline["per_seed"][seeds[0]]["labels"]:
        before = sum(baseline["per_seed"][seed]["labels"][label]["all_met"] for seed in seeds)
        after = sum(candidate["per_seed"][seed]["labels"][label]["all_met"] for seed in seeds)
        if before * 2 > len(seeds) and after < before:
            regressed.append(label)
    return {"points_change": change, "regressed_labels": regressed,
            "pass": change >= -MAX_DROP_POINTS and not regressed}


def main(argv: list[str] | None = None) -> int:
    """Score all arms and write the report.

    Args:
        argv: Command-line arguments; defaults to `sys.argv[1:]`.

    Returns:
        Process exit code (1 without a full-clustering arm).
    """

    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--window", type=Path, default=Path("data/window"))
    parser.add_argument("--runs", type=Path, default=Path("data/runs"))
    parser.add_argument("--labels", type=Path, default=Path("/gt/sets/trend-labels-20261127"))
    parser.add_argument("--output", type=Path, default=Path("results/quality.json"))
    args = parser.parse_args(argv)
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s %(message)s")
    window = load_window(args.window)
    labels_by_item = parse_labels(read_jsonl(args.labels / "labels.jsonl"))
    expectations = load_expectations(args.labels / "expectations.json")
    items = [row["content_item_id"] for row in window.meta]
    sure = np.array([item in labels_by_item and not labels_by_item[item].unsure for item in items])
    ecco = np.array([item in labels_by_item and not labels_by_item[item].unsure and labels_by_item[item].label == "ecco" for item in items])
    learjet = np.array([row["learjet"] for row in window.meta])
    arms = group_runs(args.runs)
    if "full" not in arms:
        logger.error("no full-clustering arm under %s", args.runs)
        return 1
    full = {seed: np.load(directory / "labels.npy").astype(int) for seed, directory in arms["full"].items()}
    stored = np.array([-1 if row["stored_label"] is None else int(row["stored_label"]) for row in window.meta])
    reports = {name: score_arm(name, runs, window, labels_by_item, expectations, full, ecco, sure, learjet)
               for name, runs in arms.items()}
    for name, report in reports.items():
        report["verdict"] = None if name == "full" else verdict(reports["full"], report)
    output = {"window": {"run_id": json.loads((args.window / "run.json").read_text())["run_id"],
                         "evaluated_at": window.evaluated_at.strftime("%Y-%m-%dT%H:%M:%SZ"), "documents": len(items),
                         "present": len(window.present), "ecco_labeled": int(ecco.sum()), "learjet_documents": int(learjet.sum())},
              "full_vs_stored_ari": {seed: round(float(adjusted_rand_score(stored, labels)), 4) for seed, labels in full.items()},
              "arms": reports}
    args.output.parent.mkdir(parents=True, exist_ok=True)
    args.output.write_text(json.dumps(output, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print(f"{'arm':34} {'met%':>6} {'all':>4} {'ARIfull':>8} {'ARIlab':>7} {'ecco':>5} {'ljet':>5} {'pass':>5} regressed")
    for name, report in sorted(reports.items()):
        verdict_row = report["verdict"] or {}
        print(f"{name:34} {report['expectations_met_percent']:>6} {report['labels_all_met_mean']:>4} "
              f"{report['ari_vs_full_mean']!s:>8} {report['partition_ari_on_labels']!s:>7} "
              f"{report['ecco_own_cluster']:>3}/{len(report['seeds'])} {report['learjet_own_cluster']:>3}/{len(report['seeds'])} "
              f"{verdict_row.get('pass', '-')!s:>5} {','.join(verdict_row.get('regressed_labels', []))}")
    logger.info("report written: %s", args.output)
    return 0


if __name__ == "__main__":
    sys.exit(main())
