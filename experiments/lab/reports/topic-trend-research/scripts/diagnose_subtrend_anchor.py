"""Trace the remaining flat-corpus subtrend through frozen-anchor merge and unchanged SmartMatch."""

from __future__ import annotations

import argparse
import json
from collections import Counter
from dataclasses import asdict
from pathlib import Path

import numpy as np

import match_variants
import subtrend_candidates
from harness import load_corpus
from run_subtrend_dedup import load_cached_run
from subtrend_diagnostics import centroid_cos, normalize_text


def main() -> int:
    """Replay only runs zero through 31, observing merge and matching calls without changing their logic."""

    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--work", type=Path, default=Path("/work"))
    parser.add_argument("--ground-truth", type=Path, default=Path("/gt"))
    parser.add_argument("--out", type=Path, required=True)
    parser.add_argument("--anchor-priority", choices=("closest", "largest"), default="closest")
    args = parser.parse_args()
    merge_same_story = subtrend_candidates.merge_same_story
    corpus = load_corpus(args.work / ".cache/flat-corpus")
    corpus.runs = corpus.runs[:32]
    corpus.umap_by_seed.clear()
    docs_by_item = {doc.content_item_id: doc for doc in corpus.docs}
    truth = {}
    for line in (args.ground_truth / "sets/trend-labels-20261127/labels.jsonl").read_text().splitlines():
        row = json.loads(line)
        if not row.get("unsure"):
            truth[row["content_item_id"]] = row["label"]
    trace = {"scope": "Historical score-first research merge and unchanged SmartMatch; observation hooks on runs 30/31.",
             "anchor_priority": args.anchor_priority,
             "merger_reconstruction": "Select the rejected or accepted ranking through the research helper's explicit argument.",
             "runs": {}}
    current = {"index": -1}
    baseline = args.work / ".cache/subtrend-dedup/labels/41994d1c055e1ed1c97ce7899ce129084ec402e4145e38bc0d06d6e59fdb90f9"

    def summary(items) -> dict:
        """Describe a cluster/topic using independent reviewed labels and exact duplicate counts."""

        docs = [docs_by_item[item] for item in items]
        repeated = Counter(normalize_text(doc.analysis_text) for doc in docs)
        return {"size": len(items), "reviewed_labels": dict(Counter(truth.get(item, "unlabeled") for item in items)),
                "family151_hits": sum("việc hiến phải đáp ứng các điều kiện" in normalize_text(doc.analysis_text) for doc in docs),
                "duplicate_share": 1 - len(repeated) / len(items) if items else 0.0,
                "samples": [doc.analysis_text[:200] for doc in docs[:2]]}

    def relevant(items) -> bool:
        """Select organ-bearing clusters for diagnostic output only, never for clustering decisions."""

        return sum(truth.get(item) == "organ_donation" for item in items) >= 3

    original_match = match_variants.smart_match_clusters
    original_guard = match_variants.guard_merged_clusters

    def observe_match(cluster_items, topic_items, **kwargs):
        """Observe inputs and original match choices at the two watched runs."""

        matches = original_match(cluster_items, topic_items, **kwargs)
        if current["index"] in (30, 31):
            run_trace = trace["runs"][str(current["index"])]
            run_trace["matching_input_clusters"] = {str(label): summary(items) for label, items in cluster_items.items() if relevant(items)}
            run_trace["previous_topics"] = {topic: summary(items) for topic, items in topic_items.items() if relevant(items)}
            chosen = {match.label: match for match in matches}
            run_trace["matching_choices"] = {str(label): asdict(chosen[label]) for label, items in cluster_items.items() if relevant(items)}
            run_trace["overlap_with_previous_topics"] = {
                str(label): {topic: len(items & old) for topic, old in topic_items.items() if len(items & old)}
                for label, items in cluster_items.items() if relevant(items)}
        return matches

    def observe_guard(cluster_items, topic_items, chosen, **kwargs):
        """Observe original merge-guard movements without changing its return value."""

        guarded = original_guard(cluster_items, topic_items, chosen, **kwargs)
        if current["index"] in (30, 31):
            trace["runs"][str(current["index"])]["guard_movements"] = {
                str(label): dict(Counter(guarded.get(label, {}).values())) for label, items in cluster_items.items() if relevant(items)}
        return guarded

    def cluster_fn(current_corpus, run, seed):
        """Return the unchanged candidate labels, retaining original-anchor eligibility evidence."""

        current["index"] = run.index
        with np.load(baseline / f"run_{run.index:02d}.npz") as cached:
            if not np.array_equal(cached["kept_indices"], np.asarray(run.kept_indices)):
                raise ValueError(f"cache order mismatch at run {run.index}")
            before = cached["labels"]
        features, _ = load_cached_run(args.work / ".cache/exact_flat_hybrid", run.index)
        texts = [current_corpus.docs[index].analysis_text for index in run.kept_indices]
        after = merge_same_story(before, features, min_emb=0.79, min_lex=0.25, mode="anchor", texts=texts,
                                 min_duplicate_share=0.5, anchor_priority=args.anchor_priority)
        if run.index in (30, 31):
            groups = {int(label): np.flatnonzero(before == label) for label in np.unique(before) if label >= 0}
            selected = {label: group for label, group in groups.items()
                        if relevant({current_corpus.docs[run.kept_indices[int(pos)]].content_item_id for pos in group})}
            run_trace = {"evaluated_at": run.evaluated_at.isoformat(), "raw_groups": {}, "merged_groups": {}, "eligible_anchor_pairs": []}
            trace["runs"][str(run.index)] = run_trace
            for label, group in selected.items():
                items = {current_corpus.docs[run.kept_indices[int(pos)]].content_item_id for pos in group}
                run_trace["raw_groups"][str(label)] = {**summary(items), "after_label": int(np.unique(after[group])[0])}
            for label in np.unique(after):
                if label < 0:
                    continue
                group = np.flatnonzero(after == label)
                items = {current_corpus.docs[run.kept_indices[int(pos)]].content_item_id for pos in group}
                if relevant(items):
                    run_trace["merged_groups"][str(label)] = summary(items)
            for label, group in selected.items():
                if run_trace["raw_groups"][str(label)]["duplicate_share"] < 0.5:
                    continue
                for other_label, other in groups.items():
                    if label == other_label or len(other) < len(group):
                        continue
                    scores = centroid_cos(features, group, other)
                    if scores["centered_cos"] >= 0.79 and scores["lex_cos"] >= 0.25:
                        run_trace["eligible_anchor_pairs"].append({"satellite_label": label, "satellite_size": len(group),
                                                                  "anchor_label": other_label, "anchor_size": len(other), **scores})
        return after

    match_variants.smart_match_clusters = observe_match
    match_variants.guard_merged_clusters = observe_guard
    winner = json.loads((args.work / "scripts/winner_config.json").read_text())
    try:
        output = match_variants.run_smart_series(corpus, seed=42, cluster_fn=cluster_fn,
                                                match_cfg=match_variants.SmartMatchConfig(**winner["smart_match"]),
                                                namespace="dedup-post79lex25dup50-flat-s42")
    finally:
        match_variants.smart_match_clusters = original_match
        match_variants.guard_merged_clusters = original_guard
    for spec, result in zip(corpus.runs, output.run_results, strict=True):
        if spec.index not in (30, 31):
            continue
        grouped = {}
        for item, topic in result.topic_of.items():
            grouped.setdefault(topic, set()).add(item)
        trace["runs"][str(spec.index)]["final_topics"] = {topic: summary(items) for topic, items in grouped.items() if relevant(items)}
    args.out.write_text(json.dumps(trace, ensure_ascii=False, indent=2))
    print(json.dumps({"output": str(args.out), "anchor_priority": args.anchor_priority,
                      "observed_runs": sorted(trace["runs"])}, ensure_ascii=False), flush=True)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
