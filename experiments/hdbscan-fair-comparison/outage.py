"""Switch one source off in the 66k replay and compare trend endings and labels with the undisturbed timeline.

Posts published while the source is off stay invisible until it returns, then all come back (best case). Only labelled
events, no clustering. Rules: open at 40 posts/24h, end below 20 at 2 runs in a row, label with a 10% band.
Handling "estimate": once the source has been silent for 12 hours, count the other sources only and divide by their share of
the topic before the outage; hold the trend unchanged when that share is under one half. Handling "live": label from the other
sources only and never end a trend while the source is silent. Run: dk.sh outage.py full
"""

from __future__ import annotations

import sys
from collections import defaultdict
from datetime import timedelta

import numpy as np
from common import LARGE_LABELS, SMALL_LABELS, corpus_of, load_labels

SOURCES = ("news", "threads", "tiktok", "youtube")
HOUR = 3600.0
KNOWN_AFTER = 12
MODES = ("nothing", "hold", "estimate", "live")


def main() -> None:
    """Print wrong endings and wrong labels per outage length and handling."""

    corpus, (labels, _) = corpus_of(sys.argv[1]), load_labels()
    at = np.array([run.evaluated_at.timestamp() for run in corpus.runs])
    posts: dict[str, dict[str, np.ndarray]] = {}
    raw = defaultdict(lambda: defaultdict(list))
    for doc in corpus.docs:
        known = labels.get(doc.content_item_id)
        if known and known.label in (*LARGE_LABELS, *SMALL_LABELS):
            raw[known.label][doc.source].append(doc.published_at.timestamp())
    posts = {event: {s: np.sort(np.array(by.get(s, []))) for s in SOURCES} for event, by in raw.items()}

    def count(event: str, sources, low: float, high: float) -> int:
        """Count the event's posts published in (low, high]."""

        return int(sum(np.searchsorted(posts[event][s], high, "right") - np.searchsorted(posts[event][s], low, "right") for s in sources))

    def step(event: str, now: float, off: str | None, since: float, mode: str) -> tuple[float, float] | None:
        """Return this and the previous 24 hours' posts as the pipeline sees them, or None to hold the trend."""

        windows = ((now - 24 * HOUR, now), (now - 48 * HOUR, now - 24 * HOUR))
        if off is None:
            return tuple(count(event, SOURCES, *w) for w in windows)
        live = [s for s in SOURCES if s != off]
        if mode == "nothing" or now - since < KNOWN_AFTER * HOUR:
            return tuple(count(event, live, *w) + count(event, [off], w[0], min(w[1], since)) for w in windows)
        if mode == "hold":
            return None
        if mode == "live":
            return tuple(count(event, live, *w) for w in windows)
        before = count(event, SOURCES, since - 168 * HOUR, since)
        share = count(event, live, since - 168 * HOUR, since) / before if before else 0.0
        return None if share < 0.5 else tuple(count(event, live, *w) / share for w in windows)

    def follow(event: str, start: int, stop: int, off: str | None, since: float, mode: str, label: str, low: int) -> tuple[int | None, list[str]]:
        """Follow an open trend over runs [start, stop); return the ending run and the label per run."""

        out = []
        for r in range(start, stop):
            seen = step(event, at[r], off, since, mode)
            if seen is not None:
                frozen = mode == "live" and off is not None and at[r] - since >= KNOWN_AFTER * HOUR
                low = low if frozen else low + 1 if seen[0] < 20 else 0
                if low >= 2:
                    return r, out
                label = "UP" if seen[0] >= 1.1 * seen[1] else "DOWN" if seen[0] <= 0.9 * seen[1] else label
            out.append(label)
        return None, out

    big = [e for e in posts if max(count(e, SOURCES, t - 168 * HOUR, t) for t in at) >= 100]
    for hours in (6, 12, 24, 72):
        length = hours // 6
        tally = {mode: [0, 0, 0, 0, 0] for mode in MODES}
        for event in big:
            opened, label, low = None, "UP", 0
            states = {}
            for r in range(len(at)):
                now, before = step(event, at[r], None, 0, "nothing")
                if opened is None:
                    if now >= 40:
                        opened, label, low = r, "UP", 0
                else:
                    low = low + 1 if now < 20 else 0
                    label = "UP" if now >= 1.1 * before else "DOWN" if now <= 0.9 * before else label
                    if low >= 2:
                        opened = None
                if opened is not None:
                    states[r] = (label, low)
            for r, (label, low) in states.items():
                if r + 1 + length > len(at):
                    continue
                truth_end, truth = follow(event, r + 1, r + 1 + length, None, 0, "nothing", label, low)
                for off in SOURCES:
                    for mode in MODES:
                        end, seen = follow(event, r + 1, r + 1 + length, off, at[r], mode, label, low)
                        t = tally[mode]
                        t[0] += 1
                        t[1] += end is not None and truth_end is None
                        t[2] += end is None and truth_end is not None
                        n = min(len(seen), len(truth))
                        t[3] += n
                        t[4] += sum(a != b for a, b in zip(seen, truth))
        for mode, (cases, wrong, late, runs, bad) in tally.items():
            print(f"off {hours:>2}h {mode:<9} cases {cases} wrongly ended {wrong} ({wrong / cases:.1%}) | should have ended {late} ({late / cases:.1%}) | wrong label {bad / max(1, runs):.0%}")


if __name__ == "__main__":
    main()
