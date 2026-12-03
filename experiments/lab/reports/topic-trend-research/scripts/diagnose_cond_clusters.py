"""Fast diagnostic on Runs 58 and 38 inspecting CPM + Conductance Merge cluster quality and noise distribution."""

from __future__ import annotations

import json
import sys
from collections import Counter
from pathlib import Path

import numpy as np

sys.path.insert(0, "/work/scripts")
sys.path.insert(0, "/gt")

from divisive_hybrid import (  # noqa: E402
    _cluster_internal_share,
    conductance_agglomerative_merge,
    cpm_communities,
)
from graph_clustering import community_cohesion  # noqa: E402
from harness import load_corpus  # noqa: E402
from screen_wave1 import CandidateStore  # noqa: E402
from trend_scoring import parse_labels  # noqa: E402


def inspect_run(store: CandidateStore, corpus, labels: dict, run_idx: int, gamma_cpm: float, merge_min_cond: float) -> None:
    """Print per-label purity/coverage and unlabeled cluster cohesion distribution after conductance merge."""

    run = corpus.runs[run_idx]
    feats = store.features(run_idx)
    adj = store.graph(run_idx, k=20, lexical_weight=0.35, sim_min=0.35, graph_mode="snn")
    raw = cpm_communities(adj, gamma_cpm=gamma_cpm, seed=42)
    by_c: dict[int, list[int]] = {}
    for i, c in enumerate(raw):
        by_c.setdefault(int(c), []).append(i)
    micros = [np.asarray(v, dtype=np.int32) for v in by_c.values() if len(v) >= 8]
    merged = conductance_agglomerative_merge(
        micros, adj, feats, merge_min_cond=merge_min_cond, merge_emb_cos=0.58, merge_lex_cos=0.18
    )

    node_deg = np.asarray(adj.sum(axis=1)).ravel().astype(np.float64)
    doc_lbl = []
    for doc_idx in run.kept_indices:
        iid = corpus.docs[doc_idx].content_item_id
        row = labels.get(iid)
        doc_lbl.append(row.label if (row and not row.unsure and row.label != "noise") else None)
    lbl_totals = Counter(x for x in doc_lbl if x is not None)

    print(f"\n=== Run {run_idx} ({run.evaluated_at.strftime('%m-%d %H:%M')}, n={len(run.kept_indices)}) "
          f"gamma={gamma_cpm} min_cond={merge_min_cond} | micros={len(micros)} -> merged={len(merged)} ===")

    # Inspect every ground-truth label's best cluster(s).
    lbl_hits: dict[str, list[tuple[int, int, float, float, int]]] = {}
    bg_clusters: list[tuple[int, float, float]] = []
    for g_idx, grp in enumerate(merged):
        sz = len(grp)
        coh, _ = community_cohesion(feats.emb_centered, grp)
        ishare = _cluster_internal_share(adj, node_deg, grp)
        cnts = Counter(doc_lbl[i] for i in grp if doc_lbl[i] is not None)
        if cnts:
            top_lbl, top_n = cnts.most_common(1)[0]
            if top_n >= 5:
                for lbl, n_hit in cnts.items():
                    if n_hit >= 5:
                        lbl_hits.setdefault(lbl, []).append((n_hit, sz, coh, ishare, g_idx))
            else:
                if sz >= 15:
                    bg_clusters.append((sz, coh, ishare))
        elif sz >= 15:
            bg_clusters.append((sz, coh, ishare))

    for lbl, tot in sorted(lbl_totals.items(), key=lambda kv: kv[1]):
        if tot < 10:
            continue
        hits = sorted(lbl_hits.get(lbl, []), key=lambda x: -x[0])
        if hits:
            top_n, top_sz, coh, ish, _ = hits[0]
            parts = ", ".join(f"{h}/{s}(c={c:.2f},is={ish_:.2f})" for h, s, c, ish_, _ in hits[:3])
            print(f"  {lbl:<18} tot={tot:>4} | best_cov={top_n/tot:.2f} best_pur={top_n/top_sz:.2f} | {parts}")
        else:
            print(f"  {lbl:<18} tot={tot:>4} | MISSING")

    # Show how many total clusters survive under different (min_size_small, min_small_coh, min_ishare) gates.
    all_stats = []
    for grp in merged:
        sz = len(grp)
        if sz < 15:
            continue
        coh, _ = community_cohesion(feats.emb_centered, grp)
        ish = _cluster_internal_share(adj, node_deg, grp)
        all_stats.append((sz, coh, ish))

    for ms, ml, cs, cl, min_ish in [
        (15, 80, 0.68, 0.0, 0.0),
        (18, 85, 0.74, 0.40, 0.0),
        (18, 85, 0.78, 0.45, 0.0),
        (18, 85, 0.78, 0.45, 0.45),
        (20, 90, 0.80, 0.50, 0.50),
    ]:
        kept = 0
        for sz, coh, ish in all_stats:
            if sz < ms:
                continue
            if sz < ml:
                frac = (sz - ms) / float(ml - ms)
                req = cs - frac * (cs - cl)
                if coh < req or ish < min_ish:
                    continue
            elif coh < cl:
                continue
            kept += 1
        print(f"  GATE(ms={ms},ml={ml},cs={cs},cl={cl},ish={min_ish}) -> kept={kept} clusters")

    bg_sizes = sorted(bg_clusters, key=lambda x: -x[0])[:10]
    print("  Top 10 bg clusters (sz, coh, ish):", [(s, round(c, 2), round(i, 2)) for s, c, i in bg_sizes])


def main() -> int:
    corpus = load_corpus(Path("/work/.cache/flat-corpus"))
    store = CandidateStore(corpus, Path("/work/.cache/flat-candidates"))
    labels_dir = Path("/gt/sets/trend-labels-20261127")
    labels = parse_labels([
        json.loads(line)
        for line in (labels_dir / "labels.jsonl").read_text(encoding="utf-8").splitlines()
        if line.strip()
    ])
    for gamma, cond in [(0.01, 0.10), (0.01, 0.12), (0.015, 0.11), (0.02, 0.10)]:
        inspect_run(store, corpus, labels, 58, gamma, cond)
        inspect_run(store, corpus, labels, 38, gamma, cond)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
