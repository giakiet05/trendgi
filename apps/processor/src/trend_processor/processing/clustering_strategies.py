"""Clustering algorithms behind one interface, picked by `ProcessingParameters.clustering_method` (ADR-0048).

Each strategy turns embeddings into a label per document. Describing the clusters (c-TF-IDF keywords, samples)
and scoring them (`cluster_validity`) are shared and stay in `processing.clustering`, so a new algorithm only
needs a strategy here, its parameter sub-model and its config fields.
"""

from __future__ import annotations

from collections.abc import Callable, Sequence
from dataclasses import dataclass, field
from typing import TYPE_CHECKING, Protocol

import numpy as np

from trend_processor.worker.schemas import ProcessingParameters, ValleyCarveParameters

if TYPE_CHECKING:
    from trend_processor.processing.graph_clustering import ValleyCarveConfig

Reducer = Callable[[np.ndarray, ProcessingParameters], np.ndarray]
PhaseDone = Callable[[str], None]


@dataclass(frozen=True)
class Partition:
    """Labels one strategy produced, before keywords and validity scores.

    Attributes:
        labels: Label per input document; -1 marks an outlier. Labels are not ordered by size.
        validity_space: Space the density scores (DBCV, reduced silhouette) are computed in; None skips them.
        stages: Optional per-document intermediate labels for the cluster map, in input order.
    """

    labels: np.ndarray
    validity_space: np.ndarray | None = None
    stages: dict = field(default_factory=dict)


class ClusteringStrategy(Protocol):
    """One clustering algorithm.

    Attributes:
        name: Value of `clustering_method` that selects this strategy.
    """

    name: str

    def min_documents(self, params: ProcessingParameters) -> int:
        """Return the smallest window this algorithm can cluster.

        Args:
            params: Run parameters.

        Returns:
            Minimum number of documents; smaller windows are skipped as TOO_FEW_DOCUMENTS.
        """
        ...

    def partition(self, texts: Sequence[str], embeddings: np.ndarray, params: ProcessingParameters, *,
                  reducer: Reducer | None, phase_done: PhaseDone, tokens: Sequence[str | None] | None,
                  ages_hours: np.ndarray | None) -> Partition:
        """Cluster one window.

        Args:
            texts: Analysis texts in the same order as `embeddings`.
            embeddings: L2-normalized float32 matrix `(n, d)`.
            params: Run parameters.
            reducer: Replacement for the dimension reduction (experiments); strategies without one ignore it.
            phase_done: Called with a phase name after each phase, so the caller can time it.
            tokens: Stored keyword tokens per text (None where missing), or None to segment every text.
            ages_hours: Hours from publication to T per text, or None.

        Returns:
            Labels, the validity space and optional stages.
        """
        ...

    def replay_stages(self, texts: Sequence[str], embeddings: np.ndarray, params: ProcessingParameters, *,
                      tokens: Sequence[str | None] | None) -> Partition | None:
        """Recompute the partition with its intermediate stages for the cluster map lineage.

        Args:
            texts: Analysis texts of the stored run.
            embeddings: Stored embeddings, same order.
            params: Stored run parameters.
            tokens: Stored keyword tokens per text.

        Returns:
            The replayed partition with stages, or None when the algorithm records no stages.
        """
        ...


class HdbscanStrategy:
    """UMAP (or PCA, or none) + HDBSCAN + optional burst pass (ADR-0036)."""

    name = "hdbscan"

    def min_documents(self, params: ProcessingParameters) -> int:
        """UMAP needs more points than neighbors and components; HDBSCAN needs one possible cluster.

        Args:
            params: Run parameters.

        Returns:
            Minimum number of documents.
        """

        return max(params.min_cluster_size, params.umap_neighbors + 1, params.umap_components + 2)

    def partition(self, texts: Sequence[str], embeddings: np.ndarray, params: ProcessingParameters, *,
                  reducer: Reducer | None, phase_done: PhaseDone, tokens: Sequence[str | None] | None,
                  ages_hours: np.ndarray | None) -> Partition:
        """Reduce, cluster with HDBSCAN, then run the burst pass when enabled.

        Args:
            texts: Analysis texts (unused; HDBSCAN clusters embeddings only).
            embeddings: L2-normalized float32 matrix `(n, d)`.
            params: Run parameters (UMAP, HDBSCAN, burst pass).
            reducer: Replaces `clustering.reduce` when given.
            phase_done: Reports the `umap`, `hdbscan` and `merge` phases.
            tokens: Unused.
            ages_hours: Hours from publication to T; the burst pass needs them.

        Returns:
            Labels with the reduced space as validity space.
        """

        from trend_processor.processing.clustering import cluster, merge, reduce

        reduced = (reducer or reduce)(embeddings, params)
        phase_done("umap")
        raw = cluster(reduced, params)
        phase_done("hdbscan")
        labels = merge(raw, embeddings, params, reduced, ages_hours)
        phase_done("merge")
        return Partition(labels, reduced)

    def replay_stages(self, texts: Sequence[str], embeddings: np.ndarray, params: ProcessingParameters, *,
                      tokens: Sequence[str | None] | None) -> Partition | None:
        """HDBSCAN records no intermediate stages.

        Args:
            texts: Unused.
            embeddings: Unused.
            params: Unused.
            tokens: Unused.

        Returns:
            None.
        """

        return None


class ValleyCarveStrategy:
    """Two-scale density-valley graph clustering (ADR-0042) with the same-story fragment merge and size gate."""

    name = "valley_carve"

    def min_documents(self, params: ProcessingParameters) -> int:
        """A window smaller than the final size gate cannot hold one topic.

        Args:
            params: Run parameters.

        Returns:
            `max(valley_carve.min_topic_size, 2)`.
        """

        return max(params.valley_carve.min_topic_size, 2)

    def partition(self, texts: Sequence[str], embeddings: np.ndarray, params: ProcessingParameters, *,
                  reducer: Reducer | None, phase_done: PhaseDone, tokens: Sequence[str | None] | None,
                  ages_hours: np.ndarray | None) -> Partition:
        """Build the hybrid SNN graph, carve it, merge copied fragments and drop clusters under the size gate.

        Args:
            texts: Analysis texts in the same order as `embeddings`.
            embeddings: L2-normalized float32 matrix `(n, d)`.
            params: Run parameters; `params.valley_carve` holds every threshold.
            reducer: Unused; valley_carve works on the full embeddings.
            phase_done: Reports the `graph` and `valley_carve` phases.
            tokens: Stored keyword tokens for the TF-IDF features.
            ages_hours: Unused.

        Returns:
            Labels without a validity space (no reduction) and the coarse/carved stages.
        """

        from trend_processor.processing.graph_clustering import (
            build_hybrid_knn_graph,
            build_run_features,
            valley_carve_cluster,
        )
        from trend_processor.processing.story_fragments import (
            merge_repeated_story_fragments,
        )

        vc = params.valley_carve
        config = valley_carve_config(vc)
        features = build_run_features(embeddings, texts, tokens, min_df=config.min_df, max_df=config.max_df,
                                      max_features=config.max_features)
        adj = build_hybrid_knn_graph(features, k=config.k, lexical_weight=config.lexical_weight, sim_min=config.sim_min,
                                     graph_mode=config.graph_mode, snn_power=config.snn_power, block_size=config.block_size)
        phase_done("graph")
        stages: dict = {}
        labels = valley_carve_cluster(adj, features, seed=params.seed, config=config, stages=stages)
        labels = merge_repeated_story_fragments(labels, features, texts, min_emb=vc.fragment_min_emb,
                                                min_lex=vc.fragment_min_lex,
                                                min_duplicate_share=vc.fragment_min_duplicate_share)
        labels = drop_small_clusters(labels, vc.min_topic_size)
        phase_done("valley_carve")
        return Partition(labels, None, stages)

    def replay_stages(self, texts: Sequence[str], embeddings: np.ndarray, params: ProcessingParameters, *,
                      tokens: Sequence[str | None] | None) -> Partition | None:
        """Rerun the partition; it is deterministic for the stored parameters and seed.

        Args:
            texts: Analysis texts of the stored run.
            embeddings: Stored embeddings, same order.
            params: Stored run parameters.
            tokens: Stored keyword tokens per text.

        Returns:
            The replayed partition with coarse labels and carved flags; all outliers without stages when the
            window is below `min_documents`, as `cluster_documents` skips it.
        """

        if len(texts) < self.min_documents(params):
            return Partition(np.full(len(texts), -1, dtype=int))
        return self.partition(texts, embeddings, params, reducer=None, phase_done=lambda _name: None, tokens=tokens,
                              ages_hours=None)


def valley_carve_config(vc: ValleyCarveParameters) -> ValleyCarveConfig:
    """Build the graph clustering config from the run's valley_carve parameters.

    Args:
        vc: The run's `valley_carve` block.

    Returns:
        `ValleyCarveConfig` with every field taken from `vc`.
    """

    from dataclasses import fields as dataclass_fields

    from trend_processor.processing.graph_clustering import ValleyCarveConfig

    values = vc.model_dump()
    return ValleyCarveConfig(**{f.name: values[f.name] for f in dataclass_fields(ValleyCarveConfig)})


def drop_small_clusters(labels: np.ndarray, min_size: int) -> np.ndarray:
    """Turn every cluster with fewer than `min_size` documents into outliers.

    Args:
        labels: Label per document; negative labels are outliers.
        min_size: Smallest cluster kept.

    Returns:
        A new label array; kept clusters keep their labels.
    """

    result = np.asarray(labels, dtype=int).copy()
    clustered = result >= 0
    if not clustered.any():
        return result
    values, counts = np.unique(result[clustered], return_counts=True)
    small = values[counts < min_size]
    if len(small):
        result[np.isin(result, small)] = -1
    return result


CLUSTERING_STRATEGIES: dict[str, ClusteringStrategy] = {
    strategy.name: strategy for strategy in (HdbscanStrategy(), ValleyCarveStrategy())
}


def strategy_for(params: ProcessingParameters) -> ClusteringStrategy:
    """Return the strategy that `params.clustering_method` selects.

    Args:
        params: Run parameters.

    Returns:
        The registered strategy.

    Raises:
        ValueError: The method has no registered strategy.
    """

    strategy = CLUSTERING_STRATEGIES.get(params.clustering_method)
    if strategy is None:
        raise ValueError(f"unknown clustering method {params.clustering_method!r}; "
                         f"known: {', '.join(sorted(CLUSTERING_STRATEGIES))}")
    return strategy
