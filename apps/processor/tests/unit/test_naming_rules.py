"""Unit tests for the topic naming rule checks."""

from __future__ import annotations

import unittest

from trend_processor.processing.naming_rules import (
    BANNED_PREFIX,
    COLON,
    CONJUNCTION,
    LIST_COMMA,
    name_violations,
    naming_report,
)


class NameViolationsTest(unittest.TestCase):
    """Each rule fires on its pattern and only there."""

    def test_good_names_pass(self) -> None:
        """Names from the agreed target style break no rule."""

        for name in ("Concert BIGBANG tại Hà Nội", "iPhone Duo mở bán tại Việt Nam", "Xét xử Mr Pips Phó Đức Nam",
                     "Chung kết Đường lên đỉnh Olympia 2026", "Giá vàng", "Lừa đảo hơn 8.400 tỷ đồng"):
            with self.subTest(name=name):
                self.assertEqual(name_violations(name), ())

    def test_conjunction_va(self) -> None:
        """A standalone "và" joins two subjects; letters inside other words do not count."""

        self.assertEqual(name_violations("Concert BIGBANG tại Hà Nội và sức nóng ngày diễn"), (CONJUNCTION,))
        self.assertEqual(name_violations("Và rồi"), (CONJUNCTION,))
        self.assertEqual(name_violations("Lavà festival"), ())

    def test_list_comma_ignores_decimal_comma(self) -> None:
        """A comma lists items, but a comma between digits is a decimal separator."""

        self.assertEqual(name_violations("Trộm cướp tại tiệm bánh, cây xăng"), (LIST_COMMA,))
        self.assertEqual(name_violations("Giá xăng tăng 2,5%"), ())

    def test_colon(self) -> None:
        """A colon splits a headline from its development."""

        self.assertEqual(name_violations("Mr Pips: đề nghị án chung thân"), (COLON,))

    def test_banned_prefixes(self) -> None:
        """Container and framing openers are rejected, matched on whole words and case-insensitively."""

        for name in ("Vụ rơi máy bay Learjet 60", "Các vụ án riêng lẻ", "Tin tức sức khỏe", "Tin bóng đá",
                     "Diễn biến giá vàng", "Không khí Halloween", "nghi vấn tấn công Binance"):
            with self.subTest(name=name):
                self.assertIn(BANNED_PREFIX, name_violations(name))
        self.assertEqual(name_violations("Vũ trụ Say Hi 2026"), ())
        self.assertEqual(name_violations("Tinh hoa ẩm thực Huế"), ())

    def test_several_rules_in_rule_order(self) -> None:
        """Violations are reported once each, in a fixed order."""

        self.assertEqual(name_violations("Các vụ tai nạn, hành hung và vụ việc: tổng hợp"),
                         (CONJUNCTION, LIST_COMMA, COLON, BANNED_PREFIX))


class NamingReportTest(unittest.TestCase):
    """Aggregates count names, not violations."""

    def test_counts_and_rate(self) -> None:
        """Blank names are skipped; a name breaking two rules counts once in the rate."""

        report = naming_report(["Giá vàng", "Các tin rời rạc, nhiều chủ đề", "", "Halloween và Giáng sinh"])
        self.assertEqual(report.total, 3)
        self.assertEqual(report.violating, 2)
        self.assertAlmostEqual(report.violation_rate, 2 / 3)
        self.assertEqual(report.per_rule, {CONJUNCTION: 1, LIST_COMMA: 1, COLON: 0, BANNED_PREFIX: 1})
        self.assertEqual([name for name, _ in report.examples], ["Các tin rời rạc, nhiều chủ đề", "Halloween và Giáng sinh"])

    def test_empty_rate_is_zero(self) -> None:
        """No names means no violations, not a division error."""

        self.assertEqual(naming_report([]).violation_rate, 0.0)


if __name__ == "__main__":
    unittest.main()
