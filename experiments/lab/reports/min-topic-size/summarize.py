"""Summarize `results.json` of run_min_topic_size.py into the markdown tables of REPORT.md."""

from __future__ import annotations

import json
import statistics
import sys
from collections import Counter
from pathlib import Path


def mean(values: list[float]) -> float:
    """Return the mean rounded for display.

    Args:
        values: Numbers of one metric across seeds.

    Returns:
        Mean with four decimals.
    """

    return round(statistics.mean(values), 4)


def trend_key(trend: dict) -> str:
    """Name a trend by the label it tracks and its labeled majority, so a noise trend that happens to track a
    label is not confused with that label's own trend.

    Args:
        trend: One trend entry of a series.

    Returns:
        `tracked/majority`, with `-` for a missing part.
    """

    return f"{trend['tracked_label'] or '-'}/{trend['majority'] or '-'}"


def main(path: Path) -> int:
    """Print the summary tables for every corpus.

    Args:
        path: results.json written by run_min_topic_size.py.

    Returns:
        Process exit code.
    """

    report = json.loads(path.read_text(encoding="utf-8"))
    gates = report["gates"]
    for corpus, data in report["corpora"].items():
        series = data["series"]
        print(f"\n### Corpus `{corpus}` ({data['docs']} documents, {data['runs']} runs, seeds {report['seeds']})\n")
        print("| min_topic_size | % expectations | labels all met | ARI | NMI | trends | FP flags | clusters/run | clustered docs/run | small-label purity met |")
        print("|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|")
        for gate in gates:
            rows = [s for s in series if s["gate"] == gate]
            print(f"| {gate} | {mean([r['expectations_percent'] for r in rows]):.2f} | {mean([r['labels_all_met'] for r in rows]):.2f} "
                  f"| {mean([r['ari'] for r in rows]):.4f} | {mean([r['nmi'] for r in rows]):.4f} "
                  f"| {mean([r['trends_opened'] for r in rows]):.2f} | {mean([r['false_positives']['count'] for r in rows]):.2f} "
                  f"| {mean([r['clusters_per_run_mean'] for r in rows]):.1f} | {mean([r['clustered_docs_per_run_mean'] for r in rows]):.0f} "
                  f"| {mean([len(r['small_purity_met']) for r in rows]):.2f} |")
        print("\nCluster sizes over all runs (sum of three seeds / 3):\n")
        buckets = list(series[0]["cluster_size_buckets_all_runs"])
        print("| min_topic_size | " + " | ".join(buckets) + " |")
        print("|---:|" + "---:|" * len(buckets))
        for gate in gates:
            rows = [s for s in series if s["gate"] == gate]
            print(f"| {gate} | " + " | ".join(f"{sum(r['cluster_size_buckets_all_runs'][b] for r in rows) / len(rows):.0f}"
                                          for b in buckets) + " |")
        base = gates[0]
        print(f"\nLabels whose result changes against min_topic_size={base} (seeds where it happens):\n")
        print("| min_topic_size | label | detected → not detected | all met → not all met | not all met → all met |")
        print("|---:|---|---:|---:|---:|")
        for gate in gates[1:]:
            lost, regressed, gained = Counter(), Counter(), Counter()
            for row in (s for s in series if s["gate"] == gate):
                ref = next(s for s in series if s["gate"] == base and s["seed"] == row["seed"])
                for name, label in row["labels"].items():
                    before = ref["labels"][name]
                    lost[name] += bool(before["detected"] and not label["detected"])
                    regressed[name] += bool(before["all_met"] and not label["all_met"])
                    gained[name] += bool(not before["all_met"] and label["all_met"])
            for name in sorted(set(lost) | set(regressed) | set(gained)):
                if lost[name] or regressed[name] or gained[name]:
                    print(f"| {gate} | {name} | {lost[name]} | {regressed[name]} | {gained[name]} |")
        print(f"\nTrends present at min_topic_size={base} but not at the higher gate, as tracked label/labeled majority (count over seeds; "
              "topic size when the trend opened):\n")
        print("| min_topic_size | trend | lost (seeds) | topic sizes at open |")
        print("|---:|---|---:|---|")
        for gate in gates[1:]:
            lost_trends: dict[str, list[int]] = {}
            for row in (s for s in series if s["gate"] == gate):
                ref = next(s for s in series if s["gate"] == base and s["seed"] == row["seed"])
                now = Counter(trend_key(t) for t in row["trends"])
                for trend in sorted(ref["trends"], key=lambda t: t["topic_size_at_open"] or 0):
                    key = trend_key(trend)
                    if now[key] > 0:
                        now[key] -= 1
                    else:
                        lost_trends.setdefault(key, []).append(trend["topic_size_at_open"])
            for key, sizes in sorted(lost_trends.items(), key=lambda pair: (-len(pair[1]), pair[0])):
                print(f"| {gate} | {key} | {len(sizes)} | {', '.join(str(s) for s in sizes)} |")
    return 0


if __name__ == "__main__":
    raise SystemExit(main(Path(sys.argv[1])))
