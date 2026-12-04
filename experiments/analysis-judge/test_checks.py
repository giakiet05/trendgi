"""Tests of the deterministic analysis checks (plan v0.9 section 3.4 step 2)."""

from __future__ import annotations

import json
import tempfile
import unicodedata
import unittest
from pathlib import Path

from checks import check_output, main, mentions, normalize, summarize, syllables

REFERENCES = Path(__file__).resolve().parent.parent / "ground-truth" / "sets" / "trend-labels-20261127" / "references.json"

CARDS = {
    "ecco": {
        "must_mention": [
            {"name": "ECCO", "aliases": ["ecco"]},
            {"name": "công nhân", "aliases": ["công nhân", "người lao động"]},
        ],
    },
}


def trend(title: str, summary: str = "", label: str | None = "ecco", **lists: list[str]) -> dict[str, object]:
    """Build one trend record with default list sizes inside the prompt ranges."""

    output = {"title": title, "summary": summary, "key_events": ["a", "b", "c"], "entities": ["x"],
              "recommendations": ["r1", "r2"]}
    output.update(lists)
    return {"item_id": "t1", "kind": "trend", "label": label, "output": output}


class TextTests(unittest.TestCase):
    """Normalization, syllable counting and alias matching."""

    def test_normalize_folds_case_and_combining_marks(self) -> None:
        """Decomposed diacritics match their precomposed form."""

        decomposed = unicodedata.normalize("NFD", "Công Nhân")
        self.assertEqual(normalize(decomposed), "công nhân")

    def test_syllables_skip_punctuation_tokens(self) -> None:
        """A lone dash is not a syllable."""

        self.assertEqual(syllables("ECCO Việt Nam giải thể - hơn 1.600 công nhân"), 9)

    def test_mentions_is_case_insensitive(self) -> None:
        """Upper-case titles still match lower-case aliases."""

        self.assertTrue(mentions("NHÀ MÁY ECCO GIẢI THỂ", ["ecco"]))
        self.assertFalse(mentions("Nhà máy giày giải thể", ["ecco"]))


class CheckOutputTests(unittest.TestCase):
    """One analysis output against its card."""

    def test_title_without_primary_entity_fails(self) -> None:
        """The ECCO failure case: a generic labor headline without the company."""

        result = check_output(trend("Hơn 1.600 công nhân mất việc trước Tết ở TP.HCM", "Công nhân lo lắng."), CARDS)
        self.assertFalse(result.title_has_primary)
        self.assertEqual(result.missing_entities, ["ECCO"])

    def test_good_trend_passes(self) -> None:
        """Entity in title and summary, length and lists in range."""

        result = check_output(trend("ECCO Việt Nam giải thể nhà máy giày, hơn 1.600 công nhân mất việc",
                                    "ECCO đóng cửa, người lao động được trả lương."), CARDS)
        self.assertTrue(result.title_has_primary)
        self.assertEqual(result.missing_entities, [])
        self.assertTrue(result.title_length_ok)
        self.assertTrue(result.list_counts_ok)

    def test_entity_in_title_only_counts(self) -> None:
        """A development summary under a title naming ECCO does not miss ECCO."""

        result = check_output(trend("ECCO Việt Nam giải thể nhà máy giày, hơn 1.600 công nhân mất việc",
                                    "Ngày 03/11 có 12 doanh nghiệp đến tuyển người lao động."), CARDS)
        self.assertEqual(result.missing_entities, [])

    def test_short_title_fails_length(self) -> None:
        """A three-syllable title is below the target range."""

        self.assertFalse(check_output(trend("ECCO giải thể"), CARDS).title_length_ok)

    def test_list_out_of_range_fails(self) -> None:
        """Six key events exceed the prompt's three to five."""

        record = trend("ECCO Việt Nam giải thể nhà máy giày, hơn 1.600 công nhân mất việc",
                       key_events=["1", "2", "3", "4", "5", "6"])
        self.assertFalse(check_output(record, CARDS).list_counts_ok)

    def test_no_card_skips_entity_checks(self) -> None:
        """Noise outputs only get length and count checks."""

        result = check_output(trend("Chuyện linh tinh trên mạng xã hội trong tuần qua nhiều người bàn tán", label=None), CARDS)
        self.assertIsNone(result.title_has_primary)
        self.assertIsNone(result.missing_entities)

    def test_flagged_topic_skips_list_counts(self) -> None:
        """Flagged topics store empty lists on purpose."""

        record = {"item_id": "p1", "kind": "topic", "label": None, "flagged": True,
                  "output": {"name": "Tổng hợp tin tức", "summary": "", "key_points": [], "search_queries": []}}
        self.assertIsNone(check_output(record, CARDS).list_counts_ok)

    def test_reads_stored_output_of_replay_dump(self) -> None:
        """A dump record without `output` is checked on `stored_output`."""

        record = trend("ECCO giải thể")
        record["stored_output"] = record.pop("output")
        self.assertTrue(check_output(record, CARDS).title_has_primary)

    def test_card_label_overrides_label(self) -> None:
        """A container topic with `card_label` None gets no entity checks."""

        record = trend("Tin pháp luật và giao thông tổng hợp trong tuần qua ở nhiều tỉnh")
        record["card_label"] = None
        self.assertIsNone(check_output(record, CARDS).title_has_primary)

    def test_unknown_kind_raises(self) -> None:
        """A typo in `kind` is an error, not a silent skip."""

        with self.assertRaises(ValueError):
            check_output({"item_id": "x", "kind": "trends", "output": {"title": "a"}}, CARDS)

    def test_missing_title_field_raises(self) -> None:
        """A topic record without `name` is rejected."""

        with self.assertRaises(ValueError):
            check_output({"item_id": "x", "kind": "topic", "output": {"title": "a"}}, CARDS)


class SummaryTests(unittest.TestCase):
    """Aggregation leaves checks that did not apply out of the denominator."""

    def test_rates_ignore_not_applicable(self) -> None:
        """One carded and one uncarded trend: entity rate is over one output."""

        results = [check_output(trend("Hơn 1.600 công nhân mất việc trước Tết ở TP.HCM"), CARDS),
                   check_output(trend("Chuyện linh tinh trên mạng xã hội trong tuần qua nhiều người bàn tán", label=None), CARDS)]
        report = summarize(results)["trend"]
        self.assertEqual(report["outputs"], 2)
        self.assertEqual(report["title_has_primary"], {"pass": 0, "of": 1})
        self.assertEqual(report["title_length_ok"], {"pass": 2, "of": 2})


class ReferenceFileTests(unittest.TestCase):
    """The committed reference cards are well formed."""

    def test_cards_cover_all_trend_labels(self) -> None:
        """Every one of the 14 trend labels has a card with the required fields."""

        cards = json.loads(REFERENCES.read_text(encoding="utf-8"))["cards"]
        expectations = json.loads((REFERENCES.parent / "expectations.json").read_text(encoding="utf-8"))["trends"]
        self.assertEqual(set(cards), set(expectations))
        for label, card in cards.items():
            with self.subTest(label=label):
                self.assertTrue(card["canonical_title"])
                self.assertTrue(card["must_mention"] and all(entity["aliases"] for entity in card["must_mention"]))
                ids = [fact["id"] for fact in card["key_facts"]]
                self.assertEqual(len(ids), len(set(ids)))
                self.assertIn(card["scope"], {"EVENT", "GENERAL"})

    def test_canonical_titles_pass_their_own_checks(self) -> None:
        """A card's own headline must satisfy the title checks, or the card is inconsistent."""

        cards = json.loads(REFERENCES.read_text(encoding="utf-8"))["cards"]
        for label, card in cards.items():
            with self.subTest(label=label):
                result = check_output(trend(card["canonical_title"], label=label), cards)
                self.assertTrue(result.title_has_primary)
                self.assertTrue(result.title_length_ok, f"{result.title_syllables} syllables")


class CliTests(unittest.TestCase):
    """End to end through `main`."""

    def test_main_writes_report(self) -> None:
        """The CLI reads cards and outputs and writes a JSON report."""

        with tempfile.TemporaryDirectory() as tmp:
            outputs = Path(tmp) / "outputs.jsonl"
            outputs.write_text(json.dumps(trend("ECCO Việt Nam giải thể nhà máy giày, hơn 1.600 công nhân mất việc"),
                                          ensure_ascii=False) + "\n\n", encoding="utf-8")
            report = Path(tmp) / "report.json"
            self.assertEqual(main(["--references", str(REFERENCES), "--outputs", str(outputs), "--report", str(report)]), 0)
            data = json.loads(report.read_text(encoding="utf-8"))
            self.assertEqual(data["summary"]["trend"]["title_has_primary"], {"pass": 1, "of": 1})


if __name__ == "__main__":
    unittest.main()
