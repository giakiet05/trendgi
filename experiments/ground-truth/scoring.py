"""Score a clustering run against the labeled ground-truth sample (pure functions, standard library only).

Terms:
    target topic  One of the eight monitored topics; finance is scored per sub-label
                  (`finance_gold`, `finance_stocks`, `finance_crypto`).
    meaningful    A target topic or `other_meaningful`.
    junk          `out_of_scope`.
Documents marked `unsure` are left out of every metric and only counted. Finance documents with the
sub-label `mixed` fit any finance cluster, so they are left out of per-topic and partition metrics.
"""

from __future__ import annotations

import math
from collections import Counter, defaultdict
from collections.abc import Iterable, Sequence
from dataclasses import dataclass

OUTLIER = "__unclustered__"
FRAGMENT_SHARE = 0.10


@dataclass(frozen=True)
class LabeledDocument:
    """One labeled document joined with a run's result.

    Attributes:
        content_item_id: Item ID.
        label: Annotated label.
        sub_label: Finance sub-label, or None.
        related_label: Topic an out-of-scope or other document superficially relates to, or None.
        unsure: Whether the annotator was unsure.
        stratum: Sampling stratum.
        weight: Population documents represented; None for top-up documents.
        query_group: Target-topic group of the keyword query that found it; None for seed posts.
        source: Platform.
        cluster: Cluster or topic ID assigned by the run; None when not clustered.
    """

    content_item_id: str
    label: str
    sub_label: str | None
    related_label: str | None
    unsure: bool
    stratum: str
    weight: float | None
    query_group: str | None
    source: str
    cluster: str | None

    @property
    def key(self) -> str:
        """Return the scoring key: the label, with finance split by sub-label."""

        return f"finance_{self.sub_label}" if self.label == "finance" else self.label

    @property
    def is_target(self) -> bool:
        """Return True for a target-topic document."""

        return self.label not in ("other_meaningful", "out_of_scope")

    @property
    def is_junk(self) -> bool:
        """Return True for an out-of-scope document."""

        return self.label == "out_of_scope"

    @property
    def is_scored_target(self) -> bool:
        """Return True for a target document that takes part in per-topic metrics."""

        return self.is_target and self.key != "finance_mixed"


def _ratio(numerator: float, denominator: float) -> float | None:
    """Return a rounded ratio, or None when the denominator is zero (unknown, never zero)."""

    return round(numerator / denominator, 4) if denominator else None


def adjusted_rand_index(truth: Sequence[str], predicted: Sequence[str]) -> float:
    """Return the adjusted Rand index of two partitions.

    Args:
        truth: True class per document.
        predicted: Predicted cluster per document.

    Returns:
        ARI in [-1, 1]; 1.0 when both partitions are trivial and identical.

    Raises:
        ValueError: The sequences differ in length.
    """

    if len(truth) != len(predicted):
        raise ValueError("truth and predicted must have the same length")
    pairs = Counter(zip(truth, predicted, strict=True))
    index = sum(math.comb(count, 2) for count in pairs.values())
    truth_pairs = sum(math.comb(count, 2) for count in Counter(truth).values())
    predicted_pairs = sum(math.comb(count, 2) for count in Counter(predicted).values())
    total = math.comb(len(truth), 2)
    if total == 0:
        return 1.0
    expected = truth_pairs * predicted_pairs / total
    maximum = (truth_pairs + predicted_pairs) / 2
    if maximum == expected:
        return 1.0
    return (index - expected) / (maximum - expected)


def normalized_mutual_information(truth: Sequence[str], predicted: Sequence[str]) -> float:
    """Return the mutual information normalized by the arithmetic mean of the entropies.

    Args:
        truth: True class per document.
        predicted: Predicted cluster per document.

    Returns:
        NMI in [0, 1]; 1.0 when both partitions have zero entropy.

    Raises:
        ValueError: The sequences differ in length.
    """

    if len(truth) != len(predicted):
        raise ValueError("truth and predicted must have the same length")
    total = len(truth)
    if total == 0:
        return 1.0
    truth_counts, predicted_counts = Counter(truth), Counter(predicted)

    def entropy(counts: Counter[str]) -> float:
        return -sum(count / total * math.log(count / total) for count in counts.values())

    truth_entropy, predicted_entropy = entropy(truth_counts), entropy(predicted_counts)
    if truth_entropy == 0 and predicted_entropy == 0:
        return 1.0
    information = sum(count / total * math.log(count * total / (truth_counts[a] * predicted_counts[b]))
                      for (a, b), count in Counter(zip(truth, predicted, strict=True)).items())
    return max(0.0, information / ((truth_entropy + predicted_entropy) / 2))


def topic_scores(documents: Sequence[LabeledDocument]) -> dict[str, dict]:
    """Score every target topic against its best-matching cluster.

    The best cluster of a topic holds most of its documents. Precision is the share of that
    cluster's labeled documents that belong to the topic; recall is the share of the topic's
    documents inside that cluster.

    Args:
        documents: Labeled documents without unsure ones.

    Returns:
        Per topic key: documents, best cluster, precision, recall, F1, clustered share and the
        number of clusters holding at least 10% of the topic (fragmentation).
    """

    by_cluster: dict[str, list[LabeledDocument]] = defaultdict(list)
    for document in documents:
        if document.cluster is not None:
            by_cluster[document.cluster].append(document)
    scores: dict[str, dict] = {}
    for key in sorted({document.key for document in documents if document.is_scored_target}):
        members = [document for document in documents if document.key == key]
        spread = Counter(document.cluster for document in members if document.cluster is not None)
        entry: dict = {"documents": len(members), "clustered_share": _ratio(sum(spread.values()), len(members)),
                       "best_cluster": None, "precision": None, "recall": 0.0, "f1": None,
                       "fragments": sum(1 for count in spread.values() if count / len(members) >= FRAGMENT_SHARE)}
        if spread:
            best, hits = sorted(spread.items(), key=lambda item: (-item[1], item[0]))[0]
            # Mixed finance documents are neither right nor wrong inside a finance cluster.
            judged = [document for document in by_cluster[best]
                      if not (key.startswith("finance_") and document.key == "finance_mixed")]
            precision, recall = hits / len(judged), hits / len(members)
            entry.update(best_cluster=best, precision=round(precision, 4), recall=round(recall, 4),
                         f1=round(2 * precision * recall / (precision + recall), 4))
        scores[key] = entry
    return scores


def cluster_profiles(documents: Sequence[LabeledDocument]) -> list[dict]:
    """Describe every cluster that holds labeled documents.

    Args:
        documents: Labeled documents without unsure ones.

    Returns:
        Per cluster: labeled documents, majority key, purity and junk share, largest first.
    """

    by_cluster: dict[str, list[LabeledDocument]] = defaultdict(list)
    for document in documents:
        if document.cluster is not None:
            by_cluster[document.cluster].append(document)
    profiles = []
    for cluster, members in by_cluster.items():
        keys = Counter(document.key for document in members)
        majority, count = sorted(keys.items(), key=lambda item: (-item[1], item[0]))[0]
        profiles.append({"cluster": cluster, "labeled": len(members), "majority": majority,
                         "purity": round(count / len(members), 4),
                         "junk_share": round(sum(document.is_junk for document in members) / len(members), 4)})
    return sorted(profiles, key=lambda profile: (-profile["labeled"], profile["cluster"]))


def _rate(documents: Iterable[LabeledDocument], *, clustered: bool) -> dict:
    """Return the unweighted and population-weighted share of documents that are (not) clustered."""

    rows = list(documents)
    hits = [document for document in rows if (document.cluster is not None) == clustered]
    weighted = [document for document in rows if document.weight is not None]
    weighted_hits = sum(document.weight or 0.0 for document in weighted if (document.cluster is not None) == clustered)
    return {"documents": len(rows), "count": len(hits), "rate": _ratio(len(hits), len(rows)),
            "weighted_rate": _ratio(weighted_hits, sum(document.weight or 0.0 for document in weighted))}


def score_run(documents: Sequence[LabeledDocument]) -> dict:
    """Compute every run-dependent metric.

    Args:
        documents: Labeled documents joined with the run's cluster assignment.

    Returns:
        Report with counts, per-topic scores, macro averages, junk and missed rates, partition
        agreement (ARI, NMI) and cluster profiles.
    """

    sure = [document for document in documents if not document.unsure]
    topics = topic_scores(sure)
    measured = [entry for entry in topics.values() if entry["precision"] is not None]
    scored = [document for document in sure if document.is_scored_target]
    truth = [document.key for document in scored]
    predicted = [document.cluster or OUTLIER for document in scored]
    clustered_labeled = [document for document in sure if document.cluster is not None]
    return {
        "documents": {"labeled": len(documents), "unsure_excluded": len(documents) - len(sure),
                      "target": sum(document.is_target for document in sure),
                      "other_meaningful": sum(document.label == "other_meaningful" for document in sure),
                      "out_of_scope": sum(document.is_junk for document in sure),
                      "clustered": len(clustered_labeled)},
        "topics": topics,
        "macro": {
            "topics": len(topics), "topics_with_cluster": len(measured),
            "precision": _ratio(sum(entry["precision"] for entry in measured), len(measured)),
            "recall": _ratio(sum(entry["recall"] for entry in topics.values()), len(topics)),
            "f1": _ratio(sum(entry["f1"] for entry in measured), len(topics)),
        },
        # Junk that still entered a cluster, and meaningful documents left without a cluster.
        "junk_clustered": _rate((document for document in sure if document.is_junk), clustered=True),
        "meaningful_unclustered": _rate((document for document in sure if not document.is_junk), clustered=False),
        "target_unclustered": _rate((document for document in sure if document.is_target), clustered=False),
        "junk_share_of_clustered": _ratio(sum(document.is_junk for document in clustered_labeled), len(clustered_labeled)),
        "partition": {"documents": len(scored), "ari": round(adjusted_rand_index(truth, predicted), 4),
                      "nmi": round(normalized_mutual_information(truth, predicted), 4)},
        "clusters": cluster_profiles(sure),
    }


def dataset_profile(documents: Sequence[LabeledDocument]) -> dict:
    """Compute metrics that describe the collected data, independent of any run.

    Args:
        documents: Labeled documents.

    Returns:
        Off-query rates of keyword-search results (strict, and lenient when the related label
        matches), and label mix of the excluded and short-text strata.
    """

    sure = [document for document in documents if not document.unsure]

    def on_query(document: LabeledDocument, *, lenient: bool) -> bool:
        group = document.query_group or ""
        matches = document.key == group or (group.startswith("finance_") and document.key == "finance_mixed")
        if not matches and lenient and document.related_label:
            matches = group == document.related_label or (group.startswith("finance_") and document.related_label == "finance")
        return matches

    def off_query(rows: list[LabeledDocument]) -> dict:
        return {"documents": len(rows),
                "off_query_rate": _ratio(sum(not on_query(document, lenient=False) for document in rows), len(rows)),
                "off_query_rate_lenient": _ratio(sum(not on_query(document, lenient=True) for document in rows), len(rows))}

    expanded = [document for document in sure if document.stratum.startswith("expanded/")]
    by_group: dict[str, list[LabeledDocument]] = defaultdict(list)
    by_source: dict[str, list[LabeledDocument]] = defaultdict(list)
    for document in expanded:
        by_group[document.query_group or "unknown"].append(document)
        by_source[document.source].append(document)

    def mix(prefix: str) -> dict:
        rows = [document for document in sure if document.stratum.startswith(prefix)]
        return {"documents": len(rows), "meaningful_share": _ratio(sum(not document.is_junk for document in rows), len(rows)),
                "target_share": _ratio(sum(document.is_target for document in rows), len(rows))}

    return {
        "expanded": off_query(expanded),
        "expanded_by_query_group": {group: off_query(rows) for group, rows in sorted(by_group.items())},
        "expanded_by_source": {source: off_query(rows) for source, rows in sorted(by_source.items())},
        "excluded_stratum": mix("excluded/"),
        "short_text_stratum": mix("short/"),
    }
