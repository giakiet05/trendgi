"""Diagnostic for Coarse Louvain + One-vs-Rest Density-Valley Sub-Event Carving on Runs 58 and 38.

Measures (cond(S, C\\S), emb_cos(S, C\\S), lex_cos(S, C\\S), coh(S), size(S)) for every CPM micro-cluster
inside Coarse Louvain communities, comparing sub-pockets of large topics vs genuine small events.
"""

from __future__ import annotations

import json
import sys
from collections import Counter
from pathlib import Path

import numpy as np

sys.path.insert(0, "/work/scripts")
sys.path.insert(0, "/gt")

from divisive_hybrid import conductance_agglomerative_merge, cpm_communities  # noqa: E402
from graph_clustering import community_cohesion, louvain_communities  # noqa: E402
from harness import load_corpus  # noqa: E402
from screen_wave1 import CandidateStore  # noqa: E402
from trend_scoring import parse_labels  # noqa: E402


def inspect_coarse_carving(
    store: CandidateStore, corpus, labels: dict, run_idx: int, coarse_res: float = 0.8, sub_gamma: float = 0.01
) -> None:
    """Inspect one-vs-rest conductance, emb_cos, lex_cos of local CPM sub-clusters inside Coarse Louvain."""

    run = corpus.runs[run_idx]
    feats = store.features(run_idx)
    adj = store.graph(run_idx, k=20, lexical_weight=0.35, sim_min=0.35, graph_mode="snn")
    coarse = louvain_communities(adj, resolution=coarse_res, seed=42)

    doc_lbl = []
    for doc_idx in run.kept_indices:
        iid = corpus.docs[doc_idx].content_item_id
        row = labels.get(iid)
        doc_lbl.append(row.label if (row and not row.unsure and row.label != "noise") else None)
    lbl_totals = Counter(x for x in doc_lbl if x is not None)

    by_coarse: dict[int, list[int]] = {}
    for i, c in enumerate(coarse):
        by_coarse.setdefault(int(c), []).append(i)

    coarse_kept = [np.asarray(v, dtype=np.int32) for v in by_coarse.values() if len(v) >= 20]
    print(f"\n=== Run {run_idx} (n={len(run.kept_indices)}) coarse_res={coarse_res} -> {len(coarse_kept)} coarse clusters (>=20) ===")

    # Show which coarse cluster owns each label, and inspect sub-clusters inside any coarse cluster containing a label.
    for arr in sorted(coarse_kept, key=lambda a: -len(a)):
        cnts = Counter(doc_lbl[i] for i in arr if doc_lbl[i] is not None)
        top_lbls = [(l, c) for l, c in cnts.most_common(4) if c >= 10]
        if not top_lbls:
            continue
        sz = len(arr)
        coh_c, _ = community_cohesion(feats.emb_centered, arr)
        lbl_str = ", ".join(f"{l}:{c}/{lbl_totals[l]}" for l, c in top_lbls)
        print(f"\n  COARSE sz={sz:>4} coh={coh_c:.2f} | {lbl_str}")

        sub_adj = adj[arr][:, arr].tocsr()
        sub_deg = np.asarray(sub_adj.sum(axis=1)).ravel().astype(np.float64)
        sub_raw = cpm_communities(sub_adj, gamma_cpm=sub_gamma, seed=42)
        by_s: dict[int, list[int]] = {}
        for pos, sc in enumerate(sub_raw):
            by_s.setdefault(int(sc), []).append(pos)
        micros = [arr[np.asarray(p, dtype=np.int32)] for p in by_s.values() if len(p) >= 8]
        if len(micros) <= 1:
            print("    (single unified CPM cluster)")
            continue
        # Light conductance merge inside parent to unify tiny sub-pieces of same sub-event.
        merged = conductance_agglomerative_merge(
            micros, adj, feats, merge_min_cond=0.10, merge_emb_cos=0.60, merge_lex_cos=0.20
        )
        pos_of = {int(g): p for p, g in enumerate(arr)}
        all_pos = set(range(sz))

        for grp in sorted(merged, key=lambda g: -len(g))[:8]:
            gsz = len(grp)
            if gsz < 15:
                continue
            scnts = Counter(doc_lbl[i] for i in grp if doc_lbl[i] is not None)
            s_lbl = scnts.most_common(1)[0] if scnts else ("noise", 0)
            coh_s, cent_s = community_cohesion(feats.emb_centered, grp)
            loc_s = np.asarray([pos_of[int(g)] for g in grp], dtype=np.int32)
            loc_r = np.asarray(sorted(all_pos - set(loc_s.tolist())), dtype=np.int32)
            if len(loc_r) == 0:
                print(f"    SUB sz={gsz:>4} (100% of parent) coh={coh_s:.2f} top={s_lbl[0]}:{s_lbl[1]}/{gsz}")
                continue
            rem_glob = arr[loc_r]
            vol_s = float(sub_deg[loc_s].sum())
            cut_sr = float(sub_adj[loc_s][:, loc_r].sum())
            cond_sr = cut_sr / vol_s if vol_s > 0 else 0.0
            _, cent_r = community_cohesion(feats.emb_centered, rem_glob)
            emb_sr = float(cent_s @ cent_r)
            ts = np.asarray(feats.tfidf[grp].sum(axis=0)).ravel()
            tr = np.asarray(feats.tfidf[rem_glob].sum(axis=0)).ravel()
            nts, ntr = float(np.linalg.norm(ts)), float(np.linalg.norm(tr))
            lex_sr = float((ts @ tr) / (nts * ntr)) if (nts > 0 and ntr > 0) else 0.0
            print(
                f"    SUB sz={gsz:>4} ({gsz/sz:>4.0%}) coh={coh_s:.2f} | "
                f"cond_R={cond_sr:.3f} emb_R={emb_sr:.2f} lex_R={lex_sr:.2f} | "
                f"top={s_lbl[0]}:{s_lbl[1]}/{gsz}"
            )


def main() -> int:
    corpus = load_corpus(Path("/work/.cache/flat-corpus"))
    store = CandidateStore(corpus, Path("/work/.cache/flat-candidates"))
    labels_dir = Path("/gt/sets/trend-labels-20261127")
    labels = parse_labels([
        json.loads(line)
        for line in (labels_dir / "labels.jsonl").read_text(encoding="utf-8").splitlines()
        if line.strip()
    ])
    for ridx in (58, 38):
        inspect_coarse_carving(store, corpus, labels, ridx, coarse_res=0.8, sub_gamma=0.01)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
