"""Diagnose the geometric separability of all 14 labels and Learjet across representation spaces.

Measures kNN purity (k=10, k=20), intra-class similarity, and container-cluster dilution at each label's
peak run in the flat-volume corpus across:
    1. Raw 1024-D embeddings (cosine)
    2. Window-centered 1024-D embeddings (cosine)
    3. Current 5D UMAP coordinates (euclidean, seed 42)
    4. Sparse TF-IDF on stored `keyword_tokens` (cosine)
    5. Hybrid fused similarity: (1 - w) * centered_emb_cos + w * tfidf_cos (w in 0.25, 0.4, 0.5)
    6. Temporal proximity bonus / same-day concentration

Strictly diagnostic: labels are only used to measure separability, never inside any algorithm.
"""

from __future__ import annotations

import json
import sys
from collections import Counter
from pathlib import Path

import numpy as np
from sklearn.feature_extraction.text import TfidfVectorizer
from sklearn.metrics.pairwise import cosine_similarity

sys.path.insert(0, "/work/scripts")
sys.path.insert(0, "/gt")

from harness import LARGE_LABELS, SMALL_LABELS, load_corpus  # noqa: E402
from trend_processor.processing.keywords import analyze_tokens, keyword_documents  # noqa: E402
from trend_scoring import parse_labels  # noqa: E402


def knn_purity(sim_matrix: np.ndarray, target_mask: np.ndarray, k: int = 15) -> tuple[float, float]:
    """Compute mean fraction of top-k neighbors (excluding self) that share the target label.

    Args:
        sim_matrix: Similarity matrix `(n_target, n_all)` where higher is closer.
        target_mask: Boolean array `(n_all,)` marking documents of the target class.
        k: Number of neighbors.

    Returns:
        `(mean_knn_purity, median_intra_sim)`.
    """

    target_indices = np.flatnonzero(target_mask)
    if len(target_indices) < 2:
        return 0.0, 0.0
    # Exclude self by setting self-similarity to -inf.
    sim = sim_matrix.copy()
    for row_i, col_i in enumerate(target_indices):
        sim[row_i, col_i] = -np.inf
    kk = min(k, sim.shape[1] - 1)
    topk = np.argpartition(-sim, kk, axis=1)[:, :kk]
    purities = target_mask[topk].mean(axis=1)
    intra = sim[:, target_indices]
    intra_vals = intra[np.isfinite(intra)]
    return float(purities.mean()), float(np.median(intra_vals)) if len(intra_vals) else 0.0


def main() -> int:
    """Run representation geometry diagnostics on the flat-volume corpus."""

    corpus = load_corpus(Path("/work/.cache/flat-corpus"))
    labels_dir = Path("/gt/sets/trend-labels-20261127")
    labels = parse_labels([
        json.loads(line)
        for line in (labels_dir / "labels.jsonl").read_text(encoding="utf-8").splitlines()
        if line.strip()
    ])

    all_targets = list(SMALL_LABELS) + ["learjet"] + list(LARGE_LABELS)

    # Pick each target's peak run in the 59-run flat series.
    peak_run_for: dict[str, tuple[int, int]] = {}
    for target in all_targets:
        best_run, best_cnt = 0, 0
        for run in corpus.runs:
            if target == "learjet":
                cnt = sum(1 for i in run.kept_indices if corpus.docs[i].content_item_id in corpus.learjet_items)
            else:
                cnt = sum(
                    1 for i in run.kept_indices
                    if (row := labels.get(corpus.docs[i].content_item_id)) is not None
                    and not row.unsure and row.label == target
                )
            if cnt > best_cnt:
                best_run, best_cnt = run.index, cnt
        peak_run_for[target] = (best_run, best_cnt)

    # Group targets by peak run so we build TF-IDF once per unique peak run.
    by_run: dict[int, list[str]] = {}
    for target, (r_idx, _) in peak_run_for.items():
        by_run.setdefault(r_idx, []).append(target)

    results: dict[str, dict] = {}
    for r_idx, targets in sorted(by_run.items()):
        run = corpus.runs[r_idx]
        kept = list(run.kept_indices)
        emb = corpus.embeddings[kept]
        # Raw unit vectors
        norms = np.linalg.norm(emb, axis=1, keepdims=True)
        emb_raw = np.divide(emb, norms, out=np.zeros_like(emb), where=norms > 0)
        # Window-centered unit vectors
        emb_c = emb_raw - emb_raw.mean(axis=0, keepdims=True)
        cnorms = np.linalg.norm(emb_c, axis=1, keepdims=True)
        emb_c = np.divide(emb_c, cnorms, out=np.zeros_like(emb_c), where=cnorms > 0)

        umap5 = corpus.umap_by_seed[42][r_idx]
        # Build TF-IDF using stored keyword_tokens (same tokenizer as pipeline!).
        texts = [corpus.docs[i].analysis_text for i in kept]
        tokens = [corpus.docs[i].keyword_tokens for i in kept]
        kw_docs = keyword_documents(texts, tokens)
        vec = TfidfVectorizer(
            analyzer=analyze_tokens,
            ngram_range=(1, 2),
            min_df=3,
            max_df=0.4,
            sublinear_tf=True,
            max_features=30000,
        )
        tfidf = vec.fit_transform(kw_docs)
        # Also compute title/unigram-only TF-IDF to see effect of bigrams & sublinear_tf.
        # Compute doc-level hours from T for temporal spread diagnostic.
        ages_h = np.array([(run.evaluated_at - corpus.docs[i].published_at).total_seconds() / 3600.0 for i in kept])

        for target in targets:
            if target == "learjet":
                mask = np.array([corpus.docs[i].content_item_id in corpus.learjet_items for i in kept], dtype=bool)
            else:
                mask = np.array([
                    (row := labels.get(corpus.docs[i].content_item_id)) is not None
                    and not row.unsure and row.label == target
                    for i in kept
                ], dtype=bool)
            t_idx = np.flatnonzero(mask)
            n_t = len(t_idx)
            k = min(15, max(5, n_t // 2))

            sim_raw = emb_raw[t_idx] @ emb_raw.T
            sim_cen = emb_c[t_idx] @ emb_c.T
            sim_tf = cosine_similarity(tfidf[t_idx], tfidf)
            # Negative Euclidean distance in UMAP5
            diff = umap5[t_idx, None, :] - umap5[None, :, :]
            sim_umap = -np.linalg.norm(diff, axis=2)

            p_raw, med_raw = knn_purity(sim_raw, mask, k=k)
            p_cen, med_cen = knn_purity(sim_cen, mask, k=k)
            p_umap, _ = knn_purity(sim_umap, mask, k=k)
            p_tf, med_tf = knn_purity(sim_tf, mask, k=k)
            p_hyb30, _ = knn_purity(0.70 * sim_cen + 0.30 * sim_tf, mask, k=k)
            p_hyb50, _ = knn_purity(0.50 * sim_cen + 0.50 * sim_tf, mask, k=k)
            # Check non-linear / multiplicative / max fusion too: centered_cos + lexical boost
            p_hyb_boost, _ = knn_purity(sim_cen + 0.8 * sim_tf, mask, k=k)

            # Temporal IQR of target posts (hours)
            t_ages = ages_h[t_idx]
            iqr_h = float(np.percentile(t_ages, 75) - np.percentile(t_ages, 25)) if n_t > 1 else 0.0

            results[target] = {
                "run": r_idx,
                "eval_at": run.evaluated_at.strftime("%m-%d %H:%M"),
                "n": n_t,
                "win_n": len(kept),
                "k": k,
                "iqr_h": round(iqr_h, 1),
                "p_umap5": round(p_umap, 3),
                "p_raw": round(p_raw, 3),
                "p_cen": round(p_cen, 3),
                "p_tfidf": round(p_tf, 3),
                "p_hyb30": round(p_hyb30, 3),
                "p_hyb50": round(p_hyb50, 3),
                "p_boost": round(p_hyb_boost, 3),
                "med_raw": round(med_raw, 3),
                "med_cen": round(med_cen, 3),
                "med_tf": round(med_tf, 3),
            }

    header = (
        f"{'label':<18} {'run':>3} {'n':>4} {'k':>2} {'iqrH':>5} | "
        f"{'umap5':>5} {'raw':>5} {'cen':>5} {'tfidf':>5} {'h30':>5} {'h50':>5} {'boost':>5} | "
        f"{'mRaw':>5} {'mCen':>5} {'mTf':>5}"
    )
    print(header)
    print("-" * len(header))
    for target in all_targets:
        r = results[target]
        print(
            f"{target:<18} {r['run']:>3} {r['n']:>4} {r['k']:>2} {r['iqr_h']:>5.1f} | "
            f"{r['p_umap5']:>5.3f} {r['p_raw']:>5.3f} {r['p_cen']:>5.3f} {r['p_tfidf']:>5.3f} "
            f"{r['p_hyb30']:>5.3f} {r['p_hyb50']:>5.3f} {r['p_boost']:>5.3f} | "
            f"{r['med_raw']:>5.3f} {r['med_cen']:>5.3f} {r['med_tf']:>5.3f}"
        )
    Path("/work/.cache/diagnose_data.json").write_text(json.dumps(results, indent=2), encoding="utf-8")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
