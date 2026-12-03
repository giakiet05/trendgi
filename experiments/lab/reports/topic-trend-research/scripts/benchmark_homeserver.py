"""Homeserver resource benchmark (CPU wall time and peak RSS) on the largest 20k-doc window.

Runs a cold-start, uncached end-to-end window pass (`build_run_features -> build_hybrid_knn_graph ->
valley_carve_cluster`) on `full-corpus` Run 57 (`n=19,904`) and `flat-corpus` Run 58 (`n=11,445`).
Intended to be executed inside a resource-capped container (`--cpus=4 --memory=3g`) matching
homeserver constraints (Goal criterion 9: <= 2.0 GB peak RAM, <= 180s per run).
"""

from __future__ import annotations

import json
import resource
import sys
import time
from pathlib import Path

sys.path.insert(0, "/work/scripts")
sys.path.insert(0, "/gt")

from divisive_hybrid import valley_carve_cluster  # noqa: E402
from graph_clustering import build_hybrid_knn_graph, build_run_features  # noqa: E402
from harness import load_corpus  # noqa: E402


def bench_window(corpus_dir: Path, run_idx: int, cluster_kwargs: dict, *, block_size: int = 512) -> dict:
    """Measure cold-start stage timings and peak RSS for a single window."""

    corpus = load_corpus(corpus_dir)
    run = corpus.runs[run_idx]
    kept = list(run.kept_indices)
    emb = corpus.embeddings[kept]
    texts = [corpus.docs[i].analysis_text for i in kept]
    kw = [corpus.docs[i].keyword_tokens for i in kept]

    # Drop corpus reference before timing clustering peak.
    n_docs = len(kept)
    del corpus

    t0 = time.perf_counter()
    feats = build_run_features(emb, texts, kw)
    t_feat = time.perf_counter() - t0

    t1 = time.perf_counter()
    adj = build_hybrid_knn_graph(
        feats,
        k=20,
        lexical_weight=0.35,
        sim_min=0.35,
        graph_mode="snn",
        block_size=block_size,
    )
    t_graph = time.perf_counter() - t1

    t2 = time.perf_counter()
    labels = valley_carve_cluster(adj, feats, seed=42, **cluster_kwargs)
    t_clust = time.perf_counter() - t2

    total_s = t_feat + t_graph + t_clust
    peak_rss_mb = round(resource.getrusage(resource.RUSAGE_SELF).ru_maxrss / 1024.0, 1)
    n_clusters = len({int(x) for x in labels if x >= 0})
    n_outliers = int((labels < 0).sum())

    # Read cgroup v2 peak memory if available inside the container.
    cgroup_peak_mb = None
    for cg_path in (Path("/sys/fs/cgroup/memory.peak"), Path("/sys/fs/cgroup/memory/memory.max_usage_in_bytes")):
        if cg_path.exists():
            try:
                cgroup_peak_mb = round(int(cg_path.read_text().strip()) / (1024 * 1024), 1)
                break
            except ValueError:
                pass

    return {
        "corpus": corpus_dir.name,
        "run_idx": run_idx,
        "n_docs": n_docs,
        "block_size": block_size,
        "n_clusters": n_clusters,
        "n_outliers": n_outliers,
        "time_features_s": round(t_feat, 2),
        "time_graph_s": round(t_graph, 2),
        "time_cluster_s": round(t_clust, 2),
        "time_total_s": round(total_s, 2),
        "peak_rss_mb": peak_rss_mb,
        "cgroup_peak_mb": cgroup_peak_mb,
    }


def main() -> int:
    """CLI entrypoint: benchmark flat (11.4k) or full (19.9k) window."""

    target = sys.argv[1] if len(sys.argv) > 1 else "full"
    cfg_path = Path(sys.argv[2]) if len(sys.argv) > 2 else None
    raw_cfg = json.loads(cfg_path.read_text(encoding="utf-8")) if cfg_path and cfg_path.exists() else {}
    kwargs = raw_cfg.get("vc_kwargs", raw_cfg) if isinstance(raw_cfg, dict) else {}
    if target == "flat":
        res = bench_window(Path("/work/.cache/flat-corpus"), 58, kwargs)
    else:
        res = bench_window(Path("/work/.cache/full-corpus"), 57, kwargs)
    print(json.dumps(res, indent=2), flush=True)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
