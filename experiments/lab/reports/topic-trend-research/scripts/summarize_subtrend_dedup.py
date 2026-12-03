"""Verify and summarize duplicate-guard replay, audit and resource evidence."""

from __future__ import annotations

import argparse
import hashlib
import json
from pathlib import Path
from statistics import mean

SEEDS = (42, 43, 44)


def read_json(path: Path) -> dict:
    """Read an evidence artifact; propagate missing-file and JSON errors to the caller."""

    return json.loads(path.read_text(encoding="utf-8"))


def seed_rows(reports: list[dict]) -> dict[str, dict[int, dict]]:
    """Index exactly three independent replay seeds per corpus, rejecting duplicate or missing evidence."""

    rows: dict[str, dict[int, dict]] = {}
    for report in reports:
        for name, corpus in report["corpora"].items():
            indexed = rows.setdefault(name, {})
            for row in corpus["per_seed"]:
                seed = row["seed"]
                if seed in indexed:
                    raise ValueError(f"duplicate replay: {name} seed {seed}")
                indexed[seed] = row
    if set(rows) != {"full", "flat"} or any(set(row) != set(SEEDS) for row in rows.values()):
        raise ValueError("both corpora require exactly seeds 42, 43 and 44")
    return rows


def metrics(rows: dict[int, dict]) -> dict:
    """Derive comparable means and per-seed values from complete replay evidence."""

    values = [rows[seed] for seed in SEEDS]
    return {
        "expectations_percent": [row["expectations_met"]["percent"] for row in values],
        "expectations_mean": round(mean(row["expectations_met"]["percent"] for row in values), 4),
        "all_met_mean": round(mean(row["expectations_met"]["labels_all_met"] for row in values), 4),
        "ari": [row["partition"]["ari"] for row in values],
        "ari_mean": round(mean(row["partition"]["ari"] for row in values), 6),
        "fp": [row["false_positives"]["count"] for row in values],
        "fp_mean": round(mean(row["false_positives"]["count"] for row in values), 4),
        "small_purity_mean": mean(row["small_purity_met_count"] for row in values),
        "ecco_purity": [row["small_labels"]["ecco"]["pur"] for row in values],
        "organ_trends": [row["organ_donation_diagnostics"]["strict_majority_trend_openings"] for row in values],
        "organ_max_simultaneous": [row["organ_donation_diagnostics"]["max_concurrent_strict_theme_trends"] for row in values],
        "organ_coverage": [row["large_labels"]["organ_donation"]["cov"] for row in values],
        "organ_purity": [row["large_labels"]["organ_donation"]["pur"] for row in values],
        "learjet_trends": [row["learjet"]["trends_opened"] for row in values],
        "learjet_orphan_runs": [row["learjet"]["orphan_runs"] for row in values],
    }


def main() -> int:
    """Write a compact acceptance report and fail if a required preservation or resource check fails."""

    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--work", type=Path, default=Path("/work"))
    args = parser.parse_args()
    results = args.work / "results"
    baseline = seed_rows([read_json(results / "subtrend-dedup-baseline-s42-strict.json"),
                          read_json(results / "subtrend-dedup-baseline-s43-s44.json")])
    production = read_json(results / "subtrend-dedup-production-3seeds.json")
    candidate = seed_rows([production])
    resource = read_json(results / "subtrend-resource-production.json")
    output = {"seeds": list(SEEDS), "corpora": {}, "required_checks": {},
              "scope": "Clean offline replay; fixed matching/trend simulator; no LLM or existing database mutation."}
    checks = output["required_checks"]
    for name in ("full", "flat"):
        old, new = baseline[name], candidate[name]
        before, after = metrics(old), metrics(new)
        output["corpora"][name] = {"baseline": before, "production": after,
            "non_organ_labels": {str(seed): {bucket: {
                label: {"before": old[seed][bucket][label], "after": item}
                for label, item in new[seed][bucket].items() if label != "organ_donation"}
                for bucket in ("small_labels", "large_labels")} for seed in SEEDS}}
        checks[f"{name}_one_organ_trend_each_seed"] = after["organ_trends"] == [1, 1, 1]
        checks[f"{name}_one_simultaneous_organ_trend"] = after["organ_max_simultaneous"] == [1, 1, 1]
        checks[f"{name}_all_13_other_labels_exactly_preserved"] = all(
            item == old[seed][bucket][label]
            for seed in SEEDS for bucket in ("small_labels", "large_labels")
            for label, item in new[seed][bucket].items() if label != "organ_donation")
        checks[f"{name}_organ_coverage_and_purity_improved"] = all(
            new[seed]["large_labels"]["organ_donation"][key] >= old[seed]["large_labels"]["organ_donation"][key]
            for seed in SEEDS for key in ("cov", "pur"))
        checks[f"{name}_all_seven_large_labels_fragment_one"] = all(
            item["frag"] == 1 for row in new.values() for item in row["large_labels"].values())
        checks[f"{name}_every_seed_expectations_preserved"] = all(
            new[seed]["expectations_met"]["percent"] >= old[seed]["expectations_met"]["percent"] for seed in SEEDS)
        checks[f"{name}_production_research_label_parity_177_runs"] = (
            production["corpora"][name]["production_merge_parity_runs"] == {str(seed): 59 for seed in SEEDS})
    flat = output["corpora"]["flat"]["production"]
    checks["flat_expectations_mean_at_least_84_24"] = flat["expectations_mean"] >= 84.24
    checks["flat_all_met_mean_at_least_7_33"] = flat["all_met_mean"] >= 7.33
    checks["flat_ari_mean_at_least_0_865"] = flat["ari_mean"] >= 0.865
    checks["flat_false_positives_mean_at_most_3"] = flat["fp_mean"] <= 3.0
    checks["flat_small_purity_mean_at_least_6"] = flat["small_purity_mean"] >= 6
    checks["flat_ecco_purity_every_seed_at_least_0_85"] = min(flat["ecco_purity"]) >= 0.85
    full = output["corpora"]["full"]["production"]
    checks["full_learjet_one_trend_and_no_orphans_each_seed"] = (
        full["learjet_trends"] == [1, 1, 1] and full["learjet_orphan_runs"] == [0, 0, 0])
    checks["full_ecco_mean_purity_at_least_0_65"] = mean(full["ecco_purity"]) >= 0.65
    checks["resource_19904_docs_under_35_seconds"] = (
        resource["n_docs"] == 19904 and resource["timings_seconds"]["pipeline_total"] <= 35.0)
    checks["resource_rss_and_cgroup_peak_under_one_decimal_GB"] = (
        resource["peak_rss_bytes"] <= 1_000_000_000 and resource["cgroup_memory"]["peak_bytes"] <= 1_000_000_000)
    checks["production_report_hashes_match_current_source"] = all(
        hashlib.sha256(Path(path).read_bytes()).hexdigest() == digest
        for path, digest in production["source_sha256"].items())
    audits = [read_json(results / f"subtrend-merge-review-largest-s{seed}.json") for seed in SEEDS]
    output["merge_audits"] = {str(report["seed"]): {
        name: {"satellite_merges": corpus["total_satellite_merges_over_runs"],
               "families": len(corpus["satellite_families"]), "label_dilution_flags": corpus["risk_merge_runs"]}
        for name, corpus in report["corpora"].items()} for report in audits}
    checks["all_three_seed_merge_audits_have_no_known_label_dilution"] = all(
        corpus["risk_merge_runs"] == 0 for report in audits for corpus in report["corpora"].values())
    output["resource"] = resource
    output["strict_handoff_caveats"] = {
        "every_full_corpus_seed_ecco_purity_at_least_0_65": min(full["ecco_purity"]) >= 0.65,
        "baseline_full_ecco_purity": output["corpora"]["full"]["baseline"]["ecco_purity"],
        "explanation": "Seed 43 is 0.6461 before and after. A per-seed >=0.65 interpretation already fails baseline; do not round it into a pass. Learjet purity is preserved, not re-certified as clean by an LLM.",
    }
    output["required_checks_passed"] = all(checks.values())
    path = results / "subtrend-dedup-summary.json"
    path.write_text(json.dumps(output, indent=2, ensure_ascii=False, allow_nan=False) + "\n", encoding="utf-8")
    print(json.dumps({"output": str(path), "checks": len(checks), "passed": sum(checks.values()),
                      "failed": [key for key, passed in checks.items() if not passed]}, ensure_ascii=False))
    return 0 if output["required_checks_passed"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
