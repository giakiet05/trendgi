"""Verify the fixed-region comparison without downloading or loading recognition models."""

import hashlib
import io
import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

from compare_vietocr import crop_region, edit_distance, evaluate, execute, normalize_for_cer
from prepare_vietocr import download_file, prepare


class FakeRecognizer:
    """Return controlled Vietnamese text and record model calls for cache/error tests."""

    def __init__(self, fail=False):
        """Store the simulated failure mode and reset the observed call count."""
        self.fail = fail
        self.calls = 0

    def predict(self, image, return_prob=True):
        """Return a fixed line/score or raise a controlled error; never access the network."""
        self.calls += 1
        if self.fail:
            raise RuntimeError("Controlled line recognition failure")
        return "Thủ đô < đẹp", 0.9


class VietOCRTests(unittest.TestCase):
    """Check geometry, accent-sensitive evaluation, cache reuse and source preservation."""

    def fixture(self, root, count=1, empty=False):
        """Create verified synthetic images and frozen Paddle results for integration tests."""
        from PIL import Image

        (root / "images").mkdir()
        rows = []
        for index in range(count):
            path = root / f"images/{index}.png"
            Image.new("RGB", (20, 10), color=(index, 200, 100)).save(path)
            regions = [] if empty else [{"text": "Thu do", "score": 0.7, "polygon": [[1, 1], [19, 1], [19, 9], [1, 9]]}]
            rows.append({"source": "tiktok", "external_id": str(index), "image_path": f"images/{index}.png",
                         "width": 20, "height": 10, "status": "no_text_detected" if empty else "success",
                         "storage": {"sha256": hashlib.sha256(path.read_bytes()).hexdigest()},
                         "regions": regions, "caption": "<script>unsafe</script>"})
        baseline = root / "baseline.jsonl"
        baseline.write_text("\n".join(json.dumps(row) for row in rows))
        sample = root / "sample.json"
        sample.write_text("{}")
        return baseline, sample

    def test_rectification_preserves_rgb_and_rotates_tall_crops(self):
        """Maintain source color and expected crop dimensions for horizontal and vertical quadrilaterals."""
        from PIL import Image

        image = Image.new("RGB", (20, 20), (80, 100, 120))
        crop = crop_region(image, [[1, 1], [19, 1], [19, 9], [1, 9]])
        self.assertEqual(crop.size, (18, 8))
        self.assertEqual(crop.getpixel((5, 5)), (80, 100, 120))
        self.assertEqual(crop_region(image, [[1, 1], [5, 1], [5, 19], [1, 19]]).size, (18, 4))

    def test_invalid_geometry_is_rejected(self):
        """Reject nonfinite, degenerate and out-of-image polygons before passing a crop to the model."""
        from PIL import Image

        image = Image.new("RGB", (20, 20))
        for polygon in ([[[0, 0]]], [[0, 0], [float('nan'), 0], [10, 10], [0, 10]],
                        [[-1, 0], [10, 0], [10, 10], [0, 10]], [[0, 0]] * 4):
            with self.subTest(polygon=polygon), self.assertRaises(ValueError):
                crop_region(image, polygon)

    def test_cer_retains_accents_but_normalizes_case_and_unicode(self):
        """Count wrong Vietnamese accents as edits while treating NFC/NFD, casing and whitespace equally."""
        self.assertEqual(normalize_for_cer(" THU\u0309  ĐÔ\n"), "thủ đô")
        self.assertEqual(edit_distance("thủ đô", "thu đô"), 1)
        self.assertEqual(edit_distance("", "ab"), 2)
        self.assertEqual(edit_distance("abc", "ac"), 1)

    def test_comparison_reuses_cache_and_preserves_frozen_regions(self):
        """Run real orchestration twice and verify no reinference, immutable baseline and escaped HTML."""
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            baseline, sample = self.fixture(root)
            original = baseline.read_bytes()
            engine = FakeRecognizer()
            first = execute(baseline, sample, root/'first', root/'cache', engine, {"model": 1}, {})
            second = execute(baseline, sample, root/'second', root/'cache', engine, {"model": 1}, {})
            self.assertEqual((first['inferred_images'], second['cache_hits'], engine.calls), (1, 1, 1))
            self.assertEqual(baseline.read_bytes(), original)
            row = json.loads((root/'first/results.jsonl').read_text())
            self.assertEqual(row['regions'][0]['paddle_text'], 'Thu do')
            self.assertEqual(row['regions'][0]['polygon'], json.loads(original)['regions'][0]['polygon'])
            html = (root/'first/review.html').read_text()
            self.assertIn('Thủ đô &lt; đẹp', html)
            self.assertNotIn('<script>unsafe</script>', html)
            execute(baseline, sample, root/'third', root/'cache', engine, {"model": 2}, {})
            self.assertEqual(engine.calls, 2)

    def test_empty_detection_never_calls_recognizer(self):
        """Keep missed detection distinct from recognition failure; do not invent a crop for an empty result."""
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            baseline, sample = self.fixture(root, empty=True)
            engine = FakeRecognizer()
            summary = execute(baseline, sample, root/'run', root/'cache', engine, {}, {})
            self.assertEqual(summary['outcomes'], {"no_text_detected": 1})
            self.assertEqual(engine.calls, 0)

    def test_reference_evaluation_rejects_wrong_identity_or_duplicate(self):
        """Require reference/image alignment and compute a separate CER for each engine."""
        rows = [{"source": "tiktok", "external_id": "1", "status": "success", "storage": {"sha256": "abc"},
                 "regions": [{"paddle_text": "thu đô", "text": "thủ đô"}]}]
        label = {"source": "tiktok", "external_id": "1", "region_index": 0, "image_sha256": "abc", "reference": "THỦ ĐÔ"}
        labels = {"scope": "synthetic test", "regions": [label]}
        result = evaluate(rows, labels)
        self.assertEqual(result['engines']['paddle']['edits'], 1)
        self.assertEqual(result['engines']['vietocr']['cer'], 0)
        with self.assertRaises(ValueError):
            evaluate(rows, {**labels, "regions": [label, label]})
        with self.assertRaises(ValueError):
            evaluate(rows, {**labels, "regions": [{**label, "image_sha256": "wrong"}]})

    def test_repeated_failures_stop_later_images(self):
        """Persist actual failed attempts and mark later images unattempted instead of invoking a broken engine repeatedly."""
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            baseline, sample = self.fixture(root, count=3)
            engine = FakeRecognizer(fail=True)
            result = execute(baseline, sample, root/'run', root/'cache', engine, {}, {})
            self.assertEqual(result['outcomes'], {"ocr_error": 2, "not_attempted": 1})
            self.assertEqual(engine.calls, 2)

    def test_asset_download_enforces_size_and_reuses_local_bytes(self):
        """Bound public asset downloads and preserve cached bytes with a verifiable local hash."""
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory)/'weights.pth'
            with patch('prepare_vietocr.urlopen', return_value=io.BytesIO(b'weights')) as fetch:
                record = download_file('https://example.com/model', path, 20)
                self.assertEqual(record['sha256'], hashlib.sha256(b'weights').hexdigest())
                download_file('https://example.com/model', path, 20)
                self.assertEqual(fetch.call_count, 1)
            with patch('prepare_vietocr.urlopen', return_value=io.BytesIO(b'oversize')):
                with self.assertRaises(ValueError):
                    download_file('https://example.com/model', Path(directory)/'large.pth', 2)
                self.assertFalse((Path(directory)/'large.pth').exists())

    def test_model_preparation_validates_vietnamese_and_disables_backbone_fetch(self):
        """Produce offline CPU config only when the upstream vocabulary covers all Vietnamese accented characters."""
        import yaml

        alphabet = "ăâđêôơưĂÂĐÊÔƠƯ" + ''.join(chr(code) for code in range(0x1EA0, 0x1EFA))
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            (root/'base.yml').write_text(yaml.safe_dump({'vocab': alphabet, 'predictor': {'beamsearch': True}}))
            (root/'vgg-seq2seq.yml').write_text(yaml.safe_dump({'cnn': {}, 'weights': 'https://example.com/weights'}))
            (root/'vgg_seq2seq.pth').write_bytes(b'fake weights')
            result = prepare(root)
            config = yaml.safe_load((root/'cpu.yml').read_text())
            self.assertTrue(result['vietnamese_alphabet_checked'])
            self.assertEqual(config['device'], 'cpu')
            self.assertFalse(config['cnn']['pretrained'])
            self.assertFalse(config['predictor']['beamsearch'])
            self.assertEqual(config['weights'], 'vgg_seq2seq.pth')
            (root/'base.yml').write_text(yaml.safe_dump({'vocab': 'abc', 'predictor': {}}))
            with self.assertRaisesRegex(ValueError, 'missing Vietnamese'):
                prepare(root)


if __name__ == '__main__':
    unittest.main()
