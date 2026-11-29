"""Unit tests for trend labeling taxonomy, export helpers, batch validation, QA, and blind review."""

from __future__ import annotations

import csv
import json
import tempfile
import unittest
from pathlib import Path

from export_corpus import build_batch_plan, resolve_observation_fields
from qa_trend_labels import (
    BLIND_REVIEW_COLUMNS,
    assemble_final_labels,
    compute_daily_curves,
    compute_regex_mismatches,
    compute_stability_metrics,
    load_batch_predictions_from_dirs,
    select_blind_review_sample,
    select_stability_sample_ids,
    write_blind_review_files,
)
from trend_taxonomy import (
    ALL_LABELS,
    TREND_LABELS,
    compile_regex_rules,
    extract_section_2_verbatim,
    format_document_for_llm,
    is_in_backtest_window,
    match_regex_rules,
    reconcile_batch,
    sorted_ids_sha256,
    validate_label_item,
)


class RegexAndFormattingTest(unittest.TestCase):
    """Regex cross-check patterns and LLM document formatting."""

    def test_all_14_regex_rules_match_expected_inputs(self) -> None:
        compiled = compile_regex_rules()
        self.assertEqual(set(compiled.keys()), set(TREND_LABELS))
        samples = {
            "organ_donation": "Dự thảo luật cho người dưới 18 tuổi hiến mô, tạng",
            "iphone_duo": "Mở hộp iPhone Duo màn hình gập mới",
            "bigbang": "Pass vé concert Big Bang ở Mỹ Đình, có G-Dragon",
            "california_fitness": "Hội viên lo lắng khi CFYC đóng cửa nhiều cơ sở",
            "halloween": "Phố Bùi Viện đông nghịt đêm Halloween",
            "olympia": "Chung kết Đường lên đỉnh Olympia 2026",
            "a2_prison_escape": "Truy bắt phạm nhân trốn trại giam A2 ở Khánh Hòa",
            "us_midterms": "Cử tri Mỹ đi bỏ phiếu bầu cử giữa kỳ",
            "laos_na_visit": "Chủ tịch Quốc hội Lào thăm chính thức Việt Nam",
            "shark_binh_trial": "Phiên tòa xét xử Shark Bình và Mr. Pips",
            "quan_nha_haha": "Tập mới Quán Nhà Haha gây sốt",
            "ecco": "Nhà máy ECCO Việt Nam thông báo giải thể",
            "binance_hack": "Sàn Binance bị hack 6,3 tỷ USD",
            "france_unrest": "Biểu tình lớn tiếp tục bùng phát tại thủ đô Paris",
        }
        for expected_label, text in samples.items():
            hits = match_regex_rules({"text": text}, compiled)
            self.assertIn(expected_label, hits, msg=f"failed to match {expected_label}")

    def test_ecco_word_boundary(self) -> None:
        compiled = compile_regex_rules()
        self.assertEqual(match_regex_rules({"text": "Recco và Decco không phải"}, compiled), [])
        self.assertEqual(match_regex_rules({"text": "Công ty ECCO ngừng hoạt động"}, compiled), ["ecco"])

    def test_format_document_caps_and_null_date(self) -> None:
        doc = {
            "content_item_id": "item-1",
            "source": "news",
            "channel": "news:vnexpress",
            "published_at": None,
            "collected_at": "2026-11-03T14:44:02Z",
            "title": "A" * 600,
            "text": "B" * 2500,
            "transcript": "C" * 2000,
            "tags": ["tag1", "tag2"],
        }
        rendered = format_document_for_llm(doc, index=1)
        self.assertIn("[1] content_item_id: item-1", rendered)
        self.assertIn("unknown (collected 2026-11-03 VN)", rendered)
        self.assertIn("tags: tag1, tag2", rendered)
        for line in rendered.splitlines():
            if line.startswith("text: "):
                self.assertLessEqual(len(line) - len("text: "), 2000)
            if line.startswith("transcript: "):
                self.assertLessEqual(len(line) - len("transcript: "), 1500)

    def test_backtest_window_boundaries(self) -> None:
        self.assertTrue(is_in_backtest_window("2026-10-13T17:00:00Z"))
        self.assertTrue(is_in_backtest_window("2026-11-04T05:00:00Z"))
        self.assertFalse(is_in_backtest_window("2026-10-13T16:59:59Z"))
        self.assertFalse(is_in_backtest_window("2026-11-04T05:00:01Z"))
        self.assertFalse(is_in_backtest_window(None))

    def test_extract_section_2_verbatim(self) -> None:
        brief = Path(__file__).resolve().parent / "trend-labels-brief.md"
        section_2 = extract_section_2_verbatim(brief.read_text(encoding="utf-8"))
        self.assertTrue(section_2.startswith("## 2. Bộ nhãn"))
        self.assertIn("`organ_donation`", section_2)
        self.assertIn("Bài nằm ngoài mốc thời gian vẫn gán bình thường.", section_2)
        self.assertNotIn("## 3. Dữ liệu", section_2)
        self.assertNotIn("## 6. Ngoài phạm vi", section_2)


class ExportHelpersTest(unittest.TestCase):
    """Observation resolution and backtest-first batch scheduling."""

    def test_resolve_observation_fields_priority_and_transcript_status(self) -> None:
        doc = {
            "content_item_id": "item-1",
            "observation_id": "obs-main",
            "text_parts": [
                {"part": "title", "observation_id": "obs-main"},
                {"part": "transcript", "observation_id": "obs-tr"},
            ],
        }
        observations = {
            "obs-main": {
                "content": {
                    "title": "Main Title",
                    "text": "Main Text",
                    "tags": ["t1"],
                    "transcript": {"status": "FAILED", "text": "ignore me"},
                }
            },
            "obs-tr": {
                "content": {
                    "transcript": {"status": "SUCCESS", "text": "Good transcript"},
                }
            },
        }
        resolved = resolve_observation_fields(doc, observations, {"item-1": "obs-main"})
        self.assertEqual(resolved["title"], "Main Title")
        self.assertEqual(resolved["text"], "Main Text")
        self.assertEqual(resolved["transcript"], "Good transcript")
        self.assertEqual(resolved["tags"], ["t1"])

        observations["obs-tr"]["content"]["transcript"]["status"] = "EMPTY"
        resolved_no_tr = resolve_observation_fields(doc, observations, {"item-1": "obs-main"})
        self.assertIsNone(resolved_no_tr["transcript"])

    def test_build_batch_plan_backtest_first(self) -> None:
        docs = [
            {"content_item_id": "a", "in_backtest_window": False},
            {"content_item_id": "b", "in_backtest_window": True},
            {"content_item_id": "c", "in_backtest_window": True},
            {"content_item_id": "d", "in_backtest_window": True},
            {"content_item_id": "e", "in_backtest_window": False},
        ]
        plan = build_batch_plan(docs, batch_size=2)
        self.assertEqual([b["tier"] for b in plan], ["backtest", "backtest", "outside"])
        self.assertEqual(plan[0]["content_item_ids"], ["b", "c"])
        self.assertEqual(plan[1]["content_item_ids"], ["d"])
        self.assertEqual(plan[2]["content_item_ids"], ["a", "e"])


class ValidationAndQATest(unittest.TestCase):
    """Schema validation, batch reconciliation, QA metrics, and blind review export."""

    def test_validate_and_reconcile_batch(self) -> None:
        valid_item, err = validate_label_item(
            {"content_item_id": "id1", "label": "bigbang", "unsure": False, "reason": "Concert post."}
        )
        self.assertIsNone(err)
        self.assertEqual(valid_item["label"], "bigbang")

        _, err_bad = validate_label_item(
            {"content_item_id": "id1", "label": "unknown_trend", "unsure": False, "reason": "x"}
        )
        self.assertIsNotNone(err_bad)

        expected = ["id1", "id2", "id3", "id4"]
        raw = [
            {"content_item_id": "id1", "label": "ecco", "unsure": False, "reason": "ECCO closure."},
            {"content_item_id": "id2", "label": "bad_label", "unsure": False, "reason": "Invalid."},
            {"content_item_id": "id3", "label": "noise", "unsure": False, "reason": "First."},
            {"content_item_id": "id3", "label": "bigbang", "unsure": False, "reason": "Conflict."},
            {"content_item_id": "id999", "label": "noise", "unsure": False, "reason": "Unknown ID."},
        ]
        valid, missing, warnings = reconcile_batch(expected, raw)
        self.assertEqual(list(valid.keys()), ["id1"])
        self.assertEqual(missing, ["id2", "id3", "id4"])
        self.assertGreaterEqual(len(warnings), 3)

    def test_mismatches_daily_curves_and_corrections(self) -> None:
        texts = [
            {"content_item_id": "1", "source": "news", "published_at": "2026-11-02T18:00:00Z"},
            {"content_item_id": "2", "source": "threads", "published_at": "2026-11-03T10:00:00Z"},
            {"content_item_id": "3", "source": "tiktok", "published_at": None},
        ]
        preds = {
            "1": {"content_item_id": "1", "label": "ecco", "unsure": False, "reason": "ECCO layoff."},
            "2": {"content_item_id": "2", "label": "noise", "unsure": False, "reason": "Generic."},
            "3": {"content_item_id": "3", "label": "bigbang", "unsure": False, "reason": "Ticket pass."},
        }
        corrections = {
            "2": {"content_item_id": "2", "label": "ecco", "unsure": False, "reason": "Actually ECCO."}
        }
        final = assemble_final_labels(texts, preds, corrections, annotator="test-model")
        self.assertEqual([r["corrected"] for r in final], [False, True, False])
        self.assertEqual(final[1]["label"], "ecco")

        regex_hits = {"1": ["ecco"], "2": [], "3": ["ecco"]}
        summary, ro, lo = compute_regex_mismatches(final, regex_hits)
        self.assertEqual(summary["ecco"], {"both": 1, "regex_only": 1, "llm_only": 1})
        self.assertEqual(ro["ecco"], ["3"])
        self.assertEqual(lo["ecco"], ["2"])
        self.assertEqual(summary["bigbang"], {"both": 0, "regex_only": 0, "llm_only": 1})

        # 2026-11-02T18:00:00Z is 2026-11-03 01:00 in UTC+7.
        curves = compute_daily_curves(final)
        self.assertEqual(curves["ecco"], {"2026-11-03": 2})
        self.assertEqual(curves["bigbang"], {"unknown": 1})

    def test_stability_sample_and_metrics(self) -> None:
        ids = [f"item-{i:04d}" for i in range(1000)]
        s1 = select_stability_sample_ids(ids, fraction=0.02, seed=20261127)
        s2 = select_stability_sample_ids(list(reversed(ids)), fraction=0.02, seed=20261127)
        self.assertEqual(len(s1), 20)
        self.assertEqual(s1, s2)

        first = {
            "a": {"label": "bigbang", "unsure": False},
            "b": {"label": "noise", "unsure": False},
            "c": {"label": "ecco", "unsure": True},
            "d": {"label": "noise", "unsure": False},
        }
        second = {
            "a": {"label": "bigbang", "unsure": False},
            "b": {"label": "noise", "unsure": False},
            "c": {"label": "noise", "unsure": False},
            "d": {"label": "noise", "unsure": False},
        }
        metrics = compute_stability_metrics(first, second)
        self.assertEqual(metrics["count"], 4)
        self.assertEqual(metrics["exact_matches"], 3)
        self.assertAlmostEqual(metrics["agreement_rate"], 0.75)
        self.assertEqual(metrics["unsure_flip_count"], 1)

    def test_blind_review_has_no_llm_leakage(self) -> None:
        labels = []
        texts_by_id = {}
        regex_hits = {}
        idx = 0
        for trend in TREND_LABELS:
            for k in range(20):
                item_id = f"id-{idx:04d}"
                idx += 1
                labels.append(
                    {
                        "content_item_id": item_id,
                        "label": trend,
                        "unsure": k == 0,
                        "reason": f"Reason for {trend}",
                        "source": "news",
                        "published_at": "2026-11-01T00:00:00Z",
                        "corrected": False,
                    }
                )
                texts_by_id[item_id] = {
                    "content_item_id": item_id,
                    "source": "news",
                    "channel": "news:a",
                    "published_at": "2026-11-01T00:00:00Z",
                    "title": f"Title {idx}",
                    "text": f"Body {idx}",
                    "transcript": None,
                    "tags": ["tag"],
                }
                regex_hits[item_id] = [] if k < 3 else [trend]
        for k in range(200):
            item_id = f"noise-{k:04d}"
            labels.append(
                {
                    "content_item_id": item_id,
                    "label": "noise",
                    "unsure": k < 5,
                    "reason": "Unrelated post.",
                    "source": "threads",
                    "published_at": "2026-11-02T00:00:00Z",
                    "corrected": False,
                }
            )
            texts_by_id[item_id] = {
                "content_item_id": item_id,
                "source": "threads",
                "channel": "threads:u",
                "published_at": "2026-11-02T00:00:00Z",
                "title": None,
                "text": f"Noise body {k}",
                "transcript": None,
                "tags": [],
            }
            regex_hits[item_id] = ["bigbang"] if k < 20 else []

        sample = select_blind_review_sample(labels, regex_hits, total_target=300, per_trend_quota=15, seed=20261127)
        self.assertEqual(len(sample), 300)
        self.assertEqual(len({s["content_item_id"] for s in sample}), 300)

        labels_by_id = {row["content_item_id"]: row for row in labels}
        with tempfile.TemporaryDirectory() as tmp:
            tmp_path = Path(tmp)
            write_blind_review_files(tmp_path, sample, texts_by_id, labels_by_id, regex_hits)
            with (tmp_path / "review.csv").open("r", encoding="utf-8") as handle:
                reader = csv.DictReader(handle)
                self.assertEqual(tuple(reader.fieldnames or ()), BLIND_REVIEW_COLUMNS)
                for forbidden in ("label", "llm_label", "unsure", "llm_unsure", "reason", "llm_reason", "regex_matches"):
                    self.assertNotIn(forbidden, reader.fieldnames or ())
                rows = list(reader)
                self.assertEqual(len(rows), 300)
                self.assertTrue(all(r["reviewer_label"] == "" for r in rows))
            with (tmp_path / "review-key.csv").open("r", encoding="utf-8") as handle:
                key_rows = list(csv.DictReader(handle))
                self.assertEqual(len(key_rows), 300)

    def test_sorted_ids_sha256_order_invariant(self) -> None:
        self.assertEqual(sorted_ids_sha256(["b", "a", "c"]), sorted_ids_sha256(["c", "b", "a"]))
        self.assertEqual(len(ALL_LABELS), 15)



class MergeBatchDirsTests(unittest.TestCase):
    """Merging checkpoints from several directories."""

    def _write(self, directory: Path, name: str, ids: list[str]) -> None:
        directory.mkdir(parents=True, exist_ok=True)
        items = [{"content_item_id": i, "label": "noise", "unsure": False, "reason": "r"} for i in ids]
        (directory / name).write_text(json.dumps({"items": items}), encoding="utf-8")

    def test_merges_disjoint_dirs(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            first, second = Path(tmp) / "a", Path(tmp) / "b"
            self._write(first, "batch_0000.json", ["x", "y"])
            self._write(second, "batch_0001.json", ["z"])
            merged = load_batch_predictions_from_dirs([first, second])
            self.assertEqual(set(merged), {"x", "y", "z"})

    def test_rejects_overlap_and_missing_dir(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            first, second = Path(tmp) / "a", Path(tmp) / "b"
            self._write(first, "batch_0000.json", ["x"])
            self._write(second, "batch_0000.json", ["x"])
            with self.assertRaisesRegex(ValueError, "already loaded"):
                load_batch_predictions_from_dirs([first, second])
            with self.assertRaisesRegex(ValueError, "not found"):
                load_batch_predictions_from_dirs([Path(tmp) / "nope"])


if __name__ == "__main__":
    unittest.main()
