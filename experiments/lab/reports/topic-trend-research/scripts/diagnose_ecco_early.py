"""Inspect ECCO at Runs 54 (03/11 05:00) and 55 (03/11 11:00) inside Coarse Louvain to see why carving waited until 17:00."""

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


def main() -> int:
    corpus = load_corpus(Path("/work/.cache/flat-corpus"))
    store = CandidateStore(corpus, Path("/work/.cache/flat-candidates"))
    labels_dir = Path("/gt/sets/trend-labels-20261127")
    labels = parse_labels([
        json.loads(line)
        for line in (labels_dir / "labels.jsonl").read_text(encoding="utf-8").splitlines()
        if line.strip()
    ])

    for ridx in (54, 55, 56):
        run = corpus.runs[ridx]
        feats = store.features(ridx)
        adj = store.graph(ridx, k=20, lexical_weight=0.35, sim_min=0.35, graph_mode="snn")
        coarse = louvain_communities(adj, resolution=0.8, seed=42)
        doc_lbl = []
        for doc_idx in run.kept_indices:
            iid = corpus.docs[doc_idx].content_item_id
            row = labels.get(iid)
            doc_lbl.append(row.label if (row and not row.unsure and row.label != "noise") else None)

        by_c: dict[int, list[int]] = {}
        for i, c in enumerate(coarse):
            by_c.setdefault(int(c), []).append(i)

        print(f"\n=== Run {ridx} ({run.evaluated_at.strftime('%m-%d %H:%M')}) ===")
        for cid, idxs in by_c.items():
            ecco_n = sum(1 for i in idxs if doc_lbl[i] == "ecco")
            if ecco_n < 5:
                continue
            arr = np.asarray(idxs, dtype=np.int32)
            sz = len(arr)
            print(f"  COARSE sz={sz} ecco={ecco_n}")
            sub_adj = adj[arr][:, arr].tocsr()
            sub_deg = np.asarray(sub_adj.sum(axis=1)).ravel().astype(np.float64)
            sub_raw = cpm_communities(sub_adj, gamma_cpm=0.01, seed=42)
            by_s: dict[int, list[int]] = {}
            for pos, sc in enumerate(sub_raw):
                by_s.setdefault(int(sc), []).append(pos)
            micros = [arr[np.asarray(p, dtype=np.int32)] for p in by_s.values() if len(p) >= 8]
            print(f"  Raw CPM micros ({len(micros)}):")
            for m in sorted(micros, key=lambda g: -len(g)):
                ec = sum(1 for i in m if doc_lbl[i] == "ecco")
                coh, _ = community_cohesion(feats.emb_centered, m)
                print(f"    micro sz={len(m):3d} ecco={ec:2d} coh={coh:.2f}")
            merged = conductance_agglomerative_merge(
                micros, adj, feats, merge_min_cond=0.10, merge_emb_cos=0.60, merge_lex_cos=0.20
            )
            pos_of = {int(g): p for p, g in enumerate(arr)}
            all_pos = set(range(sz))
            tot_t = np.asarray(feats.tfidf[arr].sum(axis=0)).ravel()
            print(f"  Merged inside coarse ({len(merged)}):")
            for grp in sorted(merged, key=lambda g: -len(g)):
                ec = sum(1 for i in grp if doc_lbl[i] == "ecco")
                coh, cs = community_cohesion(feats.emb_centered, grp)
                loc_s = np.asarray([pos_of[int(g)] for g in grp], dtype=np.int32)
                loc_r = np.asarray(sorted(all_pos - set(loc_s.tolist())), dtype=np.int32)
                if len(loc_r) == 0:
                    print(f"    SUB sz={len(grp):3d} (100%) ecco={ec:2d} coh={coh:.2f}")
                    continue
                vol_s = float(sub_deg[loc_s].sum())
                cond_r = float(sub_adj[loc_s][:, loc_r].sum()) / vol_s if vol_s > 0 else 0.0
                _, cr = community_cohesion(feats.emb_centered, arr[loc_r])
                emb_r = float(cs @ cr)
                ts = np.asarray(feats.tfidf[grp].sum(axis=0)).ravel()
                tr = tot_t - ts
                lex_r = float((ts @ tr) / (np.linalg.norm(ts) * np.linalg.norm(tr) + 1e-12))
                print(
                    f"    SUB sz={len(grp):3d} ecco={ec:2d} coh={coh:.2f} | "
                    f"cond_R={cond_r:.3f} emb_R={emb_r:.2f} lex_R={lex_r:.2f}"
                )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
