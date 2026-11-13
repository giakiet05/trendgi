"""Cluster one evaluation window with BERTopic (UMAP + HDBSCAN + c-TF-IDF) on precomputed embeddings.

The configuration mirrors experiments/bertopic/bertopic.ipynb so experiment results transfer.
"""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass

import numpy as np

from trend_processor.worker.schemas import ProcessingParameters

# Same keyword stop words as the experiment; they only affect c-TF-IDF keywords, never embeddings.
STOP_WORDS = ["và", "là", "của", "các", "những", "một", "được", "cho", "với", "trong", "này", "đó"]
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


def cluster_documents(texts: Sequence[str], embeddings: np.ndarray, params: ProcessingParameters) -> ClusteringResult:
    """Cluster documents and describe every cluster.

    Args:
        texts: Analysis texts in the same order as `embeddings`.
        embeddings: L2-normalized float32 matrix `(n, d)`.
        params: Run parameters (UMAP, HDBSCAN and seed).

    Returns:
        Clusters with keywords, representative and sampled members.

    Raises:
        ValueError: `texts` and `embeddings` differ in length.
    """

    if len(texts) != embeddings.shape[0]:
        raise ValueError("texts and embeddings must have the same length")
    # UMAP needs more points than neighbors and components; HDBSCAN needs at least one possible cluster.
    if len(texts) < max(params.min_cluster_size, params.umap_neighbors + 1, params.umap_components + 2):
        return ClusteringResult([], [-1] * len(texts), skipped_reason="TOO_FEW_DOCUMENTS")
    from bertopic import BERTopic
    from hdbscan import HDBSCAN
    from sklearn.feature_extraction.text import CountVectorizer
    from umap import UMAP

    model = BERTopic(
        embedding_model=None,
        umap_model=UMAP(n_neighbors=params.umap_neighbors, n_components=params.umap_components, min_dist=0.0,
                        metric="cosine", random_state=params.seed, n_jobs=1),
        hdbscan_model=HDBSCAN(min_cluster_size=params.min_cluster_size, min_samples=params.min_samples,
                              metric="euclidean", cluster_selection_method="eom", prediction_data=True),
        vectorizer_model=CountVectorizer(stop_words=STOP_WORDS, ngram_range=(1, 2), min_df=1),
        # Without an embedding model BERTopic defaults to "english", which strips Vietnamese diacritics from keywords.
        language="multilingual",
        top_n_words=TOP_N_WORDS,
        calculate_probabilities=False,
        verbose=False,
    )
    labels = [int(label) for label in model.fit_transform(list(texts), embeddings=embeddings)[0]]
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
        keywords = [(str(term), float(weight)) for term, weight in (model.get_topic(label) or []) if term]
        clusters.append(Cluster(label, indices, centroid, keywords, closest, sample))
    return ClusteringResult(clusters, labels)
