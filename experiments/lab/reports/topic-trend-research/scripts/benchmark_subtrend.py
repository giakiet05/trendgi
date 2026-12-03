"""Benchmark the uncached production graph pipeline on one exported corpus window.

The default is full-corpus run 57 (19,904 documents). Run in a fresh CPU/memory-capped
Processor container: feature extraction, exact graph construction, and cold Numba
compilation are included. No cached graphs, UMAP projections, database, or LLM are used.
"""

from __future__ import annotations

import argparse
import gc
import hashlib
import inspect
import json
import resource
import sys
import time
from dataclasses import asdict, replace
from pathlib import Path
from typing import Any

PROCESS_STARTED = time.perf_counter()
sys.path.insert(0, "/src")
sys.path.insert(0, str(Path(__file__).resolve().parent))

import numpy as np  # noqa: E402
from trend_processor.processing import graph_clustering as production_graph  # noqa: E402
from trend_processor.processing import keywords as production_keywords  # noqa: E402


def load_window(corpus_dir: Path, run_index: int) -> tuple[np.ndarray, list[str], list[str | None], dict[str, Any]]:
    """Read one window using the exported format consumed by ``harness.load_corpus``.

    Args:
        corpus_dir: Directory containing runs.json, docs.jsonl, and embeddings.npy.
        run_index: Zero-based window index in runs.json.

    Returns:
        Selected embeddings, texts, stored keyword tokens, and window metadata.

    Raises:
        OSError: If a required corpus file cannot be read.
        ValueError: If the export is inconsistent or the window is empty.
        IndexError: If the requested run does not exist.
    """

    metadata = json.loads((corpus_dir / "runs.json").read_text(encoding="utf-8"))
    if not 0 <= run_index < len(metadata["runs"]):
        raise IndexError(f"run index {run_index} is outside this corpus")
    run = metadata["runs"][run_index]
    kept = np.asarray(run["kept_indices"], dtype=np.int64)
    if kept.size == 0 or len(np.unique(kept)) != len(kept) or np.any(kept < 0):
        raise ValueError("kept_indices must contain distinct non-negative document indices")
    positions = {int(index): position for position, index in enumerate(kept)}
    texts = [""] * len(kept)
    tokens: list[str | None] = [None] * len(kept)
    found = 0
    with (corpus_dir / "docs.jsonl").open(encoding="utf-8") as handle:
        for index, line in enumerate(handle):
            position = positions.get(index)
            if position is None:
                continue
            row = json.loads(line)
            texts[position] = row.get("analysis_text") or ""
            tokens[position] = row.get("keyword_tokens")
            found += 1
    if found != len(kept):
        raise ValueError(f"docs.jsonl contains {found} of {len(kept)} requested documents")
    # Loading only selected rows avoids unrelated windows and all three UMAP caches.
    all_embeddings = np.load(corpus_dir / "embeddings.npy", mmap_mode="r", allow_pickle=False)
    if all_embeddings.ndim != 2 or int(kept.max()) >= all_embeddings.shape[0]:
        raise ValueError("embeddings.npy is inconsistent with kept_indices")
    embeddings = np.asarray(all_embeddings[kept], dtype=np.float32)
    del all_embeddings
    return embeddings, texts, tokens, {
        "corpus": corpus_dir.name,
        "run_index": run_index,
        "run_id": run["run_id"],
        "evaluated_at": run["evaluated_at"],
        "n_docs": len(kept),
        "embedding_dimensions": embeddings.shape[1],
    }


def source_fingerprint(paths: dict[str, Path]) -> dict[str, Any]:
    """Hash the actual loaded source files and a deterministic aggregate manifest.

    Args:
        paths: Human-readable component names mapped to their source paths.

    Returns:
        Component paths/SHA-256 values and an aggregate SHA-256.

    Raises:
        OSError: If any source file cannot be read.
    """

    files = {name: {"path": str(path), "sha256": hashlib.sha256(path.read_bytes()).hexdigest()}
             for name, path in sorted(paths.items())}
    hashes = {name: entry["sha256"] for name, entry in files.items()}
    digest = hashlib.sha256(json.dumps(hashes, sort_keys=True).encode("utf-8")).hexdigest()
    return {"sha256": digest, "files": files}


def cgroup_memory() -> dict[str, Any]:
    """Read container memory counters while reporting unavailable optional counters.

    Returns:
        Byte counters, the memory limit, and any read/parse errors for cgroup v2 or v1.
    """

    root = Path("/sys/fs/cgroup")
    version = 2 if (root / "cgroup.controllers").exists() else 1
    names = ({"peak_bytes": "memory.peak", "current_bytes": "memory.current", "limit_bytes": "memory.max"}
             if version == 2 else
             {"peak_bytes": "memory/memory.max_usage_in_bytes", "current_bytes": "memory/memory.usage_in_bytes",
              "limit_bytes": "memory/memory.limit_in_bytes"})
    result: dict[str, Any] = {"version": version}
    errors = []
    for key, name in names.items():
        try:
            value = (root / name).read_text(encoding="utf-8").strip()
            result[key] = value if value == "max" else int(value)
        except (OSError, ValueError) as error:
            result[key] = None
            errors.append(f"{name}: {error}")
    if errors:
        result["read_errors"] = errors
    return result


def benchmark(args: argparse.Namespace) -> dict[str, Any]:
    """Execute one production window without graph caches or warm-up passes.

    Args:
        args: Validated command-line settings.

    Returns:
        JSON-serializable timings, configuration, resource use, and source evidence.

    Raises:
        OSError: If corpus or source files cannot be read.
        ValueError: If document counts, parameters, or production outputs are invalid.
    """

    config = production_graph.ValleyCarveConfig()
    if args.max_emb_r is not None:
        config = replace(config, max_emb_r=args.max_emb_r)
    sources = {"benchmark": Path(__file__).resolve(),
               "production_graph": Path(production_graph.__file__).resolve(),
               "production_keywords": Path(production_keywords.__file__).resolve()}
    if not sources["production_graph"].is_relative_to(Path("/src")):
        raise ValueError("benchmark must import production graph source from /src")
    candidate = None
    merge_settings = None
    if args.merge_source == "production":
        from trend_processor.processing import story_fragments as candidate

        sources["production_merge"] = Path(candidate.__file__).resolve()
        sources["production_entrypoint"] = Path(production_graph.__file__).with_name("clustering.py").resolve()
        parameters = inspect.signature(candidate.merge_repeated_story_fragments).parameters
        overrides = {"min_emb": args.merge_emb, "min_lex": args.merge_lex,
                     "min_duplicate_share": args.min_duplicate_share}
        merge_settings = {
            name: value if value is not None else parameters[name].default
            for name, value in overrides.items()
        }
    elif args.merge_source == "research":
        import subtrend_candidates as candidate

        sources["candidate_merge"] = Path(candidate.__file__).resolve()
        merge_settings = {"min_emb": args.merge_emb, "min_lex": args.merge_lex,
                          "mode": args.merge_mode, "min_duplicate_share": args.min_duplicate_share}
    fingerprint = source_fingerprint(sources)

    started = time.perf_counter()
    embeddings, texts, tokens, window = load_window(args.corpus, args.run_index)
    if window["n_docs"] != args.expected_docs:
        raise ValueError(f"expected {args.expected_docs} documents, found {window['n_docs']}")
    gc.collect()
    load_seconds = time.perf_counter() - started

    started = time.perf_counter()
    features = production_graph.build_run_features(
        embeddings, texts, tokens, min_df=config.min_df, max_df=config.max_df, max_features=config.max_features,
    )
    feature_seconds = time.perf_counter() - started
    started = time.perf_counter()
    graph = production_graph.build_hybrid_knn_graph(
        features, k=config.k, lexical_weight=config.lexical_weight, sim_min=config.sim_min,
        graph_mode=config.graph_mode, snn_power=config.snn_power, block_size=config.block_size,
    )
    graph_seconds = time.perf_counter() - started
    started = time.perf_counter()
    labels = production_graph.valley_carve_cluster(graph, features, seed=args.seed, config=config)
    cluster_seconds = time.perf_counter() - started
    clusters_before = len(np.unique(labels[labels >= 0]))
    merge_seconds = 0.0
    if candidate is not None:
        started = time.perf_counter()
        if args.merge_source == "production":
            labels = candidate.merge_repeated_story_fragments(labels, features, texts, **merge_settings)
        else:
            labels = candidate.merge_same_story(labels, features, texts=texts, **merge_settings)
        merge_seconds = time.perf_counter() - started
    pipeline_seconds = feature_seconds + graph_seconds + cluster_seconds + merge_seconds
    peak_rss_bytes = int(resource.getrusage(resource.RUSAGE_SELF).ru_maxrss) * 1024
    return {
        **window, "seed": args.seed, "cold_start": True, "cached_graph": False,
        "config": asdict(config),
        "optional_merge": None if candidate is None else {"source": args.merge_source, **merge_settings},
        "n_clusters_before_optional_merge": clusters_before,
        "n_clusters": len(np.unique(labels[labels >= 0])), "n_outliers": int(np.count_nonzero(labels < 0)),
        "graph_nnz": graph.nnz, "tfidf_shape": list(features.tfidf.shape),
        "timings_seconds": {"load_window": round(load_seconds, 6), "features": round(feature_seconds, 6),
                            "graph": round(graph_seconds, 6), "valley_carve": round(cluster_seconds, 6),
                            "optional_merge": round(merge_seconds, 6), "pipeline_total": round(pipeline_seconds, 6),
                            "process_until_report": round(time.perf_counter() - PROCESS_STARTED, 6)},
        "peak_rss_bytes": peak_rss_bytes, "peak_rss_mib": round(peak_rss_bytes / 1024**2, 3),
        "cgroup_memory": cgroup_memory(), "source": fingerprint,
    }


def main() -> int:
    """Parse CLI options and emit one benchmark JSON document.

    Returns:
        Zero after a successful benchmark; argparse rejects invalid settings.

    Raises:
        OSError: If corpus files or an optional output file cannot be accessed.
        ValueError: If the corpus or production computation is inconsistent.
    """

    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--corpus", type=Path, default=Path("/work/.cache/full-corpus"))
    parser.add_argument("--run-index", type=int, default=57)
    parser.add_argument("--expected-docs", type=int, default=19904)
    parser.add_argument("--seed", type=int, default=42)
    parser.add_argument("--max-emb-r", type=float)
    parser.add_argument("--merge-emb", type=float)
    parser.add_argument("--merge-lex", type=float)
    parser.add_argument("--merge-mode", "--mode", choices=("anchor", "dynamic"), default="anchor")
    parser.add_argument("--merge-source", choices=("none", "research", "production"), default="production")
    parser.add_argument("--min-duplicate-share", type=float)
    parser.add_argument("--out", type=Path)
    args = parser.parse_args()
    if (args.merge_emb is None) != (args.merge_lex is None):
        parser.error("--merge-emb and --merge-lex must be supplied together")
    if args.merge_source == "research" and args.merge_emb is None:
        parser.error("research merge requires --merge-emb and --merge-lex")
    if args.min_duplicate_share is not None and args.merge_emb is None and args.merge_source != "production":
        parser.error("--min-duplicate-share requires --merge-emb and --merge-lex")
    if args.merge_source == "production" and args.merge_mode != "anchor":
        parser.error("production merge uses frozen anchors")
    for name in ("merge_emb", "merge_lex", "max_emb_r", "min_duplicate_share"):
        value = getattr(args, name)
        if value is not None and not 0.0 <= value <= 1.0:
            parser.error(f"--{name.replace('_', '-')} must be between zero and one")
    if args.expected_docs < 1:
        parser.error("--expected-docs must be positive")
    result = benchmark(args)
    encoded = json.dumps(result, indent=2, ensure_ascii=False, allow_nan=False) + "\n"
    if args.out is not None:
        args.out.parent.mkdir(parents=True, exist_ok=True)
        args.out.write_text(encoded, encoding="utf-8")
    print(encoded, end="", flush=True)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
