"""Summarize ground-truth reports per experiment: mean and standard deviation over seeds.

Reads the JSON reports written by `evaluate.py` (one per run) and groups them by the lab experiment
name stored in the report (`lab.name`), or by run ID for runs not made by `trend-processor lab`.
Prints a Markdown table, so differences between experiments can be compared with seed noise.
"""

from __future__ import annotations

import argparse
import json
import statistics
import sys
from collections.abc import Iterable, Sequence
from pathlib import Path

# (column, path into the report's `run` section)
METRICS: tuple[tuple[str, tuple[str, ...]], ...] = (
    ("P", ("macro", "precision")),
    ("R", ("macro", "recall")),
    ("F1", ("macro", "f1")),
    ("junk_w", ("junk_clustered", "weighted_rate")),
    ("target_miss", ("target_unclustered", "rate")),
    ("ARI", ("partition", "ari")),
    ("NMI", ("partition", "nmi")),
)


def read_reports(paths: Iterable[Path]) -> list[dict]:
    """Read reports from files and directories (every `*.json` directly inside a directory).

    Args:
        paths: Report files or directories.

    Returns:
        Parsed reports.
    """

    reports = []
    for path in paths:
        files = sorted(path.glob("*.json")) if path.is_dir() else [path]
        reports.extend(json.loads(file.read_text(encoding="utf-8")) for file in files)
    return reports


def group_name(report: dict) -> str:
    """Return the experiment a report belongs to."""

    lab = report.get("lab")
    return lab["name"] if lab and lab.get("name") else report["run_id"]


def metric(report: dict, path: Sequence[str]) -> float | None:
    """Read one metric from a report's `run` section; None when absent."""

    node: object = report["run"]
    for key in path:
        if not isinstance(node, dict) or node.get(key) is None:
            return None
        node = node[key]
    return float(node)


def summarize(reports: Sequence[dict]) -> list[dict]:
    """Aggregate reports per experiment.

    Args:
        reports: Reports from `evaluate.py`.

    Returns:
        One row per experiment in first-seen order: name, number of runs, seeds, mean and standard
        deviation per metric (deviation is None for a single run), and the mean cluster count.
    """

    groups: dict[str, list[dict]] = {}
    for report in reports:
        groups.setdefault(group_name(report), []).append(report)
    rows = []
    for name, members in groups.items():
        row: dict = {"name": name, "runs": len(members),
                     "seeds": sorted(report["lab"]["seed"] for report in members if report.get("lab") and report["lab"].get("seed") is not None),
                     "clusters": statistics.fmean(len(report["run"].get("clusters", [])) for report in members)}
        for column, path in METRICS:
            values = [value for report in members if (value := metric(report, path)) is not None]
            row[column] = (statistics.fmean(values) if values else None,
                           statistics.stdev(values) if len(values) > 1 else None)
        rows.append(row)
    return rows


def format_table(rows: Sequence[dict]) -> str:
    """Render summary rows as a Markdown table with `mean ± sd` cells.

    Args:
        rows: Output of `summarize`.

    Returns:
        Markdown table.
    """

    header = ["experiment", "runs", *[column for column, _ in METRICS], "clusters"]
    lines = ["| " + " | ".join(header) + " |", "|" + "---|" * len(header)]
    for row in rows:
        cells = [row["name"], str(row["runs"])]
        for column, _ in METRICS:
            mean, deviation = row[column]
            cells.append("-" if mean is None else f"{mean:.3f}" + (f" ± {deviation:.3f}" if deviation is not None else ""))
        cells.append(f"{row['clusters']:.1f}")
        lines.append("| " + " | ".join(cells) + " |")
    return "\n".join(lines)


def main(argv: list[str] | None = None) -> int:
    """Print the summary table of the given reports.

    Args:
        argv: Report files or directories; defaults to `sys.argv[1:]`.

    Returns:
        0 on success, 1 without reports.
    """

    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("paths", nargs="+", type=Path, help="report files or directories of reports")
    args = parser.parse_args(argv)
    reports = read_reports(args.paths)
    if not reports:
        print("no reports found", file=sys.stderr)
        return 1
    print(format_table(summarize(reports)))
    return 0


if __name__ == "__main__":
    sys.exit(main())
