"""Shared Modal app that reads text in images: PaddleOCR detects text regions, VietOCR reads them on a GPU.

The configuration reproduces the baseline chosen on 05/11/2026 (experiments/ocr, docs/ocr-research-notes.md):
PP-OCRv6_tiny det (on CPU, tiny and fast) and VietOCR vgg_seq2seq recognition on each rectified region
(on GPU). Deploy once; it scales to zero when idle:
    uvx --from modal==1.6.4 modal deploy packages/modal-apps/ocr.py

Callers look the class up by name and send raw image bytes:
    modal.Cls.from_name("trend-ocr", "Ocr")().extract.remote([image_bytes, ...])
Payloads use only primitive types and bytes, so callers may run a different Python version.
"""

import hashlib
import io
import json
import logging
import math
import tempfile
import time
import urllib.request
from pathlib import Path

import modal

APP_NAME = "trend-ocr"
MODEL_DIR = Path("/models")
VIETOCR_COMMIT = "fe8c3a7fc714aec57ab81cec844eb3adf0c1636c"
MAX_IMAGE_PIXELS = 25_000_000
MAX_IMAGE_BYTES = 10 * 1024 * 1024
# Pinned model files with their checksums (copied from experiments/ocr/data/*/manifest.json).
PADDLE_MODELS = {
    "PP-OCRv6_tiny_det": ("d3177d4e5551463292a61e27cfca2b53e7c3fe9d", {
        "inference.json": "935c18972799dd8f2a2ff424b9f8b2c6adee4b89f3a76f0746210ec33ba9b3d8",
        "inference.pdiparams": "853f7ed317d4f2f80de646842e5bbc32f9d39c601562cbe466cda42e4bafb1b1",
        "inference.yml": "3ac018be6f97499a08faa3bbdeb33640968d9307f6736d152902747a9f259593",
    }),
    # Only used because the PaddleOCR pipeline needs a recognizer; its text is discarded for VietOCR's.
    "PP-OCRv6_tiny_rec": ("0736086f72f666350ebcdc0c3a504eeac89cdfad", None),
}
VIETOCR_FILES = {
    "base.yml": (f"https://raw.githubusercontent.com/pbcquoc/vietocr/{VIETOCR_COMMIT}/config/base.yml",
                 "9c8283fadb950f06f5d3400475f80d5355700ff315c9c48b7875e6ea66647d1c"),
    "vgg-seq2seq.yml": (f"https://raw.githubusercontent.com/pbcquoc/vietocr/{VIETOCR_COMMIT}/config/vgg-seq2seq.yml",
                        "0160ba8d442ae96f4c6095b92ac3521c59b83ce6eda9fd5459e8628a5586c3e8"),
    "vgg_seq2seq.pth": ("https://vocr.vn/data/vietocr/vgg_seq2seq.pth",
                        "0921503a41375a0584268e23ef3d414ea478a8fe8777865c7745d38f2d0bc5db"),
}
CROP = "paddle-ordered-quadrilateral-cubic-tall-rotate-v1"

app = modal.App(APP_NAME)
# Paddle stays on the CPU wheel (as in the experiment); torch from PyPI ships CUDA for VietOCR.
image = (
    modal.Image.debian_slim(python_version="3.12")
    .apt_install("libglib2.0-0", "libgl1", "libgomp1")
    .uv_pip_install("paddleocr==3.7.0", "paddlepaddle==3.3.1", "Pillow>=10,<13", "torch==2.15.0", "torchvision==0.29.2",
                    "einops==0.8.2", "gdown==5.2.2", "PyYAML")
    .run_commands(f"pip install --no-deps https://github.com/pbcquoc/vietocr/archive/{VIETOCR_COMMIT}.zip")
    .env({"OMP_NUM_THREADS": "4", "PADDLE_PDX_DISABLE_MODEL_SOURCE_CHECK": "True"})
)
models = modal.Volume.from_name("trend-ocr-models", create_if_missing=True)
logger = logging.getLogger("trend_ocr")


def _download(url: str, path: Path, expected: str | None) -> str:
    """Download a file once into the volume and verify its SHA-256.

    Args:
        url: Source URL.
        path: Destination in the volume.
        expected: Expected SHA-256, or None when only publisher metadata exists.

    Returns:
        Actual SHA-256 of the file.

    Raises:
        ValueError: The checksum does not match.
    """

    if not path.exists():
        path.parent.mkdir(parents=True, exist_ok=True)
        with urllib.request.urlopen(url, timeout=120) as response:
            content = response.read()
        partial = path.with_suffix(path.suffix + ".part")
        partial.write_bytes(content)
        partial.rename(path)
    digest = hashlib.sha256(path.read_bytes()).hexdigest()
    if expected is not None and digest != expected:
        path.unlink()
        raise ValueError(f"checksum mismatch for {path.name}")
    return digest


def crop_region(image, polygon):
    """Rectify a Paddle-ordered quadrilateral into a PIL crop; rotate tall crops (same as experiments/ocr).

    Args:
        image: RGB PIL image.
        polygon: Four `[x, y]` corners in Paddle order.

    Returns:
        PIL crop.

    Raises:
        ValueError: The polygon is not a valid quadrilateral inside the image.
    """

    import cv2
    import numpy as np
    from PIL import Image

    points = np.asarray(polygon, dtype=np.float32)
    if points.shape != (4, 2) or not np.isfinite(points).all():
        raise ValueError("expected four finite text-region corners")
    if points[:, 0].min() < 0 or points[:, 1].min() < 0 or points[:, 0].max() > image.width or points[:, 1].max() > image.height:
        raise ValueError("text region falls outside the image")
    width = int(max(np.linalg.norm(points[0] - points[1]), np.linalg.norm(points[2] - points[3])))
    height = int(max(np.linalg.norm(points[0] - points[3]), np.linalg.norm(points[1] - points[2])))
    if width < 2 or height < 2 or width * height > MAX_IMAGE_PIXELS or abs(cv2.contourArea(points)) < 1:
        raise ValueError("text region has invalid dimensions or area")
    target = np.float32([[0, 0], [width, 0], [width, height], [0, height]])
    matrix = cv2.getPerspectiveTransform(points, target)
    crop = cv2.warpPerspective(np.asarray(image.convert("RGB")), matrix, (width, height),
                               flags=cv2.INTER_CUBIC, borderMode=cv2.BORDER_REPLICATE)
    if height / width >= 1.5:
        crop = np.rot90(crop)
    return Image.fromarray(crop)


def _polygons(prediction) -> list[list[list[float]]]:
    """Read text-region polygons from a PaddleOCR prediction (rec polygons, else detection polygons)."""

    payload = prediction.json if hasattr(prediction, "json") else prediction
    if isinstance(payload, str):
        payload = json.loads(payload)
    result = payload.get("res", payload)
    polygons = result.get("rec_polys", result.get("dt_polys")) or []
    return [[[float(x), float(y)] for x, y in polygon] for polygon in polygons]


# Fallback list: Modal schedules the first GPU type with capacity, like trend-embed.
@app.cls(gpu=["L4", "A10", "T4"], image=image, volumes={str(MODEL_DIR): models}, scaledown_window=120, timeout=3600)
class Ocr:
    """PaddleOCR detection plus VietOCR recognition, loaded once per container."""

    @modal.enter()
    def load(self) -> None:
        """Fetch and verify pinned models into the volume, then load both engines.

        Raises:
            ValueError: A model file does not match its pinned checksum.
        """

        import torch
        import yaml
        from paddleocr import PaddleOCR
        from vietocr.tool.predictor import Predictor

        logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s %(message)s")
        checksums: dict[str, str] = {}
        folders = {}
        for name, (revision, files) in PADDLE_MODELS.items():
            folder = MODEL_DIR / name / revision
            folders[name] = str(folder)
            for filename in ("inference.json", "inference.pdiparams", "inference.yml"):
                url = f"https://huggingface.co/PaddlePaddle/{name}/resolve/{revision}/{filename}"
                checksums[f"{name}/{filename}"] = _download(url, folder / filename, (files or {}).get(filename))
        vietocr = MODEL_DIR / "vietocr" / VIETOCR_COMMIT
        for filename, (url, expected) in VIETOCR_FILES.items():
            checksums[f"vietocr/{filename}"] = _download(url, vietocr / filename, expected)
        models.commit()
        self.paddle_options = {
            "device": "cpu", "cpu_threads": 4, "enable_mkldnn": False,
            "text_detection_model_name": "PP-OCRv6_tiny_det", "text_recognition_model_name": "PP-OCRv6_tiny_rec",
            "text_detection_model_dir": folders["PP-OCRv6_tiny_det"], "text_recognition_model_dir": folders["PP-OCRv6_tiny_rec"],
            "use_doc_orientation_classify": False, "use_doc_unwarping": False, "use_textline_orientation": False,
            "text_recognition_batch_size": 1, "text_det_limit_side_len": 960, "text_det_limit_type": "max",
            "text_rec_score_thresh": 0.0,
        }
        self.paddle = PaddleOCR(**self.paddle_options)
        config = yaml.safe_load((vietocr / "base.yml").read_text())
        config.update(yaml.safe_load((vietocr / "vgg-seq2seq.yml").read_text()))
        config["weights"] = str(vietocr / "vgg_seq2seq.pth")
        config["device"] = "cuda" if torch.cuda.is_available() else "cpu"
        config["cnn"]["pretrained"] = False
        config["predictor"]["beamsearch"] = False
        self.device = config["device"]
        self.recognizer = Predictor(config)
        self.checksums = checksums
        logger.info("ocr models loaded device=%s", self.device)

    @modal.method()
    def describe(self) -> dict:
        """Report everything that changes OCR output, for the caller's cache identity.

        Returns:
            Model revisions and checksums, library versions, options, crop rule and device.
        """

        import importlib.metadata

        return {
            "models": {name: revision for name, (revision, _) in PADDLE_MODELS.items()} | {"vietocr": f"vgg_seq2seq@{VIETOCR_COMMIT}"},
            "checksums": self.checksums,
            "versions": {name: importlib.metadata.version(name) for name in ("paddleocr", "paddlepaddle", "torch", "vietocr")},
            "paddle_options": {key: value for key, value in self.paddle_options.items() if not key.endswith("_dir")},
            "crop": CROP, "beamsearch": False, "device": self.device,
        }

    @modal.method()
    def extract(self, images: list[bytes]) -> list[dict]:
        """Read the text of each image.

        Args:
            images: Raw image bytes (JPEG, PNG, WebP, …), at most 10 MiB each.

        Returns:
            One result per image, in order: `status` (`success`, `no_text_detected` or `error`), `text`
            (region texts joined by newlines, in Paddle's region order), `regions` (`text`, `score`,
            `polygon`), `seconds` and, on error, `error_type`.
        """

        from PIL import Image

        results = []
        for content in images:
            started = time.perf_counter()
            try:
                if len(content) > MAX_IMAGE_BYTES:
                    raise ValueError("image exceeds the size limit")
                with Image.open(io.BytesIO(content)) as opened:
                    if opened.width * opened.height > MAX_IMAGE_PIXELS:
                        raise ValueError("image exceeds the pixel limit")
                    picture = opened.convert("RGB")
                with tempfile.NamedTemporaryFile(suffix=".png") as handle:
                    picture.save(handle.name)
                    predictions = list(self.paddle.predict(handle.name))
                regions, skipped = [], 0
                for polygon in _polygons(predictions[0]) if predictions else []:
                    try:
                        crop = crop_region(picture, polygon)
                    except ValueError:
                        # A degenerate or out-of-image region is skipped; the rest of the image is still read.
                        skipped += 1
                        continue
                    text, score = self.recognizer.predict(crop, return_prob=True)
                    score = float(score)
                    regions.append({"text": text, "score": score if math.isfinite(score) else 0.0, "polygon": polygon})
                text = "\n".join(region["text"] for region in regions if region["text"].strip())
                results.append({"status": "success" if text else "no_text_detected", "text": text, "regions": regions,
                                "skipped_regions": skipped, "seconds": round(time.perf_counter() - started, 4)})
            except Exception as error:
                logger.exception("ocr failed")
                results.append({"status": "error", "text": "", "regions": [], "error_type": type(error).__name__,
                                "seconds": round(time.perf_counter() - started, 4)})
        logger.info("ocr images=%d", len(images))
        return results
