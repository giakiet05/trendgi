"""Verify TSV parsing, safe command execution, paired comparison and preservation of previous results."""

import hashlib
import io
import json
from pathlib import Path
import subprocess
import tempfile
import unittest
from unittest.mock import Mock, patch

from experiment import TesseractEngine, evaluate, execute, parse_tsv, prepare_crop, run_mode
from prepare_models import prepare

HEADER = "level\tpage_num\tblock_num\tpar_num\tline_num\tword_num\tleft\ttop\twidth\theight\tconf\ttext\n"
TSV = HEADER + "5\t1\t1\t1\t1\t1\t0\t0\t10\t8\t96.5\tThủ\n5\t1\t1\t1\t1\t2\t10\t0\t10\t8\t90\tđô\n"


class FakeEngine:
    """Count calls and return controlled text or a deliberate inference error."""

    def __init__(self, fail=False):
        """Retain the injected failure mode and start an empty call history."""
        self.fail, self.calls = fail, []

    def recognize(self, image, psm):
        """Return valid synthetic OCR without starting a subprocess or accessing the network."""
        self.calls.append(psm)
        if self.fail:
            raise RuntimeError("Controlled Tesseract failure")
        return {"text": "Thủ đô < đẹp", "words": [], "mean_word_confidence_0_100": None}


class TesseractTests(unittest.TestCase):
    """Exercise actual experiment functions using temporary images and explicit boundaries."""

    def fixture(self, root, count=1, empty=False):
        """Create frozen Paddle/VietOCR records and image hashes under temporary storage."""
        from PIL import Image

        (root/'images').mkdir()
        originals, others = [], []
        for index in range(count):
            path = root/f'images/{index}.png'
            Image.new('RGB', (20, 10), (index, 100, 150)).save(path)
            regions = [] if empty else [{"text": "Thu do", "score": 0.8, "polygon": [[1,1],[19,1],[19,9],[1,9]]}]
            row = {"source": "tiktok", "external_id": str(index), "image_path": f'images/{index}.png',
                   "storage": {"sha256": hashlib.sha256(path.read_bytes()).hexdigest()}, "width": 20, "height": 10,
                   "caption": '<script>unsafe</script>', "status": "success", "regions": regions}
            originals.append(row)
            others.append({**row, "regions": [{**region, "text": "Thủ đô", "paddle_text": region['text']} for region in regions]})
        for name, rows in (('baseline', originals), ('vietocr', others)):
            (root/f'{name}.jsonl').write_text('\n'.join(json.dumps(row) for row in rows))
        (root/'sample.json').write_text('{}')
        return root/'baseline.jsonl', root/'vietocr.jsonl', root/'sample.json'

    def test_tsv_retains_accents_line_order_and_real_score_scale(self):
        """Keep Vietnamese characters and distinguish valid empty observations from malformed TSV."""
        result = parse_tsv(TSV)
        self.assertEqual(result['text'], 'Thủ đô')
        self.assertEqual(result['words'][0]['confidence_0_100'], 96.5)
        self.assertEqual(parse_tsv(HEADER)['text'], '')
        for payload in ('bad header', TSV.replace('96.5', 'nan'), TSV.replace('96.5', '101')):
            with self.subTest(payload=payload), self.assertRaises(ValueError):
                parse_tsv(payload)

    def test_cli_uses_png_stdin_local_models_and_propagates_errors(self):
        """Verify bounded argument-list execution and prevent timeouts/nonzero exits from becoming successful empty text."""
        from PIL import Image

        runner = Mock(return_value=subprocess.CompletedProcess([], 0, stdout=TSV.encode(), stderr=b''))
        engine = TesseractEngine(Path('/models'), runner)
        self.assertEqual(engine.recognize(Image.new('RGB', (10,10)), 7)['text'], 'Thủ đô')
        call = runner.call_args
        self.assertIn('vie+eng', call.args[0])
        self.assertEqual(call.kwargs['timeout'], 30)
        self.assertTrue(call.kwargs['check'])
        self.assertTrue(call.kwargs['input'].startswith(b'\x89PNG'))
        for error in (subprocess.TimeoutExpired('tesseract', 30), subprocess.CalledProcessError(1, 'tesseract')):
            runner.side_effect = error
            with self.subTest(error=error), self.assertRaises(type(error)):
                engine.recognize(Image.new('RGB', (10,10)), 7)

    def test_crop_upscale_is_bounded_and_does_not_modify_original(self):
        """Apply documented crop preprocessing in memory and preserve input pixels."""
        from PIL import Image

        image = Image.new('RGB', (20,10), (40,60,80))
        original = image.tobytes()
        crop = prepare_crop(image, [[1,1],[19,1],[19,9],[1,9]])
        self.assertEqual(crop.size, (92,52))
        self.assertEqual(crop.getpixel((0,0)), (255,255,255))
        self.assertEqual(image.tobytes(), original)

    def test_two_modes_cache_independently_and_preserve_inputs(self):
        """Run both observations twice, avoiding repeated native calls while keeping all original files byte-identical."""
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            baseline, previous, sample = self.fixture(root)
            before = {path: path.read_bytes() for path in (baseline, previous, root/'images/0.png')}
            engine = FakeEngine()
            first = execute(baseline, previous, sample, root/'first', root/'cache', engine, {})
            second = execute(baseline, previous, sample, root/'second', root/'cache', engine, {})
            self.assertEqual(engine.calls, [11,7])
            self.assertEqual(first['modes']['fixed_regions']['native_calls'], 1)
            self.assertEqual(second['modes']['full_image']['cache_hits'], 1)
            self.assertEqual(second['modes']['fixed_regions']['cache_hits'], 1)
            for path, content in before.items():
                self.assertEqual(path.read_bytes(), content)
            html = (root/'first/review.html').read_text()
            self.assertIn('Thủ đô &lt; đẹp', html)
            self.assertNotIn('<script>unsafe</script>', html)

    def test_missing_paddle_regions_do_not_prevent_whole_image_ocr(self):
        """Still run native full-image detection when the frozen Paddle detector found no regions."""
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            baseline, previous, sample = self.fixture(root, empty=True)
            engine = FakeEngine()
            result = execute(baseline, previous, sample, root/'run', root/'cache', engine, {})
            self.assertEqual(engine.calls, [11])
            self.assertEqual(result['modes']['full_image']['outcomes'], {'success': 1})
            self.assertEqual(result['modes']['fixed_regions']['outcomes'], {'no_text_detected': 1})

    def test_repeated_failures_stop_each_mode(self):
        """Write explicit failures and stop subsequent work independently for each inference mode."""
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            baseline, previous, sample = self.fixture(root, count=3)
            engine = FakeEngine(fail=True)
            result = execute(baseline, previous, sample, root/'run', root/'cache', engine, {})
            for mode in result['modes'].values():
                self.assertEqual(mode['outcomes'], {'ocr_error': 2, 'not_attempted': 1})
            self.assertEqual(len(engine.calls), 4)

    def test_evaluation_requires_same_regions_and_counts_all_three_readers(self):
        """Use a shared reference for each reader and reject polygon or label identity mismatches."""
        polygon = [[0,0],[10,0],[10,8],[0,8]]
        row = {'source':'tiktok','external_id':'1','storage':{'sha256':'abc'},
               'fixed_regions':{'status':'success','regions':[{'text':'Thủ đô','paddle_text':'Thu do','polygon':polygon}]}}
        other = {'source':'tiktok','external_id':'1','storage':{'sha256':'abc'},'status':'success',
                 'regions':[{'text':'Thủ dô','paddle_text':'Thu do','polygon':polygon}]}
        label = {'source':'tiktok','external_id':'1','image_sha256':'abc','region_index':0,'reference':'THỦ ĐÔ'}
        labels = {'scope':'synthetic test','regions':[label]}
        result = evaluate([row],[other],labels)
        self.assertEqual(result['engines']['tesseract']['edits'], 0)
        self.assertEqual(result['engines']['vietocr']['edits'], 1)
        with self.assertRaises(ValueError):
            evaluate([row],[other],{**labels,'regions':[label,label]})
        with self.assertRaises(ValueError):
            evaluate([row],[other],{**labels,'regions':[{**label,'image_sha256':'bad'}]})

    def test_model_preparation_freezes_revision_and_never_overwrites(self):
        """Persist source revision and checksums from controlled public downloads; reject reuse of an existing destination."""
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)/'models'
            responses = [io.BytesIO(b'{"sha":"revision"}'), io.BytesIO(b'vie model'), io.BytesIO(b'eng model')]
            with patch('prepare_models.urlopen', side_effect=responses):
                manifest = prepare(root)
            self.assertEqual(manifest['revision'], 'revision')
            self.assertEqual(manifest['total_bytes'], 18)
            self.assertEqual((root/'vie.traineddata').read_bytes(), b'vie model')
            with self.assertRaises(FileExistsError):
                prepare(root)


if __name__ == '__main__':
    unittest.main()
