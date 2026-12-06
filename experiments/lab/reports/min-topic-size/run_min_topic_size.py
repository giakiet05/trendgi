"""Replay valley_carve on the 66k ground-truth corpora with several `valley_carve.min_topic_size` gates (plan v0.9.7 3.7).

Clustering follows the production path of ADR-0048 exactly: cached hybrid SNN graph -> `valley_carve_cluster`
-> `merge_repeated_story_fragments` -> `drop_small_clusters(min_topic_size)`. Matching and trend detection use the
fixed offline SmartMatch/trend simulator of topic-trend-research, so no database, service or LLM is involved.
The gate only removes clusters after carving, so the carve labels are computed once per corpus and seed and every
gate is applied to the same labels.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import statistics
import sys
from collections import Counter
from dataclasses import asdict, replace
from pathlib import Path
from typing import Any

import numpy as np
from scipy import sparse

from trend_processor.processing.clustering_strategies import drop_small_clusters, valley_carve_config
from trend_processor.processing.graph_clustering import RunFeatures, ValleyCarveConfig, valley_carve_cluster
from trend_processor.processing.story_fragments import merge_repeated_story_fragments
from trend_processor.worker.schemas import ValleyCarveParameters

sys.path.insert(0, "/scripts")
from harness import load_corpus, score_goal  # noqa: E402
from match_variants import SmartMatchConfig, run_smart_series  # noqa: E402
from trend_scoring import load_expectations, parse_labels  # noqa: E402

SIZE_BUCKETS = ((0, 30), (30, 50), (50, 100), (100, 10**9))


def load_cached_run(cache_dir: Path, run_index: int) -> tuple[RunFeatures, sparse.csr_matrix]:
    """Load one cached run's centred embeddings, TF-IDF and hybrid SNN graph.

    Args:
        cache_dir: `exact_<corpus>_hybrid` directory of topic-trend-research.
        run_index: Run position in the corpus.

    Returns:
        Production feature object and graph.

    Raises:
        OSError, KeyError: The cache file is missing or malformed.
    """

    with np.load(cache_dir / f"run_{run_index:02d}.npz") as archive:
        tfidf = sparse.csr_matrix((archive["t_data"], archive["t_indices"], archive["t_indptr"]),
                                  shape=tuple(int(v) for v in archive["t_shape"]))
        graph = sparse.csr_matrix((archive["a_data"], archive["a_indices"], archive["a_indptr"]),
                                  shape=tuple(int(v) for v in archive["a_shape"]))
        return RunFeatures(emb_centered=archive["emb_c"], tfidf=tfidf), graph


def bucket_counts(sizes: list[int]) -> dict[str, int]:
    """Count cluster sizes per report bucket.

    Args:
        sizes: Cluster sizes.

    Returns:
        Counts keyed `<low>-<high>` (the last bucket `100+`).
    """

    counts = {}
    for low, high in SIZE_BUCKETS:
        name = f"{low}+" if high >= 10**9 else f"{low}-{high - 1}"
        counts[name] = sum(low <= size < high for size in sizes)
    return counts


def trend_sizes(output: Any) -> dict[str, int]:
    """Topic size (documents of the run) of every stored trend at the run that opened it.

    Args:
        output: `SeriesOutput` of one replay.

    Returns:
        Topic size per trend ID.
    """

    by_run = {run.run_id: run for run in output.run_results}
    sizes = {}
    for trend in output.stored_trends:
        run = by_run.get(trend.created_by_run_id or "")
        if run is not None:
            sizes[trend.trend_id] = sum(1 for topic in run.topic_of.values() if topic == trend.topic_id)
    return sizes


def parse_arguments() -> argparse.Namespace:
    """Parse the replay options; argparse rejects invalid values."""

    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--corpora", nargs="+", choices=("full", "flat"), default=["full", "flat"])
    parser.add_argument("--seeds", nargs="+", type=int, default=[42, 43, 44])
    parser.add_argument("--gates", nargs="+", type=int, default=[18, 30, 50])
    parser.add_argument("--cache", type=Path, default=Path("/cache"))
    parser.add_argument("--scripts", type=Path, default=Path("/scripts"))
    parser.add_argument("--ground-truth", type=Path, default=Path("/gt"))
    parser.add_argument("--out", type=Path, required=True)
    return parser.parse_args()


def main() -> int:
    """Replay every corpus, seed and gate; checkpoint the JSON report after each series."""

    args = parse_arguments()
    defaults = ValleyCarveParameters()
    config = valley_carve_config(defaults)
    winner = json.loads((args.scripts / "winner_config.json").read_text(encoding="utf-8"))
    # The cached graphs and the SmartMatch winner were tuned for this config; refuse to mix configurations.
    if replace(ValleyCarveConfig(), **winner["vc_kwargs"], **winner["graph"]) != config:
        raise ValueError("winner_config.json differs from the production valley_carve defaults")
    labels_dir = args.ground_truth / "sets/trend-labels-20261127"
    labels = parse_labels([json.loads(line) for line in (labels_dir / "labels.jsonl").read_text(encoding="utf-8").splitlines()
                           if line.strip()])
    expectations = load_expectations(labels_dir / "expectations.json")
    ecco_items = frozenset(item for item, row in labels.items() if row.label == "ecco" and not row.unsure)
    report: dict[str, Any] = {
        "scope": "Production valley_carve path with cached graphs; fixed offline SmartMatch/trend simulator; no DB or LLM.",
        "valley_carve_defaults": defaults.model_dump(), "smart_match": winner["smart_match"], "gates": args.gates,
        "seeds": args.seeds, "corpora": {},
    }
    args.out.parent.mkdir(parents=True, exist_ok=True)
    for corpus_name in args.corpora:
        corpus = load_corpus(args.cache / f"{corpus_name}-corpus")
        corpus.umap_by_seed.clear()
        graph_dir = args.cache / f"exact_{corpus_name}_hybrid"
        corpus_report: dict[str, Any] = {"docs": len(corpus.docs), "runs": len(corpus.runs), "series": []}
        report["corpora"][corpus_name] = corpus_report
        for seed in args.seeds:
            carved: dict[int, np.ndarray] = {}
            for run in corpus.runs:
                features, graph = load_cached_run(graph_dir, run.index)
                if graph.shape[0] != len(run.kept_indices):
                    raise ValueError(f"cached run {run.index} differs from the corpus document order")
                texts = [corpus.docs[index].analysis_text for index in run.kept_indices]
                base = valley_carve_cluster(graph, features, seed=seed, config=config)
                carved[run.index] = merge_repeated_story_fragments(
                    base, features, texts, min_emb=defaults.fragment_min_emb, min_lex=defaults.fragment_min_lex,
                    min_duplicate_share=defaults.fragment_min_duplicate_share)
            digest = hashlib.sha256(b"".join(carved[i].tobytes() for i in sorted(carved))).hexdigest()
            print(json.dumps({"corpus": corpus_name, "seed": seed, "carved_labels_sha256": digest}), flush=True)
            for gate in args.gates:
                run_sizes: list[list[int]] = []

                def cluster_fn(_corpus: Any, run: Any, _seed: int, gate: int = gate) -> np.ndarray:
                    """Apply the size gate to the precomputed carve labels of one run."""

                    labels_array = drop_small_clusters(carved[run.index], gate)
                    run_sizes.append(sorted(Counter(labels_array[labels_array >= 0].tolist()).values()))
                    return labels_array

                output = run_smart_series(corpus, seed=seed, cluster_fn=cluster_fn,
                                          match_cfg=SmartMatchConfig(**winner["smart_match"]),
                                          namespace=f"mts-{gate}-{corpus_name}-s{seed}", ecco_items=ecco_items)
                score = score_goal(output, corpus, labels, expectations)
                sizes = trend_sizes(output)
                by_label = score["full_report"]["trends_by_label"]
                all_sizes = [size for sizes_of_run in run_sizes for size in sizes_of_run]
                series = {
                    "gate": gate, "seed": seed, "carved_labels_sha256": digest,
                    "expectations_percent": score["expectations_met"]["percent"],
                    "labels_all_met": score["expectations_met"]["labels_all_met"],
                    "ari": score["partition"]["ari"], "nmi": score["partition"]["nmi"],
                    "false_positives": score["false_positives"],
                    "small_purity_met": score["small_purity_met"],
                    "clusters_per_run_mean": round(statistics.mean(len(s) for s in run_sizes), 1),
                    "clustered_docs_per_run_mean": round(statistics.mean(sum(s) for s in run_sizes), 1),
                    "cluster_size_buckets_all_runs": bucket_counts(all_sizes),
                    "cluster_size_buckets_last_run": bucket_counts(run_sizes[-1]),
                    "topics_per_run_last20": score["topics_per_run_last20"],
                    "total_topics_created": score["total_topics_created"],
                    "trends_opened": len(output.stored_trends),
                    "labels": {name: {"detected": row["detection"]["detected"], "opened_at": row["detection"]["opened_at"],
                                      "coverage": row["coverage"], "purity": row["purity"], "fragments": row["fragments"],
                                      "all_met": row["all_met"],
                                      "missed": [c["check"] for c in row["checks"] if c["met"] is False]}
                               for name, row in by_label.items()},
                    "trends": [{**{key: profile[key] for key in ("opened_at", "majority", "tracked_label", "tracked_share",
                                                                    "labeled", "false_positive")},
                                "topic_size_at_open": sizes.get(profile["trend_id"])}
                               for profile in score["stored_trends"]],
                    "runtime_seconds": score["runtime_seconds"],
                }
                corpus_report["series"].append(series)
                args.out.write_text(json.dumps(report, indent=2, ensure_ascii=False), encoding="utf-8")
                print(json.dumps({key: series[key] for key in ("gate", "seed", "expectations_percent", "labels_all_met",
                                                               "ari", "trends_opened", "clusters_per_run_mean")}
                                 | {"corpus": corpus_name, "fp": series["false_positives"]["count"]}), flush=True)
        del corpus
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
