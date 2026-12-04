"""Build the cost table of the two-stage experiment from data/peaks.jsonl (standard library only).

    python3 cost_table.py --data data --output results/cost.json

One row per cost step (a run.sh call with `--n`): arm, n, exit code (137 = killed by the memory cap), container wall
time, peak RAM of the container cgroup (Python, JVM and children) and the step's own timing from its JSON output.
The latest row wins when a step was run more than once.
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path


def arm_of(script: str, args: list[str]) -> str:
    """Name the arm of one step.

    Args:
        script: Script run by run.sh.
        args: Its arguments.

    Returns:
        `full`, `stage1`, `stage2-posts` or `stage2-repeat`.
    """

    if script.startswith("stage1"):
        return "stage1"
    if args and args[0] == "stage2":
        return f"stage2-{args[args.index('--weighting') + 1]}"
    return args[0]


def step_seconds(data: Path, arm: str, args: list[str]) -> float | None:
    """Read the step's own duration (without container start) from its output JSON, when it finished.

    Args:
        data: Data directory (outputs are under it, paths in `args` are relative to the experiment directory).
        arm: Arm name.
        args: Step arguments (holding `--out`).

    Returns:
        Seconds, or None when the step wrote no output.
    """

    out = data.parent / args[args.index("--out") + 1]
    facts_path = out / ("stage1.json" if arm == "stage1" else "cluster.json")
    if not facts_path.exists():
        return None
    return json.loads(facts_path.read_text(encoding="utf-8"))["seconds"]


def build(data: Path) -> list[dict]:
    """Collect the cost rows.

    Args:
        data: Data directory holding peaks.jsonl.

    Returns:
        Rows sorted by arm and n.
    """

    rows: dict[tuple[str, int], dict] = {}
    for line in (data / "peaks.jsonl").read_text(encoding="utf-8").splitlines():
        entry = json.loads(line)
        args = entry["args"]
        if "--n" not in args:
            continue
        arm = arm_of(entry["script"], args)
        n = int(args[args.index("--n") + 1])
        rows[(arm, n)] = {"arm": arm, "n": n, "exit": entry["exit"], "cap": entry["cap"], "container_seconds": entry["container_seconds"],
                          "step_seconds": step_seconds(data, arm, args) if entry["exit"] == 0 else None, "peak_mb": entry["peak_mb"]}
    return [rows[key] for key in sorted(rows)]


def main(argv: list[str] | None = None) -> int:
    """Write the cost table and print it.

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
    args.output.write_text(json.dumps(rows, indent=2) + "\n", encoding="utf-8")
    print("| Arm | n | Exit | Seconds | Peak RAM (MB) | Cap |\n|---|---:|---:|---:|---:|---|")
    for row in rows:
        seconds = row["step_seconds"] if row["step_seconds"] is not None else row["container_seconds"]
        print(f"| {row['arm']} | {row['n']:,} | {row['exit']} | {seconds} | {row['peak_mb']} | {row['cap']} |")
    return 0


if __name__ == "__main__":
    sys.exit(main())
