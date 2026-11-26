"""Keywords and centroids of topics split back by the merge guard (`group_keywords`, `guard_descriptions`, ADR-0026)."""

from __future__ import annotations

import unittest
from datetime import datetime, timezone

import numpy as np
from trend_processor.processing.clustering import group_keywords
from trend_processor.processing.embedding import from_binary
from trend_processor.steps.match_topics import guard_descriptions
from trend_processor.storage.processing import EligibleDocument

AT = datetime(2026, 11, 4, tzinfo=timezone.utc)
LABOUR = "công nhân nhà máy giày lương thưởng tết"
LAOS = "chủ tịch quốc hội lào thăm hữu nghị"
OTHER = "concert ca sĩ sân vận động vé"


def documents(prefix: str, count: int, text: str) -> list[EligibleDocument]:
    """Return `count` kept documents `<prefix><n>` with one text."""

    return [EligibleDocument(f"{prefix}{n}", f"item-{prefix}{n}", "news", AT, text) for n in range(count)]


def terms(keywords: list) -> list[str]:
    """Return the terms of `(term, weight)` pairs or keyword records."""

    return [entry["term"] if isinstance(entry, dict) else entry[0] for entry in keywords]


class GroupKeywordsTests(unittest.TestCase):
    """c-TF-IDF over arbitrary groups."""

    def test_each_group_gets_its_own_words(self) -> None:
        """Words of one group rank in that group, not in the others."""

        texts = [LABOUR] * 5 + [LAOS] * 5 + [OTHER] * 5
        groups = ["a"] * 5 + ["b"] * 5 + ["c"] * 5
        keywords = group_keywords(texts, groups, top_n=5)
        self.assertEqual(set(keywords), {"a", "b", "c"})
        self.assertTrue(any("lào" in term for term in terms(keywords["b"])))
        self.assertFalse(any("lào" in term for term in terms(keywords["a"]) + terms(keywords["c"])))
        self.assertLessEqual(len(keywords["a"]), 5)
        weights = [weight for _term, weight in keywords["a"]]
        self.assertEqual(weights, sorted(weights, reverse=True))

    def test_edge_cases(self) -> None:
        """Mismatched lengths raise; no text or only empty texts give empty keywords."""

        with self.assertRaises(ValueError):
            group_keywords(["a"], [])
        self.assertEqual(group_keywords([], []), {})
        self.assertEqual(group_keywords(["", ""], ["a", "b"]), {"a": [], "b": []})


class GuardDescriptionsTests(unittest.TestCase):
    """Topics touched by a guarded cluster are described from their own members."""

    def test_split_topics_get_their_own_keywords_and_centroid(self) -> None:
        """The labour topic loses the Laos words and vector; untouched clusters are not described."""

        labour, laos, other = documents("w", 6, LABOUR), documents("l", 4, LAOS), documents("o", 5, OTHER)
        outlier = EligibleDocument("x0", "item-x0", "news", AT, "thời tiết mưa")
        clusters = [{"label": 0, "members": [doc.id for doc in labour + laos]}, {"label": 1, "members": [doc.id for doc in other]}]
        assigned = {**{doc.id: "labour" for doc in labour}, **{doc.id: "laos" for doc in laos}, **{doc.id: "concert" for doc in other}}
        guarded = {0: {doc.content_item_id: "laos" for doc in laos}}
        labour_vec, laos_vec = np.array([1, 0, 0, 0], dtype=np.float32), np.array([0, 1, 0, 0], dtype=np.float32)
        embeddings = {**{doc.id: labour_vec for doc in labour}, **{doc.id: laos_vec for doc in laos[:3]}}
        fields = guard_descriptions(clusters, labour + laos + other + [outlier], assigned, guarded, embeddings)

        self.assertEqual(set(fields), {"labour", "laos"})
        self.assertFalse(any("lào" in term for term in terms(fields["labour"]["keywords"])))
        self.assertTrue(any("lào" in term for term in terms(fields["laos"]["keywords"])))
        self.assertEqual(fields["labour"]["name"], ", ".join(terms(fields["labour"]["keywords"])[:3]))
        np.testing.assert_allclose(from_binary(bytes(fields["labour"]["centroid"])), labour_vec, atol=1e-6)
        np.testing.assert_allclose(from_binary(bytes(fields["laos"]["centroid"])), laos_vec, atol=1e-6)

    def test_topic_without_vectors_keeps_no_centroid(self) -> None:
        """Without any member vector the centroid field is left out, so the stored one stays."""

        labour, laos = documents("w", 3, LABOUR), documents("l", 3, LAOS)
        clusters = [{"label": 0, "members": [doc.id for doc in labour + laos]}]
        assigned = {**{doc.id: "labour" for doc in labour}, **{doc.id: "laos" for doc in laos}}
        fields = guard_descriptions(clusters, labour + laos, assigned, {0: {doc.content_item_id: "laos" for doc in laos}}, {})
        self.assertNotIn("centroid", fields["laos"])
        self.assertIn("keywords", fields["laos"])


if __name__ == "__main__":
    unittest.main()
