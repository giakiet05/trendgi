"""Precompute exact candidate neighbor pairs `(emb_sim, lex_sim)` per run for fast multi-family screening.

For each of the 59 runs, computes exact window-centered 1024-D cosine and exact TF-IDF cosine in
memory-bounded blocks, and saves the union of top-50 embedding neighbors, top-40 hybrid (0.65/0.35)
neighbors, and top-25 lexical neighbors per document into `.cache/flat-candidates/run_XX.npz`.
Also saves lightweight per-run `emb_centered` norms and sparse TF-IDF for cohesion/merge evaluation.
"""

from __future__ import annotations

import os
import sys
import time
from concurrent.futures import ProcessPoolExecutor
from pathlib import Path

import numpy as np
from scipy import sparse

sys.path.insert(0, "/work/scripts")
sys.path.insert(0, "/gt")

from graph_clustering import build_run_features  # noqa: E402
from harness import load_corpus  # noqa: E402

_CORPUS = None
_OUT_DIR: Path | None = None


def _init_worker(cache_dir: str, out_dir: str) -> None:
    """Load corpus once per worker process."""

    global _CORPUS, _OUT_DIR
    os.environ["OPENBLAS_NUM_THREADS"] = "2"
    os.environ["OMP_NUM_THREADS"] = "2"
    _CORPUS = load_corpus(Path(cache_dir))
    _OUT_DIR = Path(out_dir)


def _process_run(run_idx: int) -> tuple[int, int, int, float]:
    """Compute and save candidate neighbor pairs for one run."""

    assert _CORPUS is not None and _OUT_DIR is not None
    t0 = time.perf_counter()
    out_path = _OUT_DIR / f"run_{run_idx:02d}.npz"
    if out_path.exists():
        return run_idx, 0, 0, 0.0

    run = _CORPUS.runs[run_idx]
    kept = list(run.kept_indices)
    n = len(kept)
    emb_raw = _CORPUS.embeddings[kept]
    texts = [_CORPUS.docs[i].analysis_text for i in kept]
    toks = [_CORPUS.docs[i].keyword_tokens for i in kept]
    feats = build_run_features(emb_raw, texts, toks)
    emb = feats.emb_centered
    tfidf = feats.tfidf

    k_emb, k_hyb, k_lex = min(50, n - 1), min(40, n - 1), min(25, n - 1)
    block_size = 1024

    indptr = np.zeros(n + 1, dtype=np.int32)
    cols_chunks: list[np.ndarray] = []
    esim_chunks: list[np.ndarray] = []
    lsim_chunks: list[np.ndarray] = []
    offset = 0

    for start in range(0, n, block_size):
        end = min(start + block_size, n)
        bsz = end - start
        s_emb = emb[start:end] @ emb.T
        s_lex = (tfidf[start:end] @ tfidf.T).toarray()
        s_hyb = np.float32(0.65) * s_emb + np.float32(0.35) * s_lex

        rows_ar = np.arange(bsz)
        cols_ar = np.arange(start, end)
        s_emb[rows_ar, cols_ar] = -np.inf
        s_lex[rows_ar, cols_ar] = -np.inf
        s_hyb[rows_ar, cols_ar] = -np.inf

        top_e = np.argpartition(-s_emb, k_emb, axis=1)[:, :k_emb]
        top_h = np.argpartition(-s_hyb, k_hyb, axis=1)[:, :k_hyb]
        top_l = np.argpartition(-s_lex, k_lex, axis=1)[:, :k_lex]

        for r in range(bsz):
            cand = np.unique(np.concatenate((top_e[r], top_h[r], top_l[r]))).astype(np.int32)
            es = s_emb[r, cand]
            ls = s_lex[r, cand]
            keep = (es >= 0.15) | (ls >= 0.15)
            cand = cand[keep]
            cols_chunks.append(cand)
            esim_chunks.append(es[keep].astype(np.float16))
            lsim_chunks.append(ls[keep].astype(np.float16))
            offset += len(cand)
            indptr[start + r + 1] = offset

    cols = np.concatenate(cols_chunks) if cols_chunks else np.zeros(0, dtype=np.int32)
    esim = np.concatenate(esim_chunks) if esim_chunks else np.zeros(0, dtype=np.float16)
    lsim = np.concatenate(lsim_chunks) if lsim_chunks else np.zeros(0, dtype=np.float16)

    np.savez(
        out_path,
        n=np.int32(n),
        indptr=indptr,
        cols=cols,
        emb_sim=esim,
        lex_sim=lsim,
        tfidf_indptr=tfidf.indptr.astype(np.int32),
        tfidf_indices=tfidf.indices.astype(np.int32),
        tfidf_data=tfidf.data.astype(np.float32),
        tfidf_shape=np.array(tfidf.shape, dtype=np.int32),
    )
    return run_idx, n, len(cols), round(time.perf_counter() - t0, 2)


def main() -> int:
    """Precompute candidate graphs for all 59 runs in parallel."""

    t0 = time.perf_counter()
    cache_dir = "/work/.cache/flat-corpus"
    out_dir = Path("/work/.cache/flat-candidates")
    out_dir.mkdir(parents=True, exist_ok=True)
    workers = 4
    with ProcessPoolExecutor(max_workers=workers, initializer=_init_worker, initargs=(cache_dir, str(out_dir))) as pool:
        for idx, n, edges, sec in pool.map(_process_run, range(59)):
            if idx % 10 == 0 or idx == 58:
                print(f"run {idx:02d}: n={n} cand_edges={edges} ({sec}s)", flush=True)
    print(f"Precomputed all 59 runs in {time.perf_counter() - t0:.1f}s", flush=True)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
