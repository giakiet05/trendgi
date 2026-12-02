"""Tests of two-sided continuation; run inside the processor image (needs trend_processor)."""

from __future__ import annotations

import unittest

from two_sided import TwoSidedSetting, two_sided_match

LABOUR = {f"l{i}" for i in range(153)} | {f"e{i}" for i in range(20)}
ECCO_CLUSTER = {f"e{i}" for i in range(20)} | {f"n{i}" for i in range(44)}


class TwoSidedMatchTests(unittest.TestCase):
    """The ECCO takeover case and the ordinary continuation."""

    def test_deploy_rule_lets_event_cluster_take_broad_topic(self) -> None:
        """With topic share 0 (deploy), 20 shared items (31% of the cluster) continue the labour topic."""

        matches = two_sided_match({1: ECCO_CLUSTER}, {"labour": LABOUR}, setting=TwoSidedSetting(0.0, join_overlap=None), run_id="r")
        self.assertEqual(matches[0].topic_id, "labour")

    def test_topic_share_starts_new_topic_for_event_cluster(self) -> None:
        """20 of 173 topic items (12%) is below 0.3, so the ECCO cluster becomes a new topic."""

        matches = two_sided_match({1: ECCO_CLUSTER}, {"labour": LABOUR}, setting=TwoSidedSetting(0.3, join_overlap=None), run_id="r")
        self.assertNotEqual(matches[0].topic_id, "labour")
        self.assertIsNone(matches[0].similarity)

    def test_main_continuation_kept(self) -> None:
        """A cluster holding most of the topic still continues it under the two-sided rule."""

        cluster = {f"l{i}" for i in range(120)} | {f"x{i}" for i in range(30)}
        matches = two_sided_match({1: cluster, 2: ECCO_CLUSTER}, {"labour": LABOUR}, setting=TwoSidedSetting(0.3, join_overlap=None),
                                  run_id="r")
        self.assertEqual({match.label: match.topic_id for match in matches}[1], "labour")
        self.assertNotEqual({match.label: match.topic_id for match in matches}[2], "labour")


if __name__ == "__main__":
    unittest.main()
