"""Build the cost table of the daily clustering experiment from data/peaks.jsonl (standard library only).

    python3 cost_table.py --data data --output results/cost.json

One row per cost step (a run.sh call writing under data/cost/<dataset>): dataset, step (full, stage A with its
daily min_cluster_size, stage B with its link), exit code (137 = killed by the memory cap), container wall time,
peak RAM of the container cgroup and the step's own timing from its output JSON. The latest row wins per step.
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path


def option(args: list[str], name: str) -> str | None:
    """Return the value following `name` in an argument list, or None."""

    return args[args.index(name) + 1] if name in args else None


def describe(data: Path, args: list[str]) -> dict | None:
    """Name one cost step and read its own timing.

    Args:
        data: Data directory (paths in `args` are relative to its parent).
        args: Arguments run.sh received after the memory cap.

    Returns:
        Dataset, step name and step facts, or None when the row is not a cost step.
    """

    target = option(args, "--out") or option(args, "--stage-a")
    if target is None or "data/cost/" not in target:
        return None
    dataset = target.split("/")[2]
    root = data.parent
    if "full" in args:
        facts_path = root / target / "cluster.json"
        facts = json.loads(facts_path.read_text(encoding="utf-8")) if facts_path.exists() else {}
        return {"dataset": dataset, "step": "full", "seconds": facts.get("seconds"), "clusters": facts.get("clusters")}
    if "stage-a" in args:
        facts_path = root / target / "stage_a.json"
        facts = json.loads(facts_path.read_text(encoding="utf-8")) if facts_path.exists() else {}
        return {"dataset": dataset, "step": f"stage-a-m{option(args, '--min-cluster-size')}", "seconds": facts.get("seconds"),
                "daily_clusters": facts.get("daily_clusters"), "days": len(facts.get("days", [])) or None,
                "max_day_posts": max((day["posts"] for day in facts.get("days", [])), default=None)}
    size = Path(target).name.removeprefix("stage-a-m")
    link = option(args, "--link")
    runs = root / (option(args, "--runs") or "data/runs")
    facts_path = runs / f"d{size}-{link.replace('.', '')}-asg-s{option(args, '--seed') or 42}" / "cluster.json"
    facts = json.loads(facts_path.read_text(encoding="utf-8")) if facts_path.exists() else {}
    seconds = None if not facts else round(facts["link_seconds"] + facts["assign_seconds"], 2)
    return {"dataset": dataset, "step": f"stage-b-m{size}-{link}", "seconds": seconds, "link_seconds": facts.get("link_seconds"),
            "assign_seconds": facts.get("assign_seconds"), "topics": facts.get("clusters")}


def build(data: Path) -> list[dict]:
    """Collect the cost rows, the latest per dataset and step.

    Args:
        data: Data directory holding peaks.jsonl.

    Returns:
        Rows sorted by dataset and step.
    """

    rows: dict[tuple[str, str], dict] = {}
    for line in (data / "peaks.jsonl").read_text(encoding="utf-8").splitlines():
        if not line.strip():
            continue
        entry = json.loads(line)
        described = describe(data, entry["args"])
        if described is None:
            continue
        rows[(described["dataset"], described["step"])] = {**described, "exit": entry["exit"], "cap": entry["cap"],
                                                           "container_seconds": entry["container_seconds"], "peak_mb": entry["peak_mb"]}
    return [rows[key] for key in sorted(rows)]


def main(argv: list[str] | None = None) -> int:
    """Write results/cost.json and print the table.

    Args:
        argv: Command-line arguments; defaults to `sys.argv[1:]`.

    Returns:
        Process exit code.
    """

    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--data", type=Path, default=Path("data"))
    parser.add_argument("--output", type=Path, default=Path("results/cost.json"))
    args = parser.parse_args(argv)
    rows = build(args.data)
    args.output.parent.mkdir(parents=True, exist_ok=True)
    args.output.write_text(json.dumps({"rows": rows}, indent=2) + "\n", encoding="utf-8")
    print(f"{'dataset':8} {'step':22} {'exit':>4} {'step_s':>8} {'cont_s':>7} {'peak_mb':>8}")
    for row in rows:
        print(f"{row['dataset']:8} {row['step']:22} {row['exit']:>4} {row['seconds']!s:>8} {row['container_seconds']:>7} {row['peak_mb']!s:>8}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
