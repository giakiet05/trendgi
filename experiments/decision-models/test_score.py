"""Tests for the scoring rules: python3 -m unittest test_score."""

import unittest

from score import confusion, input_tokens, zone


class ScoreTest(unittest.TestCase):
    """Edge cases that would silently change the verdict."""

    def test_confusion_counts_each_side(self):
        result = confusion([(True, True), (False, True), (True, False), (False, False), (False, False)])
        self.assertEqual((result["n"], result["wrong"], result["false_yes"], result["false_no"]), (5, 2, 1, 1))
        self.assertAlmostEqual(result["balanced"], (1 / 2 + 2 / 3) / 2)

    def test_balanced_needs_both_sides(self):
        self.assertIsNone(confusion([(True, True)])["balanced"])

    def test_zone_borders(self):
        self.assertEqual([zone(16 / 30), zone(15 / 30), zone(10 / 30), zone(9 / 30)], ["OK", "WATCH", "WATCH", "REMOVE"])

    def test_token_field_of_each_vendor(self):
        self.assertEqual((input_tokens({"input_tokens": 3}), input_tokens({"total_input_tokens": 4})), (3, 4))


if __name__ == "__main__":
    unittest.main()
