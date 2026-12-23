"""Replay the proposed trend open/end rule and direction label on the labelled events of `heat24-<corpus>.json`.

Uses labelled posts only: no clustering or matching errors, no channel gate. Run: python3 lifecycle24.py full
"""

import json
import sys
from pathlib import Path

RUNS_PER_DAY = 4  # the 66k replay evaluates every 6 hours


def episodes(heat: list[int], opens: int, ends: int, confirm: int) -> list[tuple[int, int | None]]:
    """Return (open run, end run) pairs: open at `opens` posts, end after `confirm` runs in a row below `ends`."""

    found, start, low = [], None, 0
    for run, posts in enumerate(heat):
        if start is None:
            if posts >= opens:
                start, low = run, 0
            continue
        low = low + 1 if posts < ends else 0
        if low >= confirm:
            found.append((start, run))
            start = None
    return found + ([(start, None)] if start is not None else [])


def labels(heat: list[int], start: int, end: int | None, up: float, down: float) -> list[str]:
    """Label each run of an episode by its 24-hour posts against the 24 hours before."""

    out = []
    for run in range(start, len(heat) if end is None else end):
        before = heat[run - RUNS_PER_DAY] if run >= RUNS_PER_DAY else 0
        out.append("UP" if heat[run] >= up * before else "DOWN" if heat[run] <= down * before else "FLAT")
    return out


events = json.loads(Path(f"results/heat24-{sys.argv[1]}.json").read_text())["events"]
heats = {name: [h for _, h in rows] for name, rows in events.items() if max(n for n, _ in rows) >= 100}
print("events", len(heats), "runs", len(next(iter(heats.values()))))
for ends in (10, 20, 30, 40):
    for confirm in (1, 2, 4, 8):
        eps = {name: episodes(h, 40, ends, confirm) for name, h in heats.items()}
        print(f"end<{ends} x{confirm}: trends {sum(map(len, eps.values()))}, reopened {({n: len(e) for n, e in eps.items() if len(e) > 1})}")
for up, down in ((1.1, 0.9), (1.25, 0.8), (1.5, 0.67)):
    seq = [labels(h, s, e, up, down) for h in heats.values() for s, e in episodes(h, 40, 20, 4)]
    total = sum(map(len, seq))
    print(f"label {up}/{down}: changes per 10 runs {10 * sum(a != b for s in seq for a, b in zip(s, s[1:])) / total:.1f}, back-and-forth "
          f"{sum(s[i] == s[i + 2] != s[i + 1] for s in seq for i in range(len(s) - 2))}, share " + str({k: round(sum(s.count(k) for s in seq) / total, 2) for k in ("UP", "FLAT", "DOWN")}))
for name, h in heats.items():
    print(name, episodes(h, 40, 20, 4), h)
