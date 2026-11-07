"""Verify that crop inspection shows the exact model inputs and preserves frozen source artifacts."""

import hashlib
import json
from pathlib import Path
import tempfile
import unittest

from compare_vietocr_crops import CropRecorder, attach_crops, run_review


class RecordingFakeRecognizer:
    """Capture input identity/pixels and return fixed text without loading an OCR model."""

    def __init__(self):
        """Start an empty record of inference inputs."""
        self.inputs = []

    def predict(self, image, return_prob=True):
        """Record the original PIL object and pixels; return a Vietnamese line and score."""
        self.inputs.append({"image": image, "pixels": image.tobytes(), "size": image.size})
        return "Thủ đô < đẹp", 0.9


class CropReviewTests(unittest.TestCase):
    """Exercise recording, strict alignment and the real old execution loop through the new wrapper."""

    def test_recorder_saves_exact_pixels_passed_to_recognizer(self):
        """Prove lossless output matches the same in-memory image supplied to prediction, not an independently regenerated crop."""
        from PIL import Image

        with tempfile.TemporaryDirectory() as directory:
            output = Path(directory)
            image = Image.new('RGB', (18,8), (45,100,150))
            image.putpixel((3,4), (1,2,3))
            model = RecordingFakeRecognizer()
            recorder = CropRecorder(model, output)
            recorder.predict(image)
            crop = recorder.observations[0]['crop']
            self.assertIs(model.inputs[0]['image'], image)
            with Image.open(output/crop['path']) as saved:
                self.assertEqual(saved.tobytes(), model.inputs[0]['pixels'])
                self.assertEqual(saved.size, image.size)
            self.assertEqual(crop['rgb_sha256'], hashlib.sha256(image.tobytes()).hexdigest())

    def test_recorder_detects_unexpected_pixel_mutation(self):
        """Reject a recognizer which changes the PIL input after its evidence was recorded."""
        from PIL import Image

        class MutatingRecognizer:
            """Simulate an accidental in-place mutation inside a model adapter."""

            def predict(self, image, return_prob=True):
                """Change one pixel and return a fake prediction to exercise the evidence check."""
                image.putpixel((0,0), (1,2,3))
                return 'text', 0.9

        with tempfile.TemporaryDirectory() as directory:
            recorder = CropRecorder(MutatingRecognizer(), Path(directory))
            with self.assertRaisesRegex(ValueError, 'mutated'):
                recorder.predict(Image.new('RGB', (10,10)))

    def test_attachment_rejects_missing_or_misaligned_observations(self):
        """Prevent displaying one crop next to another region's recognized text."""
        rows = [{'regions':[{'text':'a','score':0.9}]}]
        for observations in ([], [{'text':'b','score':0.9,'crop':{}}]):
            with self.subTest(observations=observations), self.assertRaises(ValueError):
                attach_crops(rows, observations)

    def test_wrapper_reruns_and_embeds_each_crop_without_changing_inputs(self):
        """Use a real PNG and old orchestration to verify crop/text correspondence, escaped review links and separate fresh runs."""
        from PIL import Image

        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            (root/'images').mkdir()
            path = root/'images/source.png'
            Image.new('RGB', (20,10), (20,30,40)).save(path)
            row = {'source':'tiktok','external_id':'test','image_path':'images/source.png','width':20,'height':10,
                   'status':'success','caption':'<script>unsafe</script>', 'storage':{'sha256':hashlib.sha256(path.read_bytes()).hexdigest()},
                   'regions':[{'text':'Thu do','score':0.7,'polygon':[[1,1],[19,1],[19,9],[1,9]]}]}
            baseline = root/'baseline.jsonl'
            baseline.write_text(json.dumps(row))
            sample = root/'sample.json'
            sample.write_text('{}')
            before = {p:p.read_bytes() for p in (path,baseline,sample)}
            model = RecordingFakeRecognizer()
            first = run_review(baseline,sample,root/'first',model,{}, {})
            second = run_review(baseline,sample,root/'second',model,{}, {})
            self.assertEqual(len(model.inputs), 2)
            self.assertEqual(first['cache_hits'], 0)
            self.assertEqual(second['inferred_images'], 1)
            self.assertEqual(first['crop_review']['saved_crops'], 1)
            result = json.loads((root/'first/results.jsonl').read_text())
            crop = result['regions'][0]['crop']
            self.assertEqual((crop['width'],crop['height']), (18,8))
            html = (root/'first/review.html').read_text()
            self.assertIn('src="crops/0000.png"', html)
            self.assertIn('href="crops/0000.png"', html)
            self.assertIn('Thủ đô &lt; đẹp', html)
            self.assertNotIn('<script>unsafe</script>', html)
            for p,content in before.items():
                self.assertEqual(p.read_bytes(),content)

    def test_empty_detection_produces_no_fake_crop(self):
        """Keep an image with no detected regions visible without creating crop evidence or calling recognition."""
        from PIL import Image

        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            image = root/'source.png'
            Image.new('RGB',(10,10)).save(image)
            row = {'source':'threads','external_id':'empty','image_path':'source.png','status':'no_text_detected',
                   'storage':{'sha256':hashlib.sha256(image.read_bytes()).hexdigest()},'regions':[]}
            baseline = root/'baseline.jsonl'
            baseline.write_text(json.dumps(row))
            sample = root/'sample.json'
            sample.write_text('{}')
            model = RecordingFakeRecognizer()
            result = run_review(baseline,sample,root/'run',model,{}, {})
            self.assertEqual(result['crop_review']['saved_crops'], 0)
            self.assertEqual(model.inputs, [])
            self.assertIn('No crops were sent', (root/'run/review.html').read_text())


if __name__ == '__main__':
    unittest.main()
