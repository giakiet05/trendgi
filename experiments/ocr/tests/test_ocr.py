"""Verify image sampling, immutable object export, OCR normalization and cache/review behavior."""

import hashlib
import io
import json
from pathlib import Path
import tempfile
import unittest

from main import cache_key, execute, normalize_prediction, write_review
from prepare import export_images, fetch_s3_image, select_images


class FakeEngine:
    """Return configured OCR regions and count calls without importing model libraries."""

    def __init__(self, regions=None, failure=False):
        """Retain supplied regions/failure mode and initialize the observed inference count."""
        self.regions = regions or []
        self.failure = failure
        self.calls = 0

    def recognize(self, path):
        """Return fixed regions or raise a controlled inference error for integration tests."""
        self.calls += 1
        if self.failure:
            raise RuntimeError("Controlled OCR failure")
        return self.regions


class OCRTests(unittest.TestCase):
    """Exercise the actual preparation and inference orchestration with synthetic data, no external services."""

    def test_normalize_regions_keeps_vietnamese_and_coordinates(self):
        """Preserve accents, negation, confidence and polygon alignment from Paddle's nested result."""
        payload = {'res': {'rec_texts': ['Không tăng!'], 'rec_scores': [0.8], 'rec_polys': [[[0, 0], [10, 0], [10, 8], [0, 8]]]}}
        self.assertEqual(normalize_prediction(payload)[0], {'text': 'Không tăng!', 'score': 0.8, 'polygon': [[0., 0.], [10., 0.], [10., 8.], [0., 8.]]})

    def test_empty_observation_is_valid_but_missing_fields_are_not(self):
        """Distinguish valid no-text output from a broken result schema."""
        self.assertEqual(normalize_prediction({'rec_texts': [], 'rec_scores': [], 'rec_polys': []}), [])
        with self.assertRaises(ValueError):
            normalize_prediction({})

    def test_invalid_results_are_not_silently_zipped(self):
        """Reject length mismatch, nonfinite score, and invalid geometry before caching."""
        for payload in ({'rec_texts': ['a'], 'rec_scores': [], 'rec_polys': []},
                        {'rec_texts': ['a'], 'rec_scores': [float('nan')], 'rec_polys': [[]]},
                        {'rec_texts': ['a'], 'rec_scores': [0.5], 'rec_polys': [[[1, float('inf')], [2, 3], [4, 5]]]}):
            with self.subTest(payload=payload), self.assertRaises(ValueError):
                normalize_prediction(payload)

    def test_cache_key_changes_with_image_model_and_settings(self):
        """Prevent cache reuse when bytes, model revision, detection scale, or runtime configuration changes."""
        key = cache_key('a', {'model': 'r1', 'scale': 960})
        self.assertEqual(key, cache_key('a', {'scale': 960, 'model': 'r1'}))
        self.assertNotEqual(key, cache_key('b', {'model': 'r1', 'scale': 960}))
        self.assertNotEqual(key, cache_key('a', {'model': 'r2', 'scale': 960}))
        self.assertNotEqual(key, cache_key('a', {'model': 'r1', 'scale': 1280}))

    def test_selection_is_balanced_reproducible_and_keeps_metadata(self):
        """Select one attachment per unique item across sources without selecting failed media or duplicate bytes."""
        records = []
        for source in ('threads', 'tiktok', 'youtube'):
            for index in range(12):
                digest = hashlib.sha256(f'{source}-{index}'.encode()).hexdigest()
                storage = {'sha256': digest, 'mime_type': 'image/png', 'bucket': 'test', 'object_key': digest, 'size_bytes': 1}
                image = {'status': 'STORED', 'role': 'attachment', 'position': 0, 'storage': storage}
                records.append({'source': source, 'external_id': str(index), 'url': 'https://example.com',
                                'content': {'text': 'Không tăng!', 'title': None, 'media': [image, {**image, 'position': 1}]}})
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / 'input.jsonl'
            path.write_text('\n'.join(json.dumps(row) for row in records + [records[0]]))
            original = path.read_bytes()
            first, second = select_images(path, 3), select_images(path, 3)
            self.assertEqual(first['items'], second['items'])
            self.assertEqual(len(first['items']), 9)
            self.assertEqual(len({row['storage']['sha256'] for row in first['items']}), 9)
            self.assertEqual(path.read_bytes(), original)
            self.assertTrue(all(row['caption'] == 'Không tăng!' and row['media_position'] == 0 for row in first['items']))

    def test_export_checks_archive_hash_and_never_rewrites_existing_image(self):
        """Reuse verified bytes, report missing/corrupt objects, and keep the selection manifest unchanged."""
        data = b'example bytes'
        digest = hashlib.sha256(data).hexdigest()
        manifest = {'items': [{'image_path': 'images/a.jpg', 'storage': {'bucket': 'test', 'object_key': 'a', 'size_bytes': len(data), 'sha256': digest}}]}
        original = json.dumps(manifest)
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            result = export_images(manifest, root, lambda bucket, key: data)
            self.assertEqual(result['items'][0]['fetch_status'], 'success')
            self.assertEqual((root/'images/a.jpg').read_bytes(), data)
            second = export_images(manifest, root, lambda bucket, key: self.fail('cached image should not be fetched'))
            self.assertEqual(second['items'][0]['fetch_status'], 'success')
            self.assertEqual(json.dumps(manifest), original)
        with tempfile.TemporaryDirectory() as directory:
            result = export_images(manifest, Path(directory), lambda bucket, key: b'bad')
            self.assertEqual(result['items'][0]['fetch_status'], 'error')
            self.assertFalse((Path(directory)/'images/a.jpg').exists())

    def test_export_rejects_path_escape(self):
        """Keep all downloaded objects under the intended sample image directory."""
        with tempfile.TemporaryDirectory() as directory, self.assertRaises(ValueError):
            export_images({'items': [{'image_path': '../bad', 'storage': {}}]}, Path(directory), lambda bucket, key: b'')

    def test_s3_reader_closes_body_and_wraps_errors(self):
        """Close object response streams and avoid propagating credential-bearing SDK error messages."""
        from unittest.mock import Mock
        body = io.BytesIO(b'image')
        client = Mock()
        client.get_object.return_value = {'Body': body}
        self.assertEqual(fetch_s3_image(client, 'b', 'k'), b'image')
        self.assertTrue(body.closed)
        client.get_object.side_effect = Exception('private signed request')
        with self.assertRaisesRegex(RuntimeError, '^Archived image could not be read$'):
            fetch_s3_image(client, 'b', 'k')

    def fixture(self, root, count=1):
        """Write tiny real PNGs and a matching archived-image manifest for orchestration tests."""
        from PIL import Image
        (root/'images').mkdir()
        rows = []
        for index in range(count):
            path = root/f'images/{index}.png'
            Image.new('RGB', (20, 10), color=(index, 255, 255)).save(path)
            data = path.read_bytes()
            rows.append({'source': 'threads', 'external_id': str(index), 'title': None,
                         'caption': '<script>unsafe</script>', 'image_path': f'images/{index}.png', 'fetch_status': 'success',
                         'storage': {'sha256': hashlib.sha256(data).hexdigest(), 'size_bytes': len(data)}})
        sample = root/'sample.json'
        sample.write_text(json.dumps({'items': rows}))
        return sample

    def test_execute_writes_review_and_reuses_valid_cache(self):
        """Run the real pipeline twice and confirm cached OCR avoids a second inference while preserving escaped review text."""
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            sample = self.fixture(root)
            regions = [{'text': 'Giá vàng < 10', 'score': 0.9, 'polygon': [[0,0],[10,0],[10,9],[0,9]]}]
            engine = FakeEngine(regions)
            first = execute(sample, root/'models', root/'first', root/'cache', engine, {'version': 1}, {})
            second = execute(sample, root/'models', root/'second', root/'cache', engine, {'version': 1}, {})
            self.assertEqual((first['inferred_images'], second['cache_hits'], engine.calls), (1, 1, 1))
            html = (root/'first/review.html').read_text()
            self.assertIn('&lt;script&gt;unsafe&lt;/script&gt;', html)
            self.assertNotIn('<script>unsafe</script>', html)
            self.assertIn('Giá vàng &lt; 10', html)
            self.assertEqual(first['outcomes'], {'success': 1})

    def test_no_text_is_not_an_inference_failure(self):
        """Record a successful empty OCR observation separately from runtime/IO errors."""
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            sample = self.fixture(root)
            summary = execute(sample, root/'models', root/'run', root/'cache', FakeEngine(), {}, {})
            self.assertEqual(summary['outcomes'], {'no_text_detected': 1})

    def test_corrupted_image_does_not_reuse_cache(self):
        """Fail admission when local image bytes no longer match the archived hash."""
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            sample = self.fixture(root)
            (root/'images/0.png').write_bytes(b'bad')
            engine = FakeEngine()
            summary = execute(sample, root/'models', root/'run', root/'cache', engine, {}, {})
            self.assertEqual(summary['outcomes'], {'ocr_error': 1})
            self.assertEqual(engine.calls, 0)

    def test_repeated_runtime_errors_stop_remaining_images(self):
        """Preserve two explicit inference failures and mark later items unattempted instead of looping through a broken engine."""
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            sample = self.fixture(root, 3)
            engine = FakeEngine(failure=True)
            summary = execute(sample, root/'models', root/'run', root/'cache', engine, {}, {})
            self.assertEqual(summary['outcomes'], {'ocr_error': 2, 'not_attempted': 1})
            self.assertEqual(engine.calls, 2)


if __name__ == '__main__':
    unittest.main()
