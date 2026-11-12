"""Verify notebook input handling and cache identity without downloading models."""

import json
import copy
import hashlib
from pathlib import Path
import tempfile
import unicodedata
import unittest


NOTEBOOK_PATH = Path(__file__).resolve().parents[1] / "bertopic.ipynb"


class NotebookTests(unittest.TestCase):
    """Exercise actual notebook helper cells with malformed files and repeated observations."""

    @classmethod
    def setUpClass(cls):
        """Load notebook helpers without executing training; propagate invalid notebook or Python errors."""
        cls.notebook = json.loads(NOTEBOOK_PATH.read_text(encoding="utf-8"))
        cls.helpers = {"Path": Path}
        for cell in cls.notebook["cells"]:
            if "input-helpers" in cell.get("metadata", {}).get("tags", []):
                exec(compile("".join(cell["source"]), str(NOTEBOOK_PATH), "exec"), cls.helpers)

    def test_all_code_cells_compile_and_outputs_are_empty(self):
        """Require unique cell IDs, valid Python, and a clean unexecuted deliverable."""
        cells = self.notebook["cells"]
        self.assertEqual(len(cells), len({cell["id"] for cell in cells}))
        for cell in cells:
            if cell["cell_type"] == "code":
                compile("".join(cell["source"]), str(NOTEBOOK_PATH), "exec")
                self.assertIsNone(cell["execution_count"])
                self.assertEqual(cell["outputs"], [])

    def test_kafka_jsonl_envelope(self):
        """Decode a Kafka UI value envelope while retaining Vietnamese payload fields."""
        event = {"source": "news", "external_id": "a", "content": {"title": "Giá vàng", "text": "Vàng tăng giá"}}
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "events.jsonl"
            path.write_text(json.dumps({"value": json.dumps(event, ensure_ascii=False)}, ensure_ascii=False), encoding="utf-8")
            self.assertEqual(self.helpers["read_records"](path), [event])

    def test_json_array_accepts_objects_and_text(self):
        """Accept external JSON datasets containing dictionary and string records."""
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "posts.json"
            path.write_text(json.dumps([{"text": "Xin chào"}, "Tiếng Việt"]), encoding="utf-8")
            self.assertEqual(self.helpers["read_records"](path), [{"text": "Xin chào"}, {"text": "Tiếng Việt"}])

    def test_csv_bom_and_custom_dotted_fields(self):
        """Read UTF-8 CSV headers and literal dotted text columns."""
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "posts.csv"
            path.write_text('id,content.text\n1,"Giá vàng tăng, thị trường biến động"\n', encoding="utf-8-sig")
            rows = self.helpers["read_records"](path)
            prepared, stats = self.helpers["prepare_records"](rows, fields=("content.text",), min_chars=1)
            self.assertEqual(prepared[0]["document"], "Giá vàng tăng, thị trường biến động")
            self.assertEqual(stats["documents"], 1)

    def test_malformed_jsonl_reports_exact_line(self):
        """Fail with a line number instead of silently skipping a corrupt Kafka export."""
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "broken.jsonl"
            path.write_text('\n{"text": "valid"}\nnot JSON\n', encoding="utf-8")
            with self.assertRaisesRegex(ValueError, r"broken.jsonl:3"):
                self.helpers["read_records"](path)

    def test_bad_csv_row_is_rejected(self):
        """Reject a CSV row with extra unquoted columns."""
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "broken.csv"
            path.write_text("text\nfirst,unexpected\n", encoding="utf-8")
            with self.assertRaisesRegex(ValueError, "more values"):
                self.helpers["read_records"](path)

    def test_snapshot_selection_uses_latest_time_not_file_order(self):
        """Retain one latest observation per item even when Kafka rows arrive out of timestamp order."""
        newer = {"source": "news", "external_id": "1", "collected_at": "2026-11-04T12:00:00Z", "text": "new text"}
        older = {**newer, "collected_at": "2026-11-04T10:00:00Z", "text": "old text"}
        prepared, stats = self.helpers["prepare_records"]([newer, older], min_chars=1)
        self.assertEqual(prepared[0]["document"], "new text")
        self.assertEqual(stats["repeated_items"], 1)
        self.assertEqual(prepared[0]["raw_record"], newer)

    def test_latest_empty_snapshot_is_not_replaced_with_old_content(self):
        """Avoid silently resurrecting old text when the selected latest observation has no text."""
        records = [
            {"source": "news", "external_id": "1", "text": "old text", "collected_at": "2026-11-03T00:00:00Z"},
            {"source": "news", "external_id": "1", "text": None, "collected_at": "2026-11-04T00:00:00Z"},
        ]
        prepared, stats = self.helpers["prepare_records"](records, min_chars=1)
        self.assertEqual(prepared, [])
        self.assertEqual(stats["empty_text"], 1)

    def test_event_replays_are_removed(self):
        """Count a replayed event once and expose the replay count."""
        event = {"event_id": "event-1", "text": "Repeated event"}
        prepared, stats = self.helpers["prepare_records"]([event, event], min_chars=1)
        self.assertEqual(len(prepared), 1)
        self.assertEqual(stats["duplicate_events"], 1)

    def test_item_identity_includes_source(self):
        """Keep source-specific IDs and independent posts with identical text by default."""
        records = [{"source": source, "external_id": "1", "text": "same text"} for source in ("news", "threads")]
        prepared, stats = self.helpers["prepare_records"](records, min_chars=1)
        self.assertEqual(len(prepared), 2)
        self.assertNotEqual(prepared[0]["record_id"], prepared[1]["record_id"])
        self.assertEqual(stats["repeated_items"], 0)

    def test_text_deduplication_is_opt_in_for_identified_items(self):
        """Permit explicit exact-text deduplication without merging all independent items implicitly."""
        records = [{"id": number, "text": "same text"} for number in range(3)]
        prepared, stats = self.helpers["prepare_records"](records, min_chars=1, deduplicate_text=True)
        self.assertEqual(len(prepared), 1)
        self.assertEqual(stats["duplicate_text"], 2)

    def test_missing_ids_use_normalized_text_identity(self):
        """Remove identical unidentified documents while preserving text semantics."""
        prepared, stats = self.helpers["prepare_records"]([{"text": "vàng  không tăng"}, {"text": "vàng không tăng"}], min_chars=1)
        self.assertEqual(prepared[0]["document"], "vàng không tăng")
        self.assertEqual(stats["repeated_items"], 1)

    def test_title_body_selection_does_not_duplicate_identical_fields(self):
        """Join distinct title/body values once and retain punctuation and negation."""
        select = self.helpers["document_text"]
        self.assertEqual(select({"content": {"title": "Không tăng!", "text": "Không tăng!"}}), "Không tăng!")
        self.assertEqual(select({"title": "Giá vàng", "text": "Không tăng!"}), "Giá vàng\nKhông tăng!")

    def test_invalid_text_and_timestamp_raise(self):
        """Reject wrong text types and corrupt observation dates with actionable errors."""
        with self.assertRaisesRegex(ValueError, "Record 0: Text field"):
            self.helpers["prepare_records"]([{"text": ["invalid"]}], min_chars=1)
        with self.assertRaisesRegex(ValueError, "invalid collected_at"):
            self.helpers["prepare_records"]([{"text": "valid", "collected_at": "bad date"}], min_chars=1)

    def test_empty_short_and_sampling_counts(self):
        """Expose filtered rows and use deterministic sampling instead of silent truncation."""
        records = [{"id": index, "text": text} for index, text in enumerate(["", "x", "valid A", "valid B", "valid C"])]
        first, stats = self.helpers["prepare_records"](records, min_chars=2, max_documents=2, seed=42)
        second, _ = self.helpers["prepare_records"](records, min_chars=2, max_documents=2, seed=42)
        self.assertEqual(first, second)
        self.assertEqual((stats["empty_text"], stats["short_text"], stats["sampled_out"], stats["documents"]), (1, 1, 1, 2))
        self.assertEqual(sum(value for key, value in stats.items() if key != "input_records"), stats["input_records"])

    def test_cache_key_tracks_order_content_and_encoder(self):
        """Invalidate a same-length embedding cache when text order/content or model settings change."""
        key = self.helpers["embedding_cache_key"]
        settings = {"model": "a", "revision": "r1", "normalize": True}
        original = key(["first", "second"], settings)
        self.assertEqual(original, key(["first", "second"], dict(reversed(list(settings.items())))))
        self.assertNotEqual(original, key(["second", "first"], settings))
        self.assertNotEqual(original, key(["first", "changed"], settings))
        self.assertNotEqual(original, key(["first", "second"], {**settings, "revision": "r2"}))

    def test_jsonl_export_preserves_unicode_nulls_and_nested_metadata(self):
        """Round-trip source metadata and null metrics without converting missing values to zero."""
        record = {"text": "Không tăng", "metrics": {"views": None}, "source": "news"}
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "export.jsonl"
            self.helpers["write_jsonl"](path, [record])
            self.assertIn("Không tăng", path.read_text(encoding="utf-8"))
            self.assertEqual(self.helpers["read_records"](path), [record])
            with self.assertRaises(ValueError):
                self.helpers["write_jsonl"](path, [{"score": float("nan")}])

    def test_invalid_configuration_is_rejected(self):
        """Reject ambiguous text-field configuration and invalid sampling limits."""
        for settings in ({"fields": "text"}, {"fields": ()}, {"min_chars": 0}, {"max_documents": 0}):
            with self.subTest(settings=settings), self.assertRaises(ValueError):
                self.helpers["prepare_records"]([], **settings)

    def test_unicode_paragraphs_negation_and_emoji_are_preserved(self):
        """Normalize decomposed Vietnamese/spacing without losing paragraphs, negation, or joined emoji."""
        text = unicodedata.normalize("NFD", "Không tăng!  👩‍💻\r\n\r\nGiá vàng\tgiảm\x00.")
        result = self.helpers["normalize_text"](text)
        self.assertEqual(result, "Không tăng! 👩‍💻\n\nGiá vàng giảm .")

    def test_plain_text_is_not_guessed_to_be_html(self):
        """Preserve literal markup/comparisons/entities unless a field is explicitly declared HTML."""
        record = {"text": "<b>Không tăng</b> &amp; tuổi <18"}
        self.assertEqual(self.helpers["document_text"](record), record["text"])

    def test_declared_html_decodes_entities_and_preserves_blocks(self):
        """Parse explicitly configured HTML while suppressing script/style contents."""
        record = {"content": {"title": None, "text": '<p>Giá&nbsp;vàng</p><script>ignored()</script><style>.x{}</style><p>Không tăng!</p>'}}
        result = self.helpers["document_text"](record, html_fields=("content.text",))
        self.assertEqual(result, "Giá vàng\n\nKhông tăng!")

    def test_short_text_and_low_or_missing_metrics_are_retained(self):
        """Keep short nonempty posts regardless of popularity and preserve null/zero distinctions."""
        records = [{"id": 1, "text": "Căng 😱", "metrics": {"views": 0}},
                   {"id": 2, "text": "Vàng!", "metrics": {"views": None}}]
        prepared, stats = self.helpers["prepare_records"](records)
        self.assertEqual(len(prepared), 2)
        self.assertEqual(stats["short_text"], 0)
        report, _ = self.helpers["preprocessing_report"](records, prepared, stats)
        self.assertEqual(report["by_source"]["file"]["short_documents"], 2)
        self.assertIsNone(prepared[1]["raw_record"]["metrics"]["views"])

    def test_observation_history_and_raw_records_are_unchanged(self):
        """Retain each non-replayed observation and nested media without mutating input."""
        older = {"source": "tiktok", "external_id": "1", "event_id": "a", "text": "Bản cũ",
                 "collected_at": "2026-11-03T00:00:00Z", "content_media": [{"storage": {"object_key": "a.jpg"}}]}
        newer = {**older, "event_id": "b", "text": "Bản mới", "collected_at": "2026-11-04T00:00:00Z"}
        records = [newer, older, older]
        original = copy.deepcopy(records)
        prepared, stats = self.helpers["prepare_records"](records)
        self.assertEqual(records, original)
        self.assertEqual(prepared[0]["raw_record"], newer)
        self.assertEqual(prepared[0]["observations"], [newer, older])
        self.assertEqual((stats["duplicate_events"], stats["repeated_items"]), (1, 1))

    def test_hashtags_are_added_once_without_guessing_new_labels(self):
        """Append observed missing tags, avoiding hashtags already present and respecting explicit field selection."""
        record = {"content": {"title": None, "text": "Giá vàng #Vang", "tags": ["Vang", "#bitcoin", "bitcoin"]}}
        self.assertEqual(self.helpers["document_text"](record), "Giá vàng #Vang\n#bitcoin")
        self.assertEqual(self.helpers["document_text"](record, fields=("content.text",)), "Giá vàng #Vang")

    def test_advertising_and_urls_remain_in_document(self):
        """Keep promotional text and links because semantic boilerplate removal was explicitly excluded."""
        text = "Giá vàng giảm.\nĐĂNG KÝ KÊNH!\nLiên hệ: https://example.com"
        self.assertEqual(self.helpers["document_text"]({"text": text}), text)

    def test_empty_caption_with_media_is_counted_without_losing_raw(self):
        """Exclude empty text from embedding while leaving original archived-image metadata untouched."""
        records = [{"source": "threads", "external_id": "1", "content": {"text": None, "title": None, "media": [{"role": "image"}]}}]
        before = copy.deepcopy(records)
        prepared, stats = self.helpers["prepare_records"](records)
        self.assertEqual((prepared, stats["empty_text"]), ([], 1))
        self.assertEqual(records, before)

    def test_identical_posts_are_reported_and_kept_separate(self):
        """Report exact-text duplication for diagnostics without deleting independent publications or adding flags."""
        records = [{"id": index, "source": "threads", "text": "Cùng nội dung"} for index in range(3)]
        prepared, stats = self.helpers["prepare_records"](records)
        report, examples = self.helpers["preprocessing_report"](records, prepared, stats)
        self.assertEqual(len(prepared), 3)
        self.assertEqual(report["by_source"]["threads"]["identical_text_extra_items"], 2)
        self.assertEqual(len(examples), 3)
        self.assertNotIn("quality_flags", prepared[0])

    def test_raw_contract_identity_and_times_are_validated(self):
        """Reject bad core raw fields but allow null metrics and a future nonempty source name."""
        raw = {"schema_version": 2, "source": "future-source", "event_id": "a", "external_id": "b", "url": "https://example.com",
               "content_type": "post", "collected_at": "2026-11-04T00:00:00Z", "published_at": None,
               "content": {"title": None, "text": "Không tăng!", "tags": None}, "metrics": None}
        self.assertEqual(len(self.helpers["prepare_records"]([raw])[0]), 1)
        for changed in ({"schema_version": 1}, {"event_id": ""}, {"external_id": 42},
                        {"collected_at": "2026-11-04"}, {"published_at": "bad"}, {"metrics": []},
                        {"content": {"title": None, "text": "ok", "tags": [3]}}):
            with self.subTest(changed=changed), self.assertRaisesRegex(ValueError, "Record 0"):
                self.helpers["prepare_records"]([{**raw, **changed}])

    def test_stratified_sample_is_reproducible_balanced_and_non_destructive(self):
        """Sample all sources deterministically and preserve source objects and original input bytes."""
        with tempfile.TemporaryDirectory() as directory:
            directory = Path(directory)
            source = directory / "raw.jsonl"
            records = [{"source": name, "id": index, "text": "Nội dung", "metrics": None}
                       for name in ("threads", "tiktok", "youtube", "news") for index in range(20)]
            self.helpers["write_jsonl"](source, records)
            original = source.read_bytes()
            first, second = directory / "first.jsonl", directory / "second.jsonl"
            manifest = self.helpers["create_stratified_sample"](source, first, per_source=5)
            self.helpers["create_stratified_sample"](source, second, per_source=5)
            self.assertEqual(first.read_bytes(), second.read_bytes())
            self.assertEqual(source.read_bytes(), original)
            self.assertEqual(manifest["sample_by_source"], {name: 5 for name in ("threads", "tiktok", "youtube", "news")})
            self.assertEqual(manifest["input_sha256"], hashlib.sha256(original).hexdigest())
            sample = self.helpers["read_records"](first)
            self.assertTrue(all(record in records for record in sample))
            self.assertNotEqual([row["id"] for row in sample[:5]], list(range(5)))
            with self.assertRaises(FileExistsError):
                self.helpers["create_stratified_sample"](source, first, per_source=5)

    def test_sample_keeps_all_records_when_source_is_smaller_than_quota(self):
        """Retain a small source intact instead of oversampling or fabricating records."""
        with tempfile.TemporaryDirectory() as directory:
            source, target = Path(directory) / "raw.jsonl", Path(directory) / "sample.jsonl"
            self.helpers["write_jsonl"](source, [{"source": "news", "text": "a"}])
            manifest = self.helpers["create_stratified_sample"](source, target, per_source=5)
            self.assertEqual(manifest["sample_records"], 1)

    def test_sample_reports_malformed_source_and_line(self):
        """Reject corrupt sample input with line context instead of silently distorting source coverage."""
        with tempfile.TemporaryDirectory() as directory:
            source, target = Path(directory) / "raw.jsonl", Path(directory) / "sample.jsonl"
            source.write_text('{"source":"news"}\n{"text":"missing source"}\n', encoding="utf-8")
            with self.assertRaisesRegex(ValueError, r"raw.jsonl:2"):
                self.helpers["create_stratified_sample"](source, target)


    def _fake_remote(self, wrong_rows=False):
        """Return a fake remote encode callable producing .npy bytes, plus the list of received chunk sizes."""
        import io

        import numpy as np

        calls = []

        def encode(chunk):
            calls.append(len(chunk))
            rows = chunk[:-1] if wrong_rows else chunk
            buffer = io.BytesIO()
            np.save(buffer, np.array([[float(len(text))] * 3 for text in rows], dtype=np.float32), allow_pickle=False)
            return buffer.getvalue()

        return encode, calls

    def test_encode_in_chunks_preserves_order(self):
        """Remote chunks are requested in order and rows are reassembled in document order as float32."""
        import numpy as np

        encode, calls = self._fake_remote()
        matrix = self.helpers["encode_in_chunks"](encode, ["a", "bb", "ccc", "dddd", "eeeee"], 2)
        self.assertEqual(calls, [2, 2, 1])
        self.assertEqual(matrix.dtype, np.float32)
        self.assertEqual(matrix[:, 0].tolist(), [1.0, 2.0, 3.0, 4.0, 5.0])

    def test_encode_in_chunks_rejects_wrong_row_count(self):
        """A remote returning too few rows is rejected."""
        encode, _ = self._fake_remote(wrong_rows=True)
        with self.assertRaises(ValueError):
            self.helpers["encode_in_chunks"](encode, ["a", "b"], 2)

    def test_encode_in_chunks_rejects_invalid_arguments(self):
        """Empty input and non-positive chunk size are rejected."""
        encode, _ = self._fake_remote()
        with self.assertRaises(ValueError):
            self.helpers["encode_in_chunks"](encode, [], 2)
        with self.assertRaises(ValueError):
            self.helpers["encode_in_chunks"](encode, ["a"], 0)


if __name__ == "__main__":
    unittest.main()
