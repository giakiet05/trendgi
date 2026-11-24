"""Cluster one evaluation window with BERTopic (UMAP + HDBSCAN + c-TF-IDF) on precomputed embeddings.

The configuration mirrors experiments/bertopic/bertopic.ipynb so experiment results transfer.
"""

from __future__ import annotations

import time
from collections.abc import Callable, Sequence
from dataclasses import dataclass

import numpy as np

from trend_processor.processing.keywords import display_term, keyword_models
from trend_processor.worker.schemas import ProcessingParameters

TOP_N_WORDS = 10
REPRESENTATIVE_DOCUMENTS = 3
# Random members let a later LLM step spot incoherent clusters; centroid-near documents always look coherent.
SAMPLE_DOCUMENTS = 10


@dataclass(frozen=True)
class Cluster:
    """One discovered cluster.

    Attributes:
        label: BERTopic label within this run (>= 0).
        members: Indices of member documents in the input order.
        centroid: L2-normalized mean embedding of the members.
        keywords: `(term, c-TF-IDF weight)` pairs, best first.
        representative: Member indices closest to the centroid.
        sample: Seeded random member indices.
    """

    label: int
    members: list[int]
    centroid: np.ndarray
    keywords: list[tuple[str, float]]
    representative: list[int]
    sample: list[int]


@dataclass(frozen=True)
class ClusteringResult:
    """Clusters of one run.

    Attributes:
        clusters: Clusters ordered by label.
        labels: Label per input document; -1 marks an outlier.
        skipped_reason: Set when too few documents made clustering impossible.
    """

    clusters: list[Cluster]
    labels: list[int]
    skipped_reason: str | None = None


def normalize(vector: np.ndarray) -> np.ndarray:
    """Return the L2-normalized vector (zero vectors stay zero).

    Args:
        vector: Input vector.

    Returns:
        Normalized float32 vector.
    """

    norm = float(np.linalg.norm(vector))
    return (vector / norm if norm else vector).astype(np.float32)


def too_few_documents(count: int, params: ProcessingParameters) -> bool:
    """Tell whether a window is too small to cluster.

    UMAP needs more points than neighbors and components; HDBSCAN needs at least one possible cluster.

    Args:
        count: Number of documents to cluster.
        params: Run parameters.

    Returns:
        True when clustering must be skipped.
    """

    return count < max(params.min_cluster_size, params.umap_neighbors + 1, params.umap_components + 2)


def reduce(embeddings: np.ndarray, params: ProcessingParameters) -> np.ndarray:
    """Reduce embeddings with UMAP exactly as BERTopic does inside `fit_transform`.

    Args:
        embeddings: L2-normalized float32 matrix `(n, d)`.
        params: Run parameters (UMAP neighbors, components and seed).

    Returns:
        Reduced matrix `(n, umap_components)`; NaN values become 0 like in BERTopic.
    """

    from umap import UMAP

    model = UMAP(n_neighbors=params.umap_neighbors, n_components=params.umap_components, min_dist=0.0,
                 metric="cosine", random_state=params.seed, n_jobs=1)
    return np.nan_to_num(model.fit_transform(embeddings))


def cluster(reduced: np.ndarray, params: ProcessingParameters) -> np.ndarray:
    """Cluster reduced embeddings with HDBSCAN.

    Args:
        reduced: Output of `reduce`.
        params: Run parameters (minimum cluster size and samples).

    Returns:
        Raw HDBSCAN label per document; -1 marks an outlier. Labels are not ordered by size yet.
    """

    from hdbscan import HDBSCAN

    model = HDBSCAN(min_cluster_size=params.min_cluster_size, min_samples=params.min_samples,
                    metric="euclidean", cluster_selection_method=params.cluster_selection_method or "eom", prediction_data=True)
    model.fit(reduced)
    return np.asarray(model.labels_, dtype=int)


def merge(labels: np.ndarray, embeddings: np.ndarray, params: ProcessingParameters) -> np.ndarray:
    """Merge clusters of one run that describe the same subject.

    Merging is not implemented yet (v0.2 round 3); the hook keeps the step order fixed so c-TF-IDF
    keywords are always computed on the final labels.

    Args:
        labels: Labels from `cluster`.
        embeddings: Original embeddings in the same order.
        params: Run parameters.

    Returns:
        The labels unchanged.
    """

    return labels


def describe(texts: Sequence[str], embeddings: np.ndarray, labels: np.ndarray,
             params: ProcessingParameters) -> ClusteringResult:
    """Describe given clusters with c-TF-IDF keywords, representative and sampled members.

    BERTopic runs in manual mode: dimensionality reduction and clustering are replaced by pass-through
    models and the labels are supplied as `y`, so BERTopic only renumbers clusters by size and
    computes keywords. `y` must never reach a real UMAP model, which would turn it into supervised UMAP.
    Keywords come from `keyword_models`: segmented Vietnamese words without stop words, with frequent-word damping.

    Args:
        texts: Analysis texts in the same order as `embeddings`.
        embeddings: L2-normalized float32 matrix `(n, d)`.
        labels: Final cluster label per document; -1 marks an outlier.
        params: Run parameters (seed for the member sample).

    Returns:
        Clusters renumbered by descending size, with keywords, representative and sampled members.
    """

    from bertopic import BERTopic
    from bertopic.cluster import BaseCluster
    from bertopic.dimensionality import BaseDimensionalityReduction

    vectorizer, ctfidf = keyword_models()
    model = BERTopic(
        embedding_model=None,
        umap_model=BaseDimensionalityReduction(),
        hdbscan_model=BaseCluster(),
        vectorizer_model=vectorizer,
        ctfidf_model=ctfidf,
        # Without an embedding model BERTopic defaults to "english", which strips Vietnamese diacritics from keywords.
        language="multilingual",
        top_n_words=TOP_N_WORDS,
        calculate_probabilities=False,
        verbose=False,
    )
    final = [int(label) for label in model.fit_transform(list(texts), embeddings=embeddings, y=np.asarray(labels))[0]]
    return _clusters(model, final, embeddings, params)


Reducer = Callable[[np.ndarray, ProcessingParameters], np.ndarray]


def cluster_documents(texts: Sequence[str], embeddings: np.ndarray, params: ProcessingParameters,
                      reducer: Reducer | None = None, on_phase: Callable[[str, float], None] | None = None) -> ClusteringResult:
    """Cluster documents and describe every cluster: reduce, cluster, merge, then describe.

    Args:
        texts: Analysis texts in the same order as `embeddings`.
        embeddings: L2-normalized float32 matrix `(n, d)`.
        params: Run parameters (UMAP, HDBSCAN and seed).
        reducer: Replaces `reduce`, e.g. with a cached version in experiments; must return the same result.
        on_phase: Called after each phase (`umap`, `hdbscan`, `merge`, `keywords`) with its duration in seconds,
            so the caller can log and report progress during a long run.

    Returns:
        Clusters with keywords, representative and sampled members.

    Raises:
        ValueError: `texts` and `embeddings` differ in length.
    """

    if len(texts) != embeddings.shape[0]:
        raise ValueError("texts and embeddings must have the same length")
    if too_few_documents(len(texts), params):
        return ClusteringResult([], [-1] * len(texts), skipped_reason="TOO_FEW_DOCUMENTS")
    report = on_phase or (lambda _phase, _seconds: None)
    started = time.perf_counter()

    def phase_done(name: str) -> None:
        nonlocal started
        report(name, time.perf_counter() - started)
        started = time.perf_counter()

    reduced = (reducer or reduce)(embeddings, params)
    phase_done("umap")
    raw = cluster(reduced, params)
    phase_done("hdbscan")
    labels = merge(raw, embeddings, params)
    phase_done("merge")
    result = describe(texts, embeddings, labels, params)
    phase_done("keywords")
    return result


def _clusters(model: object, labels: list[int], embeddings: np.ndarray, params: ProcessingParameters) -> ClusteringResult:
    """Build cluster records from a fitted BERTopic model and its final labels."""

    members: dict[int, list[int]] = {}
    for index, label in enumerate(labels):
        if label >= 0:
            members.setdefault(label, []).append(index)
    clusters = []
    for label in sorted(members):
        indices = members[label]
        centroid = normalize(embeddings[indices].mean(axis=0))
        similarity = embeddings[indices] @ centroid
        closest = [indices[i] for i in np.argsort(-similarity, kind="stable")[:REPRESENTATIVE_DOCUMENTS]]
        rng = np.random.default_rng(params.seed + label)
        sample = sorted(int(i) for i in rng.choice(indices, size=min(SAMPLE_DOCUMENTS, len(indices)), replace=False))
        keywords = _readable_keywords(model.get_topic(label) or [])
        clusters.append(Cluster(label, indices, centroid, keywords, closest, sample))
    return ClusteringResult(clusters, labels)


def _readable_keywords(topic: Sequence[tuple[str, float]]) -> list[tuple[str, float]]:
    """Turn BERTopic topic terms into display form, keeping the best weight of terms that read the same.

    A segmented word (`iphone_duo`) and the bigram of its syllables (`iphone duo`) are separate features
    but one keyword for a reader.

    Args:
        topic: `(term, weight)` pairs from `BERTopic.get_topic`, best first.

    Returns:
        `(readable term, weight)` pairs, best first, without empty or repeated terms.
    """

    keywords: list[tuple[str, float]] = []
    seen: set[str] = set()
    for term, weight in topic:
        readable = display_term(str(term))
        if readable and readable not in seen:
            seen.add(readable)
            keywords.append((readable, float(weight)))
    return keywords
