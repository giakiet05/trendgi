"""Run a bounded CPU OCR experiment on archived images and produce an offline review page."""

from __future__ import annotations

import argparse
from collections import Counter
from datetime import datetime, timezone
import hashlib
from html import escape
import importlib.metadata
import json
import logging
import math
import os
from pathlib import Path
import resource
import statistics
import time
from typing import Protocol

LOGGER = logging.getLogger("ocr_experiment")


class OCREngine(Protocol):
    """Recognize one local image without fetching network resources."""

    def recognize(self, path: Path) -> list[dict]:
        """Return text/score/polygon regions or raise an inference/parsing error."""


class PaddleEngine:
    """Adapt an initialized PaddleOCR pipeline to the experiment's injectable OCR boundary."""

    def __init__(self, pipeline: object):
        """Retain the caller-configured pipeline; do not initialize models or perform IO here."""
        self.pipeline = pipeline

    def recognize(self, path: Path) -> list[dict]:
        """Recognize exactly one image and normalize the result; propagate inference errors or invalid result structures."""
        predictions = list(self.pipeline.predict(str(path)))
        if len(predictions) != 1:
            raise ValueError("Expected one OCR prediction per input image")
        prediction = predictions[0]
        payload = prediction.json if hasattr(prediction, "json") else prediction
        return normalize_prediction(payload)


def normalize_prediction(payload: dict | str) -> list[dict]:
    """Return validated Paddle text regions without semantic rewriting; reject mismatched arrays/nonfinite numbers."""
    if isinstance(payload, str):
        payload = json.loads(payload)
    result = payload.get("res", payload)
    texts, scores = result.get("rec_texts"), result.get("rec_scores")
    polygons = result.get("rec_polys", result.get("dt_polys"))
    if texts is None or scores is None or polygons is None:
        raise ValueError("OCR result is missing text/score/polygon fields")
    if len(texts) != len(scores) or len(texts) != len(polygons):
        raise ValueError("OCR result arrays have different lengths")
    regions = []
    for text, score, polygon in zip(texts, scores, polygons, strict=True):
        if not isinstance(text, str) or not math.isfinite(float(score)) or not 0 <= float(score) <= 1:
            raise ValueError("Invalid OCR text or score")
        if len(polygon) < 3 or any(len(point) != 2 or not all(math.isfinite(float(value)) for value in point) for point in polygon):
            raise ValueError("Invalid OCR region polygon")
        regions.append({"text": text, "score": float(score), "polygon": [[float(x), float(y)] for x, y in polygon]})
    return regions


def cache_key(image_hash: str, settings: dict) -> str:
    """Return a deterministic key covering original image bytes, model revisions/checksums and all inference settings."""
    value = json.dumps({"image_sha256": image_hash, "settings": settings}, sort_keys=True, separators=(",", ":"))
    return hashlib.sha256(value.encode()).hexdigest()


def write_review(rows: list[dict], directory: Path, image_root: Path) -> None:
    """Write an offline HTML image/text/box comparison with escaped source content; do not copy or alter original images."""
    cards = []
    for row in rows:
        image = image_root / row["image_path"]
        relative = os.path.relpath(image, directory)
        width, height = row.get("width", 1), row.get("height", 1)
        polygons = []
        for index, region in enumerate(row.get("regions", []), 1):
            points = " ".join(f"{x},{y}" for x, y in region["polygon"])
            polygons.append(f'<polygon points="{escape(points)}"/><text x="{region["polygon"][0][0]}" y="{region["polygon"][0][1]}">{index}</text>')
        lines = "".join(f'<li><span class="score">{region["score"]:.3f}</span> {escape(region["text"])}</li>' for region in row.get("regions", []))
        cards.append(f'''<article><h2>{escape(row['source'])} · {escape(str(row['external_id']))}</h2>
<p>Status: {escape(row['status'])} · {row.get('ocr_seconds', 0):.3f}s · {width}×{height} · cache={row.get('cache_hit', False)}</p>
<div class="columns"><div class="image"><img loading="lazy" src="{escape(relative, quote=True)}" alt="Archived source image">
<svg viewBox="0 0 {width} {height}" preserveAspectRatio="none">{''.join(polygons)}</svg></div>
<div><h3>Original title/caption</h3><pre>{escape((row.get('title') or '') + chr(10) + (row.get('caption') or ''))}</pre>
<h3>OCR text</h3><pre>{escape(row.get('text') or '[No recognized text]')}</pre><h3>Regions and engine scores</h3><ol>{lines}</ol></div></div></article>''')
    html = '''<!doctype html><html lang="vi"><meta charset="utf-8"><title>OCR experiment review</title>
<style>body{font:16px system-ui;margin:24px;background:#f5f6f8;color:#172033}article{background:white;padding:20px;margin:24px 0;border-radius:12px}.columns{display:grid;grid-template-columns:minmax(260px,40%) 1fr;gap:24px}.image{position:relative;align-self:start}.image img{display:block;width:100%;height:auto}.image svg{position:absolute;inset:0;width:100%;height:100%;pointer-events:none}polygon{fill:none;stroke:#ef4444;stroke-width:2}svg text{fill:#ef4444;font-size:18px}pre{white-space:pre-wrap;overflow-wrap:anywhere;background:#f1f3f6;padding:12px}.score{color:#667085}h2{overflow-wrap:anywhere}@media(max-width:800px){.columns{grid-template-columns:1fr}}</style>
<h1>OCR review · PaddleOCR tiny · CPU</h1><p>Original images and OCR regions. Scores are engine outputs, not calibrated correctness probabilities. Human review is required; no ground-truth accuracy is reported.</p>'''
    (directory / "review.html").write_text(html + "".join(cards) + "</html>", encoding="utf-8")


def execute(sample_path: Path, model_root: Path, output: Path, cache_dir: Path, engine: OCREngine,
            settings: dict, initialization: dict, limit: int | None = None) -> dict:
    """Process a frozen sample with hash-checked cache; persist safe per-image errors, metrics and review without changing raw data."""
    from PIL import Image

    output.mkdir(parents=True, exist_ok=False)
    cache_dir.mkdir(parents=True, exist_ok=True)
    sample = json.loads(sample_path.read_text(encoding="utf-8"))
    items = sample["items"] if limit is None else sample["items"][:limit]
    rows, timings = [], []
    errors_in_row = 0
    started = time.perf_counter()
    with (output / "results.jsonl").open("w", encoding="utf-8") as stream:
        for item in items:
            row = {**item, "status": "ocr_error", "text": None, "regions": []}
            try:
                if errors_in_row >= 2:
                    row.update(status="not_attempted", reason="consecutive_ocr_errors")
                elif item.get("fetch_status") != "success":
                    row.update(status="image_unavailable")
                else:
                    image_path = sample_path.parent / item["image_path"]
                    if hashlib.sha256(image_path.read_bytes()).hexdigest() != item["storage"]["sha256"]:
                        raise ValueError("Archived image checksum mismatch")
                    with Image.open(image_path) as image:
                        width, height = image.size
                        if width * height > 25_000_000:
                            raise ValueError("Image exceeds the experiment pixel limit")
                    row.update(width=width, height=height)
                    key = cache_key(item["storage"]["sha256"], settings)
                    cached_path = cache_dir / f"{key}.json"
                    cache_hit = cached_path.is_file()
                    elapsed = 0.0
                    if cache_hit:
                        cached = json.loads(cached_path.read_text())
                        if cached["cache_key"] != key or cached["settings"] != settings:
                            raise ValueError("OCR cache metadata mismatch")
                        regions = normalize_prediction({"rec_texts": [r["text"] for r in cached["regions"]],
                                                        "rec_scores": [r["score"] for r in cached["regions"]],
                                                        "rec_polys": [r["polygon"] for r in cached["regions"]]})
                    else:
                        image_started = time.perf_counter()
                        regions = engine.recognize(image_path)
                        elapsed = time.perf_counter() - image_started
                        timings.append(elapsed)
                        cached_path.write_text(json.dumps({"cache_key": key, "settings": settings, "regions": regions}, ensure_ascii=False, allow_nan=False), encoding="utf-8")
                    text = "\n".join(region["text"] for region in regions if region["text"].strip())
                    row.update(status="success" if text else "no_text_detected", text=text, regions=regions,
                               cache_hit=cache_hit, cache_key=key, ocr_seconds=round(elapsed, 4))
                    errors_in_row = 0
            except Exception as error:
                row.update(status="ocr_error", error_type=type(error).__name__)
                errors_in_row += 1
                LOGGER.error("stage=ocr_image source=%s item_id=%s error_type=%s", row["source"], row["external_id"], type(error).__name__)
            rows.append(row)
            stream.write(json.dumps(row, ensure_ascii=False, allow_nan=False) + "\n")
            stream.flush()
            LOGGER.info("stage=ocr_image source=%s item_id=%s status=%s regions=%d seconds=%.4f cache_hit=%s",
                        row["source"], row["external_id"], row["status"], len(row["regions"]), row.get("ocr_seconds", 0), row.get("cache_hit", False))
    write_review(rows, output, sample_path.parent)
    summary = {"created_at": datetime.now(timezone.utc).isoformat(), "sample": str(sample_path),
               "sample_sha256": hashlib.sha256(sample_path.read_bytes()).hexdigest(), "settings": settings,
               "initialization": initialization, "selected": len(rows), "outcomes": dict(Counter(row["status"] for row in rows)),
               "by_source": {source: dict(Counter(row["status"] for row in rows if row["source"] == source)) for source in sorted({row["source"] for row in rows})},
               "cache_hits": sum(row.get("cache_hit", False) for row in rows), "inferred_images": len(timings),
               "ocr_seconds_total": round(sum(timings), 4), "ocr_seconds_median": round(statistics.median(timings), 4) if timings else None,
               "ocr_seconds_max": round(max(timings), 4) if timings else None,
               "processing_seconds": round(time.perf_counter() - started, 4),
               "process_peak_rss_mib": round(resource.getrusage(resource.RUSAGE_SELF).ru_maxrss / 1024, 2),
               "sample_image_bytes": sum(row["storage"]["size_bytes"] for row in rows),
               "model_bytes": sum(path.stat().st_size for path in model_root.rglob("*") if path.is_file())}
    (output / "summary.json").write_text(json.dumps(summary, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    return summary


def main() -> None:
    """Initialize explicitly selected local tiny models and execute a bounded CPU sample; fail if any inference error remains."""
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--sample", type=Path, required=True)
    parser.add_argument("--models", type=Path, required=True)
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--cache", type=Path, default=Path("data/ocr-cache"))
    parser.add_argument("--threads", type=int, default=2)
    parser.add_argument("--limit", type=int)
    args = parser.parse_args()
    if args.threads < 1 or args.limit is not None and args.limit < 1:
        parser.error("threads and optional limit must be positive")
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
    model_manifest = json.loads((args.models / "models.json").read_text())
    for model in model_manifest["models"]:
        for file in model["files"]:
            path = args.models / model["directory"] / file["file"]
            if hashlib.sha256(path.read_bytes()).hexdigest() != file["sha256"]:
                raise ValueError("Local model does not match the frozen model manifest")
    import_started = time.perf_counter()
    from paddleocr import PaddleOCR
    import_seconds = time.perf_counter() - import_started
    versions = {name: importlib.metadata.version(name) for name in ("paddleocr", "paddlepaddle", "paddlex", "numpy", "Pillow")}
    folders = {model["model"]: str(args.models / model["directory"]) for model in model_manifest["models"]}
    options = {"device": "cpu", "cpu_threads": args.threads, "enable_mkldnn": False,
               "text_detection_model_name": "PP-OCRv6_tiny_det", "text_recognition_model_name": "PP-OCRv6_tiny_rec",
               "text_detection_model_dir": folders["PP-OCRv6_tiny_det"], "text_recognition_model_dir": folders["PP-OCRv6_tiny_rec"],
               "use_doc_orientation_classify": False, "use_doc_unwarping": False, "use_textline_orientation": False,
               "text_recognition_batch_size": 1, "text_det_limit_side_len": 960, "text_det_limit_type": "max", "text_rec_score_thresh": 0.0}
    model_started = time.perf_counter()
    engine = PaddleEngine(PaddleOCR(**options))
    initialization = {"import_seconds": round(import_seconds, 4), "model_load_seconds": round(time.perf_counter() - model_started, 4)}
    settings = {"models": model_manifest["models"], "versions": versions,
                "options": {key: value for key, value in options.items() if not key.endswith("_dir")}, "normalization": "paddle_regions_v1"}
    summary = execute(args.sample, args.models, args.output, args.cache, engine, settings, initialization, args.limit)
    print(json.dumps(summary, ensure_ascii=False, indent=2))
    if summary["outcomes"].get("ocr_error") or summary["outcomes"].get("not_attempted"):
        raise SystemExit(1)


if __name__ == "__main__":
    main()
