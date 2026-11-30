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


class ReductionTests(unittest.TestCase):
    """`reduction` switches between UMAP, PCA and the raw embeddings."""

    def test_pca_and_none(self) -> None:
        import numpy as np
        from trend_processor.processing.clustering import reduce
        from trend_processor.worker.schemas import ProcessingParameters

        rng = np.random.default_rng(1)
        embeddings = rng.normal(size=(40, 16)).astype(np.float32)
        embeddings /= np.linalg.norm(embeddings, axis=1, keepdims=True)
        base = {"max_item_age_hours": 72, "cluster_window_hours": 72, "trend_window_hours": 6, "baseline_windows": 1,
                "coverage_start": None, "min_cluster_size": 5, "min_samples": 2, "umap_neighbors": 5, "umap_components": 4,
                "seed": 42, "topic_match_threshold": 0.8, "score": {},
                "lifecycle": {"min_items_enough_data": 5, "min_channels_spread": 3, "change_ratio": 1.5, "stable_observations": 3,
                              "falling_windows_to_end": 2}, "detection": {"baseline_days": 1}}
        pca = reduce(embeddings, ProcessingParameters.model_validate({**base, "reduction": "pca"}))
        raw = reduce(embeddings, ProcessingParameters.model_validate({**base, "reduction": "none"}))
        self.assertEqual((pca.shape, raw.shape), ((40, 4), (40, 16)))


class BurstModeTests(unittest.TestCase):
    """The burst pass gives a small, recent, distinct group its own cluster (plan v0.8 3.4)."""

    def test_recent_outlier_group_becomes_a_cluster(self) -> None:
        import numpy as np
        from trend_processor.processing.clustering import burst_pass
        from trend_processor.worker.schemas import ProcessingParameters

        rng = np.random.default_rng(7)

        def group(center: int, count: int) -> np.ndarray:
            vectors = np.zeros((count, 8), dtype=np.float32)
            vectors[:, center] = 1
            vectors += rng.normal(0, 0.02, (count, 8)).astype(np.float32)
            return vectors / np.linalg.norm(vectors, axis=1, keepdims=True)

        main_a, main_b, burst, old = group(0, 120), group(1, 120), group(2, 20), group(3, 20)
        embeddings = np.vstack([main_a, main_b, burst, old])
        labels = np.array([0] * 120 + [1] * 120 + [-1] * 40)
        ages = np.array([100.0] * 240 + [5.0] * 20 + [150.0] * 20)
        params = ProcessingParameters.model_validate({
            "max_item_age_hours": 168, "cluster_window_hours": 168, "trend_window_hours": 6, "baseline_windows": 1,
            "coverage_start": None, "min_cluster_size": 100, "min_samples": 2, "umap_neighbors": 5, "umap_components": 4,
            "seed": 42, "topic_match_threshold": 0.8, "score": {},
            "lifecycle": {"min_items_enough_data": 5, "min_channels_spread": 3, "change_ratio": 1.5, "stable_observations": 3,
                          "falling_windows_to_end": 2},
            "burst_mode": "on", "burst_alpha": 0.01})
        result = burst_pass(labels, embeddings, embeddings, ages, params)
        self.assertEqual(set(result[240:260]), {2})
        self.assertEqual(set(result[260:]), {-1})
        self.assertTrue((result[:240] == labels[:240]).all())
