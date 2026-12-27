"""Shared loading, feature spaces and cluster metrics of the HDBSCAN fair comparison (offline, no DB, no LLM)."""

from __future__ import annotations

import json
import sys
from collections import Counter
from pathlib import Path

import numpy as np

sys.path[:0] = ["/scripts", "/gt"]
from harness import LARGE_LABELS, SMALL_LABELS, FlatCorpus, RunSpec, load_corpus  # noqa: E402
from trend_scoring import load_expectations, parse_labels  # noqa: E402

from trend_processor.processing.graph_clustering import RunFeatures, build_run_features  # noqa: E402

LABELS_DIR = Path("/gt/sets/trend-labels-20261127")
CACHE = Path("/lab/.cache")
LEXICAL_WEIGHT = 0.35


def load_labels() -> tuple[dict, dict]:
    """Return the parsed trend labels and expectations of the 66k set."""

    rows = [json.loads(line) for line in (LABELS_DIR / "labels.jsonl").read_text(encoding="utf-8").splitlines() if line.strip()]
    return parse_labels(rows), load_expectations(LABELS_DIR / "expectations.json")


def corpus_of(name: str) -> FlatCorpus:
    """Load one exported corpus (`flat` or `full`)."""

    return load_corpus(Path(f"/corpus/corpus-66k-{name}"))


def features_of(corpus: FlatCorpus, run: RunSpec) -> tuple[RunFeatures, list[str]]:
    """Build the production features (centering + TF-IDF) and texts of one window."""

    kept = list(run.kept_indices)
    texts = [corpus.docs[i].analysis_text for i in kept]
    tokens = [corpus.docs[i].keyword_tokens for i in kept]
    return build_run_features(corpus.embeddings[kept], texts, tokens), texts


def hybrid_knn(features: RunFeatures, k: int, block: int = 512) -> tuple[np.ndarray, np.ndarray]:
    """Return exact neighbor indices and distances (self first) under the similarity valley_carve uses.

    Args:
        features: Centered embeddings and TF-IDF of a window.
        k: Neighbors per document, including the document itself.
        block: Rows per matrix product.

    Returns:
        `(indices, distances)`, both `(n, k)`, sorted by distance; distance is 1 - hybrid similarity.
    """

    emb, tfidf = features.emb_centered, features.tfidf
    n = emb.shape[0]
    indices, distances = np.empty((n, k), dtype=np.int32), np.empty((n, k), dtype=np.float32)
    for start in range(0, n, block):
        end = min(start + block, n)
        sim = (1 - LEXICAL_WEIGHT) * (emb[start:end] @ emb.T) + LEXICAL_WEIGHT * (tfidf[start:end] @ tfidf.T).toarray()
        rows = np.arange(end - start)
        sim[rows, np.arange(start, end)] = np.inf
        top = np.argpartition(-sim, k, axis=1)[:, :k]
        values = np.take_along_axis(sim, top, axis=1)
        order = np.argsort(-values, axis=1, kind="stable")
        indices[start:end] = np.take_along_axis(top, order, axis=1)
        distances[start:end] = np.clip(1 - np.take_along_axis(values, order, axis=1), 0, 2)
    distances[:, 0] = 0
    return indices, distances


def event_scores(labels: np.ndarray, truth: list[str | None], min_docs: int = 20) -> dict:
    """Score one partition against the tracked events, before any topic matching.

    An event counts when the window holds at least `min_docs` of its documents. Its cluster is the one with the
    best F1; "clean" means purity >= 0.7 and coverage >= 0.5 there (the rule of the library benchmark in PR 232).

    Args:
        labels: Cluster per document; -1 is an outlier.
        truth: Event name, `noise`, or None (unsure/unlabeled) per document.
        min_docs: Smallest event measured.

    Returns:
        Per-event purity/coverage/F1/pieces, cluster count, outlier share.
    """

    sizes = Counter(labels[labels >= 0].tolist())
    events = {}
    for name in (*LARGE_LABELS, *SMALL_LABELS):
        idx = [i for i, value in enumerate(truth) if value == name]
        if len(idx) < min_docs:
            continue
        hits = Counter(int(labels[i]) for i in idx if labels[i] >= 0)
        best = max(((2 * c / (sizes[k] + len(idx)), c / sizes[k], c / len(idx)) for k, c in hits.items()), default=(0.0, 0.0, 0.0))
        events[name] = {"n": len(idx), "f1": best[0], "purity": best[1], "coverage": best[2],
                        "pieces": sum(c >= 0.1 * len(idx) for c in hits.values())}
    return {"events": events, "clusters": len(sizes), "outliers": float((labels < 0).mean())}
