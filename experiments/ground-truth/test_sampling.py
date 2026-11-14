"""Unit tests of the stratified sampler (standard library only)."""

from __future__ import annotations

import unittest

from sampling import Candidate, SamplingPlan, allocate, draw, query_group, sample, stratum_of


def candidate(index: int, **changes: object) -> Candidate:
    """Build a seed news document; keyword arguments override fields."""

    fields = {"content_item_id": f"item-{index}", "document_id": f"doc-{index}", "observation_id": f"obs-{index}",
              "source": "news", "scope": "seed", "query": None, "channel": "news:a", "topic_id": None,
              "excluding_flag": None, "short_text": False}
    fields.update(changes)
    return Candidate(**fields)  # type: ignore[arg-type]


PLAN = SamplingPlan(seed=1, expanded_group_quota={"olympia": 6}, expanded_source_power=0.5, expanded_min_per_source=2,
                    expanded_outlier_share=0.25, seed_quota={"news": {"clustered": 4, "outlier": 2}},
                    excluded_quota=2, short_quota=1, topic_minimum=3)


def population() -> list[Candidate]:
    """Return a small population covering every stratum kind."""

    rows = [candidate(i, topic_id="t1" if i % 2 else "t2") for i in range(20)]
    rows += [candidate(100 + i, channel=f"news:{i % 3}") for i in range(10)]
    rows += [candidate(200 + i, source="threads", scope="expanded", query="chung kết olympia 2026", topic_id="t3") for i in range(30)]
    rows += [candidate(300 + i, source="threads", scope="expanded", query="olympia năm thứ 26") for i in range(4)]
    rows += [candidate(400 + i, source="tiktok", scope="expanded", query="quán quân olympia 2026", topic_id="t3") for i in range(5)]
    rows += [candidate(500 + i, source="threads", excluding_flag="reply") for i in range(6)]
    rows += [candidate(600 + i, source="tiktok", short_text=True) for i in range(3)]
    rows += [candidate(700 + i, topic_id="t4") for i in range(2)]
    return rows


class QueryGroupTest(unittest.TestCase):
    """Query to group mapping."""

    def test_known_queries(self) -> None:
        self.assertEqual(query_group("giá vàng giảm"), "finance_gold")
        self.assertEqual(query_group("đường lên đỉnh olympia 2026"), "olympia")
        self.assertEqual(query_group("bạo loạn ở pháp"), "france_unrest")

    def test_unknown_query_fails(self) -> None:
        with self.assertRaises(ValueError):
            query_group("world cup")


class StratumTest(unittest.TestCase):
    """Stratum precedence."""

    def test_excluded_wins_over_short_and_scope(self) -> None:
        row = candidate(1, scope="expanded", query="giá vàng", excluding_flag="reply", short_text=True)
        self.assertEqual(stratum_of(row), ("excluded/news", "reply"))

    def test_expanded_uses_group_and_status(self) -> None:
        row = candidate(1, source="tiktok", scope="expanded", query="giá bitcoin", topic_id="t")
        self.assertEqual(stratum_of(row), ("expanded/finance_crypto/tiktok/clustered", "giá bitcoin"))

    def test_expanded_without_query_fails(self) -> None:
        with self.assertRaises(ValueError):
            stratum_of(candidate(1, scope="expanded"))


class AllocateTest(unittest.TestCase):
    """Quota allocation."""

    def test_respects_minimum_and_capacity(self) -> None:
        quota = allocate({"a": 100, "b": 4, "c": 1, "d": 0}, 12, power=0.5, minimum=2)
        self.assertEqual(sum(quota.values()), 12)
        self.assertEqual(quota["c"], 1)
        self.assertGreaterEqual(quota["b"], 2)
        self.assertNotIn("d", quota)

    def test_never_exceeds_population(self) -> None:
        self.assertEqual(allocate({"a": 3, "b": 2}, 50, power=1.0, minimum=0), {"a": 3, "b": 2})


class DrawTest(unittest.TestCase):
    """Round-robin draw."""

    def test_round_robin_over_subkeys(self) -> None:
        rows = [candidate(i) for i in range(12)]
        subkeys = {row.document_id: "big" if int(row.document_id.split("-")[1]) < 10 else "small" for row in rows}
        drawn = draw(rows, subkeys, 4, seed=1)
        self.assertEqual(sum(subkeys[row.document_id] == "small" for row in drawn), 2)


class SampleTest(unittest.TestCase):
    """End-to-end sampling."""

    def test_deterministic_and_unique(self) -> None:
        first, second = sample(population(), PLAN), sample(reversed(population()), PLAN)
        ids = [item.candidate.content_item_id for item in first.sampled]
        self.assertEqual(ids, [item.candidate.content_item_id for item in second.sampled])
        self.assertEqual(len(ids), len(set(ids)))

    def test_quotas_and_top_up(self) -> None:
        result = sample(population(), PLAN)
        per_stratum: dict[str, int] = {}
        for item in result.sampled:
            per_stratum[item.stratum] = per_stratum.get(item.stratum, 0) + 1
        self.assertEqual(per_stratum["seed/news/clustered"], 4)
        self.assertEqual(per_stratum["seed/news/outlier"], 2)
        self.assertEqual(per_stratum["excluded/threads"], 2)
        self.assertEqual(per_stratum["short/tiktok"], 1)
        self.assertEqual(sum(count for name, count in per_stratum.items() if name.startswith("expanded/olympia/")), 6)
        self.assertGreaterEqual(per_stratum["expanded/olympia/threads/outlier"], 1)
        per_topic: dict[str, int] = {}
        for item in result.sampled:
            if item.candidate.topic_id:
                per_topic[item.candidate.topic_id] = per_topic.get(item.candidate.topic_id, 0) + 1
        self.assertEqual(per_topic["t4"], 2)  # only two members exist
        for topic_id in ("t1", "t2", "t3"):
            self.assertGreaterEqual(per_topic[topic_id], 3)

    def test_weights_sum_to_stratum_population(self) -> None:
        result = sample(population(), PLAN)
        totals: dict[str, float] = {}
        for item in result.sampled:
            if item.weight is not None:
                totals[item.stratum] = totals.get(item.stratum, 0.0) + item.weight
        for stratum, total in totals.items():
            self.assertAlmostEqual(total, result.strata[stratum]["population"], places=2)
        self.assertTrue(all(item.weight is None for item in result.sampled if item.stratum == "topic_topup"))

    def test_duplicate_item_fails(self) -> None:
        with self.assertRaises(ValueError):
            sample([candidate(1), candidate(1)], PLAN)


if __name__ == "__main__":
    unittest.main()
