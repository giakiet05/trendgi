"""Replay production graph clustering offline and inspect same-theme subtrend candidates.

Run inside the existing Processor image with source, cached corpus, and ground truth mounted.
Only clustering changes between variants; the established matching/trend simulator stays fixed.
"""

from __future__ import annotations

import argparse
import gc
import hashlib
import importlib
import json
import re
import sys
import time
from collections import Counter, defaultdict
from dataclasses import asdict, replace
from pathlib import Path
from typing import Any

import numpy as np
from scipy import sparse

from trend_processor.processing import graph_clustering as production_graph
from trend_processor.processing.graph_clustering import RunFeatures, ValleyCarveConfig

sys.path.insert(0, str(Path(__file__).resolve().parent))
from harness import FlatCorpus, SeriesOutput, load_corpus, score_goal, summarize_three_seeds  # noqa: E402
from match_variants import SmartMatchConfig, run_smart_series  # noqa: E402
from trend_scoring import load_expectations, parse_labels  # noqa: E402

ORGAN_PATTERN = re.compile(r"(?:hiến[ _]+(?:tạng|mô|xác)|ghép[ _]+(?:tạng|gan|thận|tim))", re.IGNORECASE)


def file_hash(path: Path) -> str:
    """Return the SHA-256 of a file; propagate read errors to prevent unverifiable reports."""

    return hashlib.sha256(path.read_bytes()).hexdigest()


def load_cached_run(cache_dir: Path, run_index: int) -> tuple[RunFeatures, sparse.csr_matrix]:
    """Load one cached graph into production feature types; raise on missing or malformed data."""

    with np.load(cache_dir / f"run_{run_index:02d}.npz") as archive:
        tfidf = sparse.csr_matrix(
            (archive["t_data"], archive["t_indices"], archive["t_indptr"]),
            shape=tuple(int(value) for value in archive["t_shape"]),
        )
        graph = sparse.csr_matrix(
            (archive["a_data"], archive["a_indices"], archive["a_indptr"]),
            shape=tuple(int(value) for value in archive["a_shape"]),
        )
        features = RunFeatures(emb_centered=archive["emb_c"], tfidf=tfidf)
    return features, graph


def max_sparse_difference(left: sparse.csr_matrix, right: sparse.csr_matrix) -> float:
    """Return maximum absolute sparse-matrix difference, rejecting mismatched shapes."""

    if left.shape != right.shape:
        raise ValueError(f"cache matrix shape mismatch: {left.shape} != {right.shape}")
    difference = left - right
    return float(np.max(np.abs(difference.data))) if difference.nnz else 0.0


def validate_cache(corpus: FlatCorpus, cache_dir: Path, config: ValleyCarveConfig) -> dict[str, Any]:
    """Rebuild run zero with production feature/graph code and reject non-parity caches."""

    meta = json.loads((cache_dir / "meta.json").read_text(encoding="utf-8"))
    expected = {"n_runs": len(corpus.runs), "k": config.k, "lexical_weight": config.lexical_weight,
                "sim_min": config.sim_min, "graph_mode": config.graph_mode}
    if any(meta.get(key) != value for key, value in expected.items()):
        raise ValueError(f"cache configuration mismatch: expected {expected}, found {meta}")
    if (config.snn_power, config.min_df, config.max_df, config.max_features) != (1.0, 3, 0.35, 30000):
        raise ValueError("cached graph only supports the established feature and SNN defaults")
    start = time.perf_counter()
    run = corpus.runs[0]
    kept = list(run.kept_indices)
    cached_features, cached_graph = load_cached_run(cache_dir, run.index)
    features = production_graph.build_run_features(
        corpus.embeddings[kept], [corpus.docs[index].analysis_text for index in kept],
        [corpus.docs[index].keyword_tokens for index in kept], min_df=config.min_df,
        max_df=config.max_df, max_features=config.max_features,
    )
    graph = production_graph.build_hybrid_knn_graph(
        features, k=config.k, lexical_weight=config.lexical_weight, sim_min=config.sim_min,
        graph_mode=config.graph_mode, snn_power=config.snn_power, block_size=config.block_size,
    )
    differences = {
        "embeddings": float(np.max(np.abs(features.emb_centered - cached_features.emb_centered))),
        "tfidf": max_sparse_difference(features.tfidf, cached_features.tfidf),
        "graph": max_sparse_difference(graph, cached_graph),
    }
    if max(differences.values()) > 1e-5:
        raise ValueError(f"production cache parity failed: {differences}")
    return {"validated_run": 0, "max_abs_differences": differences,
            "seconds": round(time.perf_counter() - start, 2), "cache_meta": meta}


def topic_group(topic_id: str, item_ids: list[str], docs_by_item: dict, labels: dict,
                family_items: dict[str, set[str]]) -> dict[str, Any]:
    """Describe an organ-donation theme group without using labels to alter clustering."""

    organ_labels = [item_id for item_id in item_ids
                    if item_id in labels and not labels[item_id].unsure and labels[item_id].label == "organ_donation"]
    organ_texts = [item_id for item_id in item_ids if ORGAN_PATTERN.search(docs_by_item[item_id].analysis_text)]
    label_counts = Counter(labels[item_id].label for item_id in item_ids
                           if item_id in labels and not labels[item_id].unsure)
    sample_ids = list(dict.fromkeys(organ_labels[:2] + organ_texts[:2] + item_ids[:2]))[:4]
    return {
        "topic_id": topic_id, "size": len(item_ids), "organ_label_items": len(organ_labels),
        "organ_keyword_items": len(organ_texts), "top_labels": dict(label_counts.most_common(5)),
        "family_hits": {name: len(set(item_ids) & members) for name, members in family_items.items()},
        "strict_theme_majority": max(len(organ_labels), len(organ_texts)) >= 3
        and max(len(organ_labels), len(organ_texts)) / len(item_ids) >= 0.5,
        "samples": [{"item_id": item_id, "text": docs_by_item[item_id].analysis_text[:260]}
                    for item_id in sample_ids],
    }


def organ_diagnostics(output: SeriesOutput, corpus: FlatCorpus, labels: dict,
                      family_items: dict[str, set[str]]) -> dict[str, Any]:
    """Trace every theme-supported topic and trend, including fragments below the official 10% rule."""

    docs_by_item = {document.content_item_id: document for document in corpus.docs}
    traces = []
    groups_by_run: dict[str, dict[str, dict]] = {}
    theme_topics: set[str] = set()
    keyword_topics: set[str] = set()
    max_concurrent = 0
    max_open = 0
    duplicate_run_count = 0
    max_strict_open = 0
    strict_duplicate_runs = 0
    for spec, run, snapshot in zip(corpus.runs, output.run_results, output.open_trends_by_run, strict=True):
        by_topic: dict[str, list[str]] = defaultdict(list)
        for item_id, topic_id in run.topic_of.items():
            by_topic[topic_id].append(item_id)
        open_topics = set(snapshot.values())
        groups = []
        relevant_by_topic = {}
        for topic_id, item_ids in by_topic.items():
            group = topic_group(topic_id, item_ids, docs_by_item, labels, family_items)
            if not group["organ_label_items"] and group["organ_keyword_items"] < 3:
                continue
            group["trend_open"] = topic_id in open_topics
            group["strong_theme_support"] = max(group["organ_label_items"], group["organ_keyword_items"]) >= 3
            relevant_by_topic[topic_id] = group
            groups.append(group)
            if group["organ_label_items"]:
                theme_topics.add(topic_id)
            if group["organ_keyword_items"] >= 3:
                keyword_topics.add(topic_id)
        groups_by_run[run.run_id] = relevant_by_topic
        strong_groups = [group for group in groups if group["strong_theme_support"]]
        open_strong = [group for group in strong_groups if group["trend_open"]]
        max_concurrent = max(max_concurrent, len(strong_groups))
        max_open = max(max_open, len(open_strong))
        duplicate_run_count += len(open_strong) >= 2
        strict_open = sum(group["strict_theme_majority"] for group in open_strong)
        max_strict_open = max(max_strict_open, strict_open)
        strict_duplicate_runs += strict_open >= 2
        kept_items = {corpus.docs[index].content_item_id for index in spec.kept_indices}
        family_trace = {}
        for name, members in family_items.items():
            present = members & run.present
            kept_family = members & kept_items
            hits = Counter(run.topic_of[item_id] for item_id in kept_family if item_id in run.topic_of)
            family_trace[name] = {"present": len(present), "kept": len(kept_family),
                                  "assigned": sum(hits.values()), "unassigned_kept": len(kept_family) - sum(hits.values()),
                                  "topic_hits": dict(hits)}
        if groups:
            traces.append({"run_id": run.run_id, "evaluated_at": run.evaluated_at.isoformat(),
                           "strong_theme_groups": len(strong_groups), "open_strong_theme_groups": len(open_strong),
                           "strict_open_theme_groups": strict_open,
                           "family_trace": family_trace,
                           "groups": sorted(groups, key=lambda group: (-group["organ_label_items"], -group["organ_keyword_items"]))})
    trends = []
    for trend in output.stored_trends:
        group = groups_by_run.get(trend.created_by_run_id or "", {}).get(trend.topic_id)
        if group is not None:
            trends.append({"trend_id": trend.trend_id, "opened_at": trend.created_at.isoformat(), **group})
    return {
        "interpretation": "Same-theme candidates need content review; separate real stories can share organ-donation terms.",
        "support_rule": "Trace any organ-labeled item or >=3 keyword items; strong support means >=3 of either.",
        "keyword_pattern": ORGAN_PATTERN.pattern, "topics_with_any_organ_label": len(theme_topics),
        "topics_with_3plus_organ_keywords": len(keyword_topics), "trends_opened_on_theme_groups": len(trends),
        "strict_majority_rule": ">=3 label/keyword hits and max(label hits, keyword hits)/topic size >=0.5",
        "strict_majority_trend_openings": sum(group["strict_theme_majority"] for group in trends),
        "max_concurrent_strict_theme_trends": max_strict_open,
        "runs_with_multiple_strict_theme_trends": strict_duplicate_runs,
        "max_concurrent_strong_theme_groups": max_concurrent, "max_concurrent_open_theme_trends": max_open,
        "runs_with_multiple_open_theme_trends": duplicate_run_count, "trend_openings": trends, "run_trace": traces,
    }


def load_family_items(path: Path) -> dict[str, set[str]]:
    """Load diagnostic-only near-copy family IDs; return an empty mapping when unavailable."""

    if not path.exists():
        return {}
    diagnostic = json.loads(path.read_text(encoding="utf-8"))
    families: dict[str, set[str]] = defaultdict(set)
    for run in diagnostic.get("runs", []):
        for name, family in run.get("families", {}).items():
            families[name].update(family.get("summary", {}).get("content_item_ids", []))
    return dict(families)


def cached_production_labels(cache_root: Path, manifest: dict, config: ValleyCarveConfig,
                             graph_hash: str, run: Any, seed: int, features: RunFeatures,
                             graph: sparse.csr_matrix) -> tuple[np.ndarray, bool, str]:
    """Cache exact production labels by source, config, corpus manifest, kept order, and seed."""

    identity = {"production_graph_sha256": graph_hash, "config": asdict(config),
                "corpus_manifest_sha256": manifest, "seed": seed}
    key = hashlib.sha256(json.dumps(identity, sort_keys=True).encode()).hexdigest()
    directory = cache_root / key
    path = directory / f"run_{run.index:02d}.npz"
    kept = np.asarray(run.kept_indices, dtype=np.int64)
    if path.exists():
        with np.load(path) as cached:
            if not np.array_equal(cached["kept_indices"], kept):
                raise ValueError(f"label cache order mismatch at run {run.index}")
            result = cached["labels"]
        if result.shape != kept.shape or np.any(result < -1):
            raise ValueError(f"invalid cached labels at run {run.index}")
        return result, True, key
    result = production_graph.valley_carve_cluster(graph, features, seed=seed, config=config)
    directory.mkdir(parents=True, exist_ok=True)
    if not (directory / "identity.json").exists():
        (directory / "identity.json").write_text(json.dumps(identity, indent=2), encoding="utf-8")
    temporary = path.with_suffix(".npz.partial")
    with temporary.open("wb") as handle:
        np.savez(handle, labels=result, kept_indices=kept)
    temporary.replace(path)
    return result, False, key


def llm_analysis_calls(output: SeriesOutput) -> int:
    """Count topic-analysis calls using the established membership Jaccard threshold of 0.7."""

    previous: dict[str, set[str]] = {}
    calls = 0
    for run in output.run_results:
        groups: dict[str, set[str]] = defaultdict(set)
        for item_id, topic_id in run.topic_of.items():
            groups[topic_id].add(item_id)
        for topic_id, members in groups.items():
            before = previous.get(topic_id)
            if before is None or len(before & members) / len(before | members) < 0.7:
                calls += 1
                previous[topic_id] = members
    return calls


def parse_arguments() -> argparse.Namespace:
    """Parse replay/candidate options; argparse rejects unsupported variants and invalid values."""

    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--corpora", nargs="+", choices=("full", "flat"), default=["full", "flat"])
    parser.add_argument("--seeds", nargs="+", type=int, default=[42])
    parser.add_argument("--variant", default="baseline")
    parser.add_argument("--max-emb-r", type=float)
    parser.add_argument("--merge-emb", type=float)
    parser.add_argument("--merge-lex", type=float)
    parser.add_argument("--merge-mode", choices=("anchor", "dynamic"), default="anchor")
    parser.add_argument("--anchor-priority", choices=("largest", "closest"), default="largest")
    parser.add_argument("--merge-source", choices=("research", "production"), default="research")
    parser.add_argument("--verify-research-parity", action="store_true")
    parser.add_argument("--min-duplicate-share", type=float)
    parser.add_argument("--config-overrides", default="{}", help="JSON overrides of production ValleyCarveConfig")
    parser.add_argument("--work", type=Path, default=Path("/work"))
    parser.add_argument("--ground-truth", type=Path, default=Path("/gt"))
    parser.add_argument("--out", type=Path, required=True)
    return parser.parse_args()


def main() -> int:
    """Replay each corpus sequentially and checkpoint a reproducible JSON report after every seed."""

    args = parse_arguments()
    winner_path = args.work / "scripts/winner_config.json"
    winner = json.loads(winner_path.read_text(encoding="utf-8"))
    config = replace(ValleyCarveConfig(), **winner["vc_kwargs"])
    config = replace(config, **json.loads(args.config_overrides))
    if args.max_emb_r is not None:
        config = replace(config, max_emb_r=args.max_emb_r)
    if (args.merge_emb is None) != (args.merge_lex is None):
        raise ValueError("--merge-emb and --merge-lex must be supplied together")
    merge_fn = None
    merge_module = None
    research_merge_fn = None
    if args.merge_emb is not None:
        if args.merge_source == "production":
            if args.merge_mode != "anchor" or args.anchor_priority != "largest" or args.min_duplicate_share is None:
                raise ValueError("production merge requires anchor mode and --min-duplicate-share")
            merge_module = importlib.import_module("trend_processor.processing.story_fragments")
            merge_fn = merge_module.merge_repeated_story_fragments
            if args.verify_research_parity:
                research_merge_fn = importlib.import_module("subtrend_candidates").merge_same_story
        else:
            merge_module = importlib.import_module("subtrend_candidates")
            merge_fn = merge_module.merge_same_story
    source_paths = [Path(production_graph.__file__), Path(__file__), winner_path,
                    args.work / "scripts/harness.py", args.work / "scripts/match_variants.py"]
    if merge_fn is not None:
        source_paths.append(Path(merge_module.__file__))
        if args.merge_source == "production":
            source_paths.append(Path(production_graph.__file__).with_name("clustering.py"))
        if research_merge_fn is not None:
            source_paths.append(args.work / "scripts/subtrend_candidates.py")
    fingerprints = {str(path): file_hash(path) for path in source_paths}
    report: dict[str, Any] = {
        "variant": args.variant, "seeds": args.seeds, "production_config": asdict(config),
        "smart_match_config": winner["smart_match"], "postmerge": {
            "min_emb": args.merge_emb, "min_lex": args.merge_lex, "mode": args.merge_mode,
            "min_duplicate_share": args.min_duplicate_share, "source": args.merge_source,
            "anchor_priority": args.anchor_priority,
            "verify_research_parity": args.verify_research_parity},
        "source_sha256": fingerprints, "scope": "Production clustering, fixed offline matching/trend simulator; no DB or LLM.",
        "corpora": {},
    }
    labels_dir = args.ground_truth / "sets/trend-labels-20261127"
    labels = parse_labels([json.loads(line) for line in (labels_dir / "labels.jsonl").read_text(encoding="utf-8").splitlines() if line.strip()])
    expectations = load_expectations(labels_dir / "expectations.json")
    family_items = load_family_items(args.work / ".cache/subtrend-dedup/diagnostic-baseline-s42.json")
    report["diagnostic_family_item_ids"] = {name: sorted(items) for name, items in family_items.items()}
    ecco_items = frozenset(item_id for item_id, label in labels.items() if label.label == "ecco" and not label.unsure)
    args.out.parent.mkdir(parents=True, exist_ok=True)
    for corpus_name in args.corpora:
        corpus = load_corpus(args.work / ".cache" / f"{corpus_name}-corpus")
        corpus.umap_by_seed.clear()
        cache_dir = args.work / ".cache" / f"exact_{corpus_name}_hybrid"
        corpus_dir = args.work / ".cache" / f"{corpus_name}-corpus"
        manifest = {name: file_hash(corpus_dir / name) for name in ("runs.json", "docs.jsonl", "embeddings.npy")}
        parity = validate_cache(corpus, cache_dir, config)
        print(json.dumps({"corpus": corpus_name, "cache_parity": parity}), flush=True)
        per_seed = []
        corpus_report: dict[str, Any] = {"docs": len(corpus.docs), "runs": len(corpus.runs), "cache_parity": parity, "per_seed": per_seed}
        report["corpora"][corpus_name] = corpus_report
        cache_stats: dict[str, dict] = {}
        corpus_report["production_label_cache"] = cache_stats
        corpus_report["production_merge_parity_runs"] = {}

        def cluster_fn(current_corpus: FlatCorpus, run: Any, seed: int) -> np.ndarray:
            """Cluster one cached run with production code and optional same-story postmerge."""

            features, graph = load_cached_run(cache_dir, run.index)
            if graph.shape[0] != len(run.kept_indices):
                raise ValueError(f"cached run {run.index} differs from the corpus document order")
            labels_array, hit, key = cached_production_labels(
                args.work / ".cache/subtrend-dedup/labels", manifest, config,
                fingerprints[str(Path(production_graph.__file__))], run, seed, features, graph)
            stats = cache_stats.setdefault(str(seed), {"hits": 0, "misses": 0, "key": key})
            stats["hits" if hit else "misses"] += 1
            if merge_fn is not None:
                texts = [current_corpus.docs[index].analysis_text for index in run.kept_indices]
                if args.merge_source == "production":
                    merged = merge_fn(labels_array.copy(), features, texts, min_emb=args.merge_emb,
                                      min_lex=args.merge_lex, min_duplicate_share=args.min_duplicate_share)
                    if research_merge_fn is not None:
                        reference = research_merge_fn(labels_array, features, texts=texts, min_emb=args.merge_emb,
                                                      min_lex=args.merge_lex, min_duplicate_share=args.min_duplicate_share,
                                                      anchor_priority=args.anchor_priority)
                        if not np.array_equal(merged, reference):
                            raise RuntimeError(f"production/research merge parity failed: {corpus_name} s{seed} run{run.index}")
                        parity_runs = corpus_report["production_merge_parity_runs"]
                        parity_runs[str(seed)] = parity_runs.get(str(seed), 0) + 1
                    labels_array = merged
                else:
                    merge_options = {} if args.min_duplicate_share is None else {
                        "texts": texts, "min_duplicate_share": args.min_duplicate_share}
                    labels_array = merge_fn(labels_array, features, min_emb=args.merge_emb,
                                            min_lex=args.merge_lex, mode=args.merge_mode,
                                            anchor_priority=args.anchor_priority, **merge_options)
            if run.index % 10 == 0 or run.index == len(current_corpus.runs) - 1:
                print(json.dumps({"variant": args.variant, "corpus": corpus_name, "seed": seed, "run": run.index,
                                  "clusters": len(set(labels_array.tolist()) - {-1})}), flush=True)
            return labels_array

        for seed in args.seeds:
            output = run_smart_series(corpus, seed=seed, cluster_fn=cluster_fn,
                                      match_cfg=SmartMatchConfig(**winner["smart_match"]),
                                      namespace=f"dedup-{args.variant}-{corpus_name}-s{seed}", ecco_items=ecco_items)
            score = score_goal(output, corpus, labels, expectations)
            score["llm_topic_calls"] = llm_analysis_calls(output)
            score["organ_donation_diagnostics"] = organ_diagnostics(output, corpus, labels, family_items)
            per_seed.append(score)
            corpus_report["summary"] = summarize_three_seeds(f"{args.variant}-{corpus_name}", per_seed)
            if fingerprints != {str(path): file_hash(path) for path in source_paths}:
                raise RuntimeError("evaluated source changed during replay; report would mix implementations")
            args.out.write_text(json.dumps(report, indent=2, ensure_ascii=False), encoding="utf-8")
            print(json.dumps({"variant": args.variant, "corpus": corpus_name, "seed": seed,
                              "percent": score["expectations_met"]["percent"], "ari": score["partition"]["ari"],
                              "fp": score["false_positives"]["count"], "runtime_seconds": score["runtime_seconds"],
                              "organ_trends": score["organ_donation_diagnostics"]["trends_opened_on_theme_groups"],
                              "organ_strict_trends": score["organ_donation_diagnostics"]["strict_majority_trend_openings"],
                              "organ_max_open": score["organ_donation_diagnostics"]["max_concurrent_strict_theme_trends"]}), flush=True)
            del output
            gc.collect()
        del corpus
        gc.collect()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
