"""Measure the ranking of ADR-0058: 50% posts in 24 hours, 25% interactions, 25% posts of the window.

Usage: python3 three_parts.py /tmp/activity.json /tmp/totals.json [series]
"""
import json
import math
import sys
from statistics import mean

from compare import topic_of, without_best_post
from ranking import new_order, old_order

CHOSEN = (0.5, 0.25, 0.25)
# Other weights and an extra growth part, to see how much the choice matters.
VARIANTS = {"50/25/25": CHOSEN, "40/30/30": (0.4, 0.3, 0.3), "60/20/20": (0.6, 0.2, 0.2), "24h only": (1, 0, 0), "with growth 40/20/20/20": (0.4, 0.2, 0.2, 0.2)}
RUNS_PER_DAY = 4
TOP = 10
MAX_MOVE = 2

Row = tuple  # posts in 24 hours, interactions or None, posts of the window, growth between 0 and 1


def scores(rows: dict[str, Row], weights: tuple[float, ...] = CHOSEN) -> dict[str, float]:
    """Score every topic; the same rule as apps/server/internal/ranking.

    Args:
        rows: Figures per topic.
        weights: Weight of each figure; a fourth one uses the growth.

    Returns:
        Score from 0 to 100 per topic; a missing figure leaves its weight out.
    """
    scale = [max((math.log1p(max(0, row[i] or 0)) for row in rows.values()), default=0) or 1 for i in range(3)]
    result = {}
    for topic, row in rows.items():
        parts = [(weights[i], math.log1p(row[i]) / scale[i]) for i in range(3) if row[i] is not None]
        if len(weights) > 3:
            parts.append((weights[3], row[3]))
        result[topic] = 100 * sum(weight * value for weight, value in parts) / sum(weight for weight, _ in parts)
    return result


def ordered(values: dict[str, float]) -> list[str]:
    """Return topic IDs, best score first."""
    return sorted(values, key=lambda topic: (-values[topic], topic))


def stability(runs: list[dict], totals: dict) -> dict:
    """Compare three rankings: how far a topic moves without its best post, and how the top 10 changes between runs."""
    names = ("three parts", "old", "first try")
    moved, moved_top, falling = (dict.fromkeys(names, 0) for _ in range(3))
    entered: dict[str, list[int]] = {name: [] for name in names}
    previous: dict[str, list[str]] = {}
    cases = slots = 0
    for run in runs:
        topics, posts = run["topics"], totals[run["run_id"]]
        plain = [topic_of(topic) for topic in topics]
        rows = {topic["id"]: (topic["posts"], topic["interactions_total"], posts[topic["id"]][0]) for topic in topics}
        status = {topic["id"]: topic["status"] for topic in topics}
        orders = dict(zip(names, (ordered(scores(rows)), old_order(plain), new_order(plain)), strict=True))
        slots += min(TOP, len(topics))
        for name, order in orders.items():
            falling[name] += sum(status[topic] == "FALLING" for topic in order[:TOP])
            if name in previous:
                entered[name].append(len(set(order[:TOP]) - set(previous[name][:TOP])))
        previous = orders
        for index, topic in enumerate(topics):
            reduced = without_best_post(topic)
            if reduced is None:
                continue
            cases += 1
            others = [*plain[:index], reduced, *plain[index + 1:]]
            row = (reduced.posts, reduced.interactions_total, rows[topic["id"]][2] - 1)
            changed = (ordered(scores({**rows, topic["id"]: row})), old_order(others), new_order(others))
            for name, order in zip(names, changed, strict=True):
                before = orders[name].index(topic["id"])
                far = abs(order.index(topic["id"]) - before) > MAX_MOVE
                moved[name] += far
                moved_top[name] += far and before < TOP
    return {"cases": cases, "moved_over_2": moved, "moved_over_2_in_top10": moved_top,
            "new_in_top10_per_run": {name: round(mean(values), 2) for name, values in entered.items()},
            "falling_share_of_top10": {name: round(value / slots, 2) for name, value in falling.items()}}


def sensitivity(runs: list[dict], totals: dict) -> dict:
    """Compare the weights: top 10 shared with the chosen ones, and how many of the next day's 10 busiest topics are hit."""
    shared: dict[str, list[int]] = {name: [] for name in VARIANTS}
    hits: dict[str, list[int]] = {name: [] for name in VARIANTS}
    for index, run in enumerate(runs):
        rows = {}
        for topic in run["topics"]:
            window, recent, before = totals[run["run_id"]][topic["id"]]
            growth = recent / (recent + before) if recent + before else 0.5
            rows[topic["id"]] = (topic["posts"], topic["interactions_total"], window, growth)
        chosen = set(ordered(scores(rows))[:TOP])
        later = totals[runs[index + RUNS_PER_DAY]["run_id"]] if index + RUNS_PER_DAY < len(runs) else None
        for name, weights in VARIANTS.items():
            top = set(ordered(scores(rows, weights))[:TOP])
            shared[name].append(len(top & chosen))
            if later is not None:
                busiest = sorted(rows, key=lambda topic: -later.get(topic, [0, 0])[1])[:TOP]
                hits[name].append(len(top & set(busiest)))
    return {name: {"top10_shared": round(mean(shared[name]), 1), "top10_hit_next_day": round(mean(hits[name]), 1)} for name in VARIANTS}


def main() -> None:
    """Print both measurements of one series as JSON."""
    series = sys.argv[3] if len(sys.argv) > 3 else "v0924-prod"
    with open(sys.argv[1], encoding="utf-8") as activity, open(sys.argv[2], encoding="utf-8") as counts:
        runs, totals = json.load(activity)[series], json.load(counts)
    print(json.dumps({"series": series, "runs": len(runs), "stability": stability(runs, totals), "weights": sensitivity(runs, totals)}, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
