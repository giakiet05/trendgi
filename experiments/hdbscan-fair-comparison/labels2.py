"""Compare two-state (up/down) trend labels with the three-state one on the labelled events. Run: python3 labels2.py full"""

import json
import sys
from pathlib import Path

from lifecycle24 import RUNS_PER_DAY, episodes, heats


def two_state(heat: list[int], start: int, end: int | None, up: float, down: float) -> list[str]:
    """Label each run up or down; between `down` and `up` times the day before, the last label stays."""

    out, current = [], "UP"
    for run in range(start, len(heat) if end is None else end):
        before = heat[run - RUNS_PER_DAY] if run >= RUNS_PER_DAY else 0
        current = "UP" if heat[run] >= up * before else "DOWN" if heat[run] <= down * before else current
        out.append(current)
    return out


print("two-state")
for up, down in ((1.0001, 1.0), (1.1, 0.9), (1.25, 0.8)):
    flips = back = total = stale = 0
    for heat in heats.values():
        for start, end in episodes(heat, 40, 20, 2):
            seq = two_state(heat, start, end, up, down)
            total += len(seq)
            flips += sum(a != b for a, b in zip(seq, seq[1:]))
            back += sum(seq[i] == seq[i + 2] != seq[i + 1] for i in range(len(seq) - 2))
            stale += sum((s == "UP") != (heat[start + i] > heat[start + i - RUNS_PER_DAY]) for i, s in enumerate(seq) if start + i >= RUNS_PER_DAY)
    print(f"{up}/{down}: flips per 10 runs {10 * flips / total:.1f}, back-and-forth {back}, label against the raw direction {stale}/{total}")
