"""Unit tests for cleaned parts and compose recipes (plan v0.8 section 3.19, ADR-0035)."""

from __future__ import annotations

import unittest

from trend_contracts.compose_recipes import load_recipes, parse_recipes
from trend_processor.preprocessing.compose import (
    CleanParts,
    clean_parts,
    compose_parts,
    compose_text,
    options_for,
)

LONG = " ".join(f"từ{index}" for index in range(600))
CASES = [
    {"title": "Giá vàng tăng", "body": "Giá vàng hôm nay tăng mạnh #vang #tintuc", "tags": ["vang", "#giavang", "tintuc", ""], "source": "tiktok"},
    {"title": "Giá vàng", "body": "Giá vàng\nĐăng ký kênh: https://youtube.com/@x\nHotline 0912 345 678\nNội dung chính về giá vàng hôm nay",
     "tags": ["Vang"], "source": "youtube", "transcript": "[Âm nhạc]\nxin chào\nxin chào\n" + LONG},
    {"title": None, "body": "Giá vàng", "tags": [], "source": "threads", "transcript": "Giá vàng", "ocr": "GIÁ VÀNG HÔM NAY\nhotline 0983"},
    {"title": "Tiêu đề", "body": LONG, "tags": ["a" * 300], "source": "youtube", "transcript": LONG + " lời", "ocr": LONG},
    {"title": "#fyp #xuhuong", "body": "", "tags": ["fyp", "bigbang"], "source": "tiktok"},
]


def legacy(case: dict) -> str:
    """Compose a case with the v3 `compose_text`."""

    return compose_text(title=case.get("title"), body=case.get("body"), tags=case.get("tags"), observation_id="o",
                        transcript=case.get("transcript"), transcript_observation_id="t" if case.get("transcript") else None,
                        drop_hashtags=frozenset({"fyp", "xuhuong"}), source=case["source"], options=options_for("v3"), ocr=case.get("ocr")).text


def parts_of(case: dict) -> CleanParts:
    """Clean a case into parts and round-trip them through the stored shape."""

    parts = clean_parts(title=case.get("title"), body=case.get("body"), tags=case.get("tags"), observation_id="o",
                        transcript=case.get("transcript"), transcript_observation_id="t" if case.get("transcript") else None,
                        drop_hashtags=frozenset({"fyp", "xuhuong"}), source=case["source"], ocr=case.get("ocr"))
    return CleanParts.from_document(parts.to_document())


class RecipeCatalogueTests(unittest.TestCase):
    """The shipped catalogue and its validation."""

    def test_default_and_gated_recipes(self) -> None:
        recipes = load_recipes()
        self.assertEqual(recipes.default, "v3")
        self.assertEqual(recipes.get(None).total_chars, 1450)
        self.assertEqual(recipes.get("v3-gated-p95").gate.tau, 0.947)
        self.assertNotIn("transcript", recipes.get("v3-notx").parts)
        with self.assertRaises(KeyError):
            recipes.get("nope")

    def test_invalid_recipes_are_rejected(self) -> None:
        for raw in ({"parts": ["title", "body"]}, {"parts": ["title"], "part_chars": {"text": 5}},
                    {"parts": ["title"], "gate": {"parts": ["title"], "tau": 0.9}}):
            with self.assertRaises(ValueError):
                parse_recipes({"default": "x", "recipes": {"x": raw}})
        with self.assertRaises(ValueError):
            parse_recipes({"default": "missing", "recipes": {"x": {"parts": ["title"]}}})


class ComposePartsTests(unittest.TestCase):
    """The default recipe reproduces document v3; other recipes only choose and cut."""

    def test_default_recipe_matches_document_v3(self) -> None:
        recipe = load_recipes().get("v3")
        for case in CASES:
            with self.subTest(case=case.get("title")):
                composed = compose_parts(parts_of(case), recipe.parts, recipe.part_chars, recipe.total_chars)
                self.assertEqual(composed.text, legacy(case))

    def test_recipe_without_transcript_and_gate_skip(self) -> None:
        notx = load_recipes().get("v3-notx")
        case = CASES[1]
        without = compose_parts(parts_of(case), notx.parts, notx.part_chars, notx.total_chars).text
        self.assertNotIn("xin chào", without)
        self.assertEqual(without, compose_text(title=case["title"], body=case["body"], tags=case["tags"], observation_id="o",
                                               transcript=case["transcript"], source="youtube",
                                               options=options_for("v3-notx")).text)
        v3 = load_recipes().get("v3")
        skipped = compose_parts(parts_of(case), v3.parts, v3.part_chars, v3.total_chars, frozenset({"transcript"})).text
        self.assertEqual(skipped, without)

    def test_parts_keep_provenance_and_removals(self) -> None:
        parts = parts_of(CASES[1])
        self.assertEqual((parts.sources["transcript"], parts.sources["title"]), ("t", "o"))
        stored = clean_parts(title="#fyp Tin", body=None, tags=["fyp"], observation_id="o", drop_hashtags=frozenset({"fyp"}), source="tiktok")
        self.assertIn("fyp", stored.removed_hashtags)
        self.assertEqual(stored.hashtags, ())


if __name__ == "__main__":
    unittest.main()
