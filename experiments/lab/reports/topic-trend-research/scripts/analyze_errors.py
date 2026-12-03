"""Inspect detailed per-label, false-positive, and container-merge errors for any series score JSON."""

from __future__ import annotations

import argparse
import json
import sys
from collections import Counter
from pathlib import Path

sys.path.insert(0, "/work/scripts")
sys.path.insert(0, "/gt")


def print_detailed_report(report_path: Path, name: str | None = None) -> None:
    """Print detailed per-label metrics and false-positive trends for an experiment result JSON."""

    data = json.loads(report_path.read_text(encoding="utf-8"))
    entries = data if isinstance(data, list) else [data]
    for agg in entries:
        if name and agg["name"] != name:
            continue
        print(f"\n================ {agg['name']} ================")
        print(
            f"pct={agg['percent_mean']}% {agg['percent_by_seed']} | all={agg['all_met_mean']} {agg['all_met_by_seed']} | "
            f"ARI={agg['ari_mean']} | FP={agg['fp_mean']} {agg['fp_by_seed']} | "
            f"smPur={agg['small_purity_mean']}/7 | top20={agg['topics_last20_mean']} | orph={agg['orphan_runs_by_seed']}"
        )
        s0 = agg["per_seed"][0]
        print("  SMALL LABELS (seed 42):")
        for lbl, info in s0["small_labels"].items():
            print(
                f"    {lbl:<18} cov={info['cov']:.3f} pur={info['pur']:.3f} frag={info['frag']} "
                f"delay={str(info['delay']):>6} open={str(info['opened_at'])[:16]:<16} missed={info['missed']}"
            )
        print("  LARGE LABELS (seed 42):")
        for lbl, info in s0["large_labels"].items():
            print(
                f"    {lbl:<18} cov={info['cov']:.3f} pur={info['pur']:.3f} frag={info['frag']} "
                f"all={info['all_met']} missed={info['missed']}"
            )
        print("  ECCO cluster trace:", s0["ecco_cluster_trace"])
        print("  ECCO topic trace:  ", s0["ecco_topic_trace"])
        print(f"  ALL STORED TRENDS ({len(s0['stored_trends'])}):")
        for tr in s0["stored_trends"]:
            fp_tag = "FP" if tr["false_positive"] is True else ("OK" if tr["false_positive"] is False else "??")
            print(
                f"    [{fp_tag}] {tr['opened_at']} topic={tr['topic_id'][:8]} labeled={tr['labeled']:>4} "
                f"maj={str(tr['majority']):<18} noise={tr['noise_share']} trk={tr['tracked_share']}"
            )


def main() -> int:
    """CLI entrypoint."""

    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("report", type=Path)
    parser.add_argument("--name")
    args = parser.parse_args()
    print_detailed_report(args.report, args.name)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
