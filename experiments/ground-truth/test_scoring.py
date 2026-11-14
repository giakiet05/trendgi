"""Unit tests of the scorer and the annotation parser (standard library only)."""

from __future__ import annotations

import unittest

from build_labels import parse_annotation
from scoring import (
    LabeledDocument, adjusted_rand_index, dataset_profile, normalized_mutual_information, score_run, topic_scores,
)


def document(index: int, label: str, cluster: str | None, **changes: object) -> LabeledDocument:
    """Build a labeled seed document; keyword arguments override fields."""

    fields = {"content_item_id": f"item-{index}", "label": label, "sub_label": None, "related_label": None,
              "unsure": False, "stratum": "seed/news/clustered", "weight": 1.0, "query_group": None,
              "source": "news", "cluster": cluster}
    fields.update(changes)
    return LabeledDocument(**fields)  # type: ignore[arg-type]


class PartitionTest(unittest.TestCase):
    """ARI and NMI."""

    def test_identical_partitions(self) -> None:
        truth, predicted = ["a", "a", "b", "b"], ["x", "x", "y", "y"]
        self.assertEqual(adjusted_rand_index(truth, predicted), 1.0)
        self.assertAlmostEqual(normalized_mutual_information(truth, predicted), 1.0)

    def test_known_value(self) -> None:
        # Classic example: one document of class a lands in the second cluster.
        truth, predicted = ["a", "a", "a", "b", "b", "b"], ["x", "x", "y", "y", "y", "y"]
        self.assertAlmostEqual(adjusted_rand_index(truth, predicted), 0.3243, places=4)
        self.assertAlmostEqual(normalized_mutual_information(truth, predicted), 0.4787, places=4)

    def test_trivial_partitions(self) -> None:
        self.assertEqual(adjusted_rand_index(["a", "a"], ["x", "x"]), 1.0)
        self.assertEqual(normalized_mutual_information(["a", "a"], ["x", "x"]), 1.0)
        self.assertEqual(normalized_mutual_information(["a", "b"], ["x", "x"]), 0.0)

    def test_length_mismatch(self) -> None:
        with self.assertRaises(ValueError):
            adjusted_rand_index(["a"], ["x", "y"])

    def test_matches_scikit_learn_when_available(self) -> None:
        try:
            from sklearn.metrics import adjusted_rand_score, normalized_mutual_info_score
        except ImportError:
            self.skipTest("scikit-learn is not installed")
        truth = ["a", "a", "b", "c", "c", "c", "b", "a", "d", "d"]
        predicted = ["x", "y", "y", "z", "z", "x", "y", "x", "w", "z"]
        self.assertAlmostEqual(adjusted_rand_index(truth, predicted), adjusted_rand_score(truth, predicted), places=10)
        self.assertAlmostEqual(normalized_mutual_information(truth, predicted),
                               normalized_mutual_info_score(truth, predicted), places=10)


class TopicScoreTest(unittest.TestCase):
    """Per-topic precision and recall."""

    def test_precision_recall_and_fragments(self) -> None:
        rows = [document(i, "olympia", "c1") for i in range(6)]
        rows += [document(10, "olympia", "c2"), document(11, "olympia", "c2"), document(12, "olympia", None), document(13, "olympia", None)]
        rows += [document(20, "out_of_scope", "c1"), document(21, "other_meaningful", "c1")]
        entry = topic_scores(rows)["olympia"]
        self.assertEqual(entry["best_cluster"], "c1")
        self.assertAlmostEqual(entry["precision"], 6 / 8)
        self.assertAlmostEqual(entry["recall"], 6 / 10)
        self.assertAlmostEqual(entry["clustered_share"], 0.8)
        self.assertEqual(entry["fragments"], 2)

    def test_topic_without_cluster(self) -> None:
        entry = topic_scores([document(1, "bigbang", None)])["bigbang"]
        self.assertIsNone(entry["precision"])
        self.assertEqual(entry["recall"], 0.0)

    def test_mixed_finance_is_neutral(self) -> None:
        rows = [document(1, "finance", "c1", sub_label="gold"), document(2, "finance", "c1", sub_label="gold"),
                document(3, "finance", "c1", sub_label="mixed")]
        scores = topic_scores(rows)
        self.assertNotIn("finance_mixed", scores)
        self.assertEqual(scores["finance_gold"]["precision"], 1.0)


class RunScoreTest(unittest.TestCase):
    """Run-level report."""

    def test_rates_and_unsure(self) -> None:
        rows = [document(1, "olympia", "c1"), document(2, "olympia", None, weight=9.0),
                document(3, "other_meaningful", None), document(4, "out_of_scope", "c1"),
                document(5, "out_of_scope", None, weight=None), document(6, "olympia", "c1", unsure=True)]
        report = score_run(rows)
        self.assertEqual(report["documents"]["unsure_excluded"], 1)
        self.assertEqual(report["junk_clustered"]["rate"], 0.5)
        self.assertEqual(report["junk_clustered"]["weighted_rate"], 1.0)  # the unweighted top-up document is ignored
        self.assertAlmostEqual(report["meaningful_unclustered"]["rate"], 2 / 3, places=4)
        self.assertAlmostEqual(report["meaningful_unclustered"]["weighted_rate"], 10 / 11, places=4)
        self.assertEqual(report["junk_share_of_clustered"], 0.5)
        self.assertEqual(report["clusters"][0]["cluster"], "c1")

    def test_empty_input(self) -> None:
        report = score_run([])
        self.assertIsNone(report["macro"]["precision"])
        self.assertIsNone(report["junk_clustered"]["rate"])


class DatasetProfileTest(unittest.TestCase):
    """Off-query and gate strata."""

    def test_off_query_strict_and_lenient(self) -> None:
        stratum = "expanded/bigbang/threads/clustered"
        rows = [document(1, "bigbang", "c", stratum=stratum, query_group="bigbang"),
                document(2, "out_of_scope", "c", stratum=stratum, query_group="bigbang", related_label="bigbang"),
                document(3, "out_of_scope", "c", stratum=stratum, query_group="bigbang"),
                document(4, "finance", "c", sub_label="mixed", stratum="expanded/finance_gold/tiktok/clustered", query_group="finance_gold")]
        profile = dataset_profile(rows)
        self.assertEqual(profile["expanded"]["off_query_rate"], 0.5)
        self.assertEqual(profile["expanded"]["off_query_rate_lenient"], 0.25)
        self.assertEqual(profile["expanded_by_query_group"]["finance_gold"]["off_query_rate"], 0.0)

    def test_gate_strata(self) -> None:
        rows = [document(1, "olympia", None, stratum="excluded/threads"), document(2, "out_of_scope", None, stratum="excluded/threads")]
        profile = dataset_profile(rows)
        self.assertEqual(profile["excluded_stratum"]["meaningful_share"], 0.5)
        self.assertIsNone(profile["short_text_stratum"]["meaningful_share"])


class AnnotationTest(unittest.TestCase):
    """Annotation line parsing."""

    def test_valid_lines(self) -> None:
        self.assertEqual(parse_annotation("7|FIN|mixed||0|")["sub_label"], "mixed")
        parsed = parse_annotation("22|OUT|commerce|IPH|1|seller post")
        self.assertEqual((parsed["label"], parsed["out_of_scope_reason"], parsed["related_label"], parsed["unsure"]),
                         ("out_of_scope", "commerce", "iphone_duo", True))

    def test_invalid_lines(self) -> None:
        for line in ("1|XXX|||0|", "1|FIN|||0|", "1|OUT|gold||0|", "1|OTH|gold||0|", "1|OTH||OUT|0|", "1|OTH|||2|", "1|OTH||0"):
            with self.assertRaises(ValueError, msg=line):
                parse_annotation(line)


if __name__ == "__main__":
    unittest.main()
