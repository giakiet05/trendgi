"""Recognize frozen Paddle text regions with VietOCR and produce an offline comparison."""

from __future__ import annotations

import argparse
from collections import Counter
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
import unicodedata

from main import cache_key

LOGGER = logging.getLogger("vietocr_comparison")


class LineRecognizer(Protocol):
    """Read an in-memory RGB text-line crop without accessing external resources."""

    def predict(self, image: object, return_prob: bool = True) -> tuple[str, float]:
        """Return recognized text and an engine score; propagate inference failures."""


def crop_region(image: object, polygon: list[list[float]]) -> object:
    """Rectify a Paddle-ordered quadrilateral into a PIL crop; reject invalid/outside geometry and rotate tall crops."""
    import cv2
    import numpy as np
    from PIL import Image

    points = np.asarray(polygon, dtype=np.float32)
    if points.shape != (4, 2) or not np.isfinite(points).all():
        raise ValueError("Expected four finite text-region corners")
    if points[:, 0].min() < 0 or points[:, 1].min() < 0 or points[:, 0].max() > image.width or points[:, 1].max() > image.height:
        raise ValueError("Text region falls outside the archived image")
    width = int(max(np.linalg.norm(points[0] - points[1]), np.linalg.norm(points[2] - points[3])))
    height = int(max(np.linalg.norm(points[0] - points[3]), np.linalg.norm(points[1] - points[2])))
    if width < 2 or height < 2 or width * height > 25_000_000 or abs(cv2.contourArea(points)) < 1:
        raise ValueError("Text region has invalid dimensions or area")
    target = np.float32([[0, 0], [width, 0], [width, height], [0, height]])
    matrix = cv2.getPerspectiveTransform(points, target)
    crop = cv2.warpPerspective(np.asarray(image.convert("RGB")), matrix, (width, height),
                               flags=cv2.INTER_CUBIC, borderMode=cv2.BORDER_REPLICATE)
    # Match Paddle's usual line-crop convention, without adding context from outside the detected region.
    if height / width >= 1.5:
        crop = np.rot90(crop)
    return Image.fromarray(crop)


def normalize_for_cer(text: str) -> str:
    """Normalize NFC, case and whitespace for CER; retain Vietnamese accents, punctuation and words."""
    return " ".join(unicodedata.normalize("NFC", text).casefold().split())


def edit_distance(reference: str, prediction: str) -> int:
    """Return Levenshtein character edits with linear row storage; allow insertion/deletion/substitution."""
    previous = list(range(len(prediction) + 1))
    for row, expected in enumerate(reference, 1):
        current = [row]
        for column, observed in enumerate(prediction, 1):
            current.append(min(current[-1] + 1, previous[column] + 1,
                               previous[column - 1] + (expected != observed)))
        previous = current
    return previous[-1]


def evaluate(rows: list[dict], labels: dict) -> dict:
    """Compare manually transcribed frozen regions for both engines; fail on missing/duplicate labels or image mismatch."""
    by_identity = {(row["source"], row["external_id"]): row for row in rows}
    details, seen = [], set()
    totals = {"paddle": 0, "vietocr": 0}
    characters = 0
    for label in labels["regions"]:
        identity = (label["source"], label["external_id"], label["region_index"])
        if identity in seen:
            raise ValueError("Duplicate reference label")
        seen.add(identity)
        row = by_identity[identity[:2]]
        if row["storage"]["sha256"] != label["image_sha256"]:
            raise ValueError("Reference label image hash mismatch")
        region = row["regions"][identity[2]]
        if row["status"] != "success":
            raise ValueError("Labeled OCR result was not completed")
        reference = normalize_for_cer(label["reference"])
        if not reference:
            raise ValueError("Reference text must be nonempty")
        detail = {**label, "reference_characters": len(reference)}
        characters += len(reference)
        for engine, text in (("paddle", region["paddle_text"]), ("vietocr", region["text"])):
            errors = edit_distance(reference, normalize_for_cer(text))
            totals[engine] += errors
            detail[engine] = {"text": text, "edits": errors, "cer": errors / len(reference)}
        details.append(detail)
    return {"scope": labels["scope"], "normalization": "NFC, casefold, collapsed whitespace; accents retained",
            "labeled_regions": len(details), "reference_characters": characters,
            "engines": {name: {"edits": edits, "cer": edits / characters if characters else None} for name, edits in totals.items()},
            "regions": details}


def write_comparison(rows: list[dict], output: Path, image_root: Path) -> None:
    """Write escaped image/region/Paddle/VietOCR comparison HTML using local image references only."""
    cards = []
    for row in rows:
        relative = os.path.relpath(image_root / row["image_path"], output)
        boxes, lines = [], []
        for index, region in enumerate(row["regions"]):
            polygon = region["polygon"]
            points = " ".join(f"{x},{y}" for x, y in polygon)
            boxes.append(f'<polygon points="{escape(points)}"/><text x="{polygon[0][0]}" y="{polygon[0][1]}">{index}</text>')
            lines.append(f'<tr><td>{index}</td><td>{escape(region["paddle_text"])}</td><td>{escape(region["text"])}</td></tr>')
        cards.append(f'''<article><h2>{escape(row['source'])} · {escape(str(row['external_id']))}</h2>
<p>{escape(row['status'])} · {row.get('ocr_seconds', 0):.3f}s · cache={row.get('cache_hit', False)}</p>
<details><summary>Original title / caption</summary><pre>{escape((row.get('title') or '') + chr(10) + (row.get('caption') or ''))}</pre></details>
<div class="columns"><div class="image"><img loading="lazy" src="{escape(relative, quote=True)}" alt="Archived source image">
<svg viewBox="0 0 {row.get('width', 1)} {row.get('height', 1)}" preserveAspectRatio="none">{''.join(boxes)}</svg></div>
<div><table><thead><tr><th>Region</th><th>Paddle tiny</th><th>VietOCR seq2seq</th></tr></thead><tbody>{''.join(lines)}</tbody></table></div></div></article>''')
    html = '''<!doctype html><html lang="vi"><meta charset="utf-8"><title>Paddle / VietOCR comparison</title>
<style>body{font:16px system-ui;margin:24px;background:#f5f6f8;color:#172033}article{background:white;padding:20px;margin:24px 0;border-radius:12px}.columns{display:grid;grid-template-columns:minmax(240px,38%) minmax(0,1fr);gap:24px}.image{position:relative;align-self:start}.image img{display:block;width:100%;height:auto}.image svg{position:absolute;inset:0;width:100%;height:100%;pointer-events:none}polygon{fill:none;stroke:#ef4444;stroke-width:2}svg text{fill:#ef4444;font-size:18px}table{border-collapse:collapse;width:100%;table-layout:fixed}th,td{border:1px solid #d0d5dd;text-align:left;vertical-align:top;padding:9px;overflow-wrap:anywhere}th:first-child{width:45px}pre{white-space:pre-wrap}h2{overflow-wrap:anywhere}@media(max-width:900px){.columns{grid-template-columns:1fr}}</style>
<h1>Paddle tiny → VietOCR · same frozen regions</h1><p>Region numbers start at zero. Both engines read the same detected regions; missed detections remain missed. Scores are not calibrated across engines. Vietnamese line reader on mixed-language images may produce plausible but incorrect text.</p>'''
    (output / "review.html").write_text(html + "".join(cards) + "</html>", encoding="utf-8")


def execute(baseline: Path, sample: Path, output: Path, cache: Path, recognizer: LineRecognizer,
            settings: dict, initialization: dict, labels: Path | None = None, limit: int | None = None) -> dict:
    """Run fixed-region inference with verified images/cache; preserve per-image failures and write comparison/evaluation artifacts."""
    from PIL import Image

    output.mkdir(parents=True, exist_ok=False)
    cache.mkdir(parents=True, exist_ok=True)
    originals = [json.loads(line) for line in baseline.read_text().splitlines()]
    if limit is not None:
        originals = originals[:limit]
    settings = {**settings, "baseline_sha256": hashlib.sha256(baseline.read_bytes()).hexdigest()}
    rows, timings = [], []
    failures = 0
    started = time.perf_counter()
    with (output / "results.jsonl").open("x", encoding="utf-8") as stream:
        for original in originals:
            row = {**original, "regions": [], "text": None, "ocr_seconds": 0.0, "cache_hit": False}
            try:
                if failures >= 2:
                    row["status"] = "not_attempted"
                elif original["status"] not in ("success", "no_text_detected"):
                    row["status"] = "baseline_unavailable"
                else:
                    path = sample.parent / original["image_path"]
                    if hashlib.sha256(path.read_bytes()).hexdigest() != original["storage"]["sha256"]:
                        raise ValueError("Archived image checksum mismatch")
                    key = cache_key(original["storage"]["sha256"], settings)
                    cached = cache / f"{key}.json"
                    if cached.is_file():
                        saved = json.loads(cached.read_text())
                        if saved["key"] != key or saved["settings"] != settings:
                            raise ValueError("VietOCR cache configuration mismatch")
                        row["regions"], row["cache_hit"] = saved["regions"], True
                    else:
                        image_started = time.perf_counter()
                        with Image.open(path) as image:
                            image = image.convert("RGB")
                            for region in original["regions"]:
                                text, score = recognizer.predict(crop_region(image, region["polygon"]), return_prob=True)
                                if not isinstance(text, str) or not math.isfinite(float(score)) or not 0 <= float(score) <= 1:
                                    raise ValueError("Invalid VietOCR text or score")
                                row["regions"].append({"text": text, "score": float(score), "polygon": region["polygon"],
                                                       "paddle_text": region["text"], "paddle_score": region["score"]})
                        elapsed = time.perf_counter() - image_started
                        row["ocr_seconds"] = round(elapsed, 4)
                        if original["regions"]:
                            timings.append(elapsed)
                        cached.write_text(json.dumps({"key": key, "settings": settings, "regions": row["regions"]}, ensure_ascii=False, allow_nan=False))
                    row["text"] = "\n".join(region["text"] for region in row["regions"] if region["text"].strip())
                    row["status"] = "success" if row["text"] else "no_text_detected"
                    failures = 0
            except Exception as error:
                row.update(status="ocr_error", error_type=type(error).__name__)
                failures += 1
                LOGGER.exception("stage=vietocr_image source=%s item_id=%s", row["source"], row["external_id"])
            rows.append(row)
            stream.write(json.dumps(row, ensure_ascii=False, allow_nan=False) + "\n")
            stream.flush()
            LOGGER.info("stage=vietocr_image source=%s item_id=%s status=%s regions=%d seconds=%.4f", row["source"], row["external_id"], row["status"], len(row["regions"]), row["ocr_seconds"])
    write_comparison(rows, output, sample.parent)
    summary = {"settings": settings, "initialization": initialization, "selected": len(rows),
               "outcomes": dict(Counter(row["status"] for row in rows)),
               "cache_hits": sum(row["cache_hit"] for row in rows), "inferred_images": len(timings),
               "regions": sum(len(row["regions"]) for row in rows), "ocr_seconds_total": round(sum(timings), 4),
               "ocr_seconds_median": round(statistics.median(timings), 4) if timings else None,
               "processing_seconds": round(time.perf_counter() - started, 4),
               "process_peak_rss_mib": round(resource.getrusage(resource.RUSAGE_SELF).ru_maxrss / 1024, 2)}
    if labels is not None:
        evaluation = evaluate(rows, json.loads(labels.read_text()))
        evaluation["labels_sha256"] = hashlib.sha256(labels.read_bytes()).hexdigest()
        (output / "evaluation.json").write_text(json.dumps(evaluation, ensure_ascii=False, indent=2) + "\n")
        summary["manual_evaluation"] = {key: value for key, value in evaluation.items() if key != "regions"}
    (output / "summary.json").write_text(json.dumps(summary, ensure_ascii=False, indent=2) + "\n")
    return summary


def main() -> None:
    """Verify frozen model assets, initialize CPU-only VietOCR and run offline; exit nonzero on uncompleted inference."""
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--baseline", type=Path, default=Path("output/sample-20261105/results.jsonl"))
    parser.add_argument("--sample", type=Path, default=Path("data/sample-20261105/sample.json"))
    parser.add_argument("--model", type=Path, default=Path("data/vietocr-model"))
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--cache", type=Path, default=Path("data/vietocr-cache"))
    parser.add_argument("--labels", type=Path)
    parser.add_argument("--limit", type=int)
    args = parser.parse_args()
    if args.limit is not None and args.limit < 1:
        parser.error("limit must be positive")
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
    model_manifest = json.loads((args.model / "manifest.json").read_text())
    for file in model_manifest["files"]:
        if hashlib.sha256((args.model / file["file"]).read_bytes()).hexdigest() != file["sha256"]:
            raise ValueError("VietOCR model asset hash mismatch")
    imported = time.perf_counter()
    import torch
    import yaml
    from vietocr.tool.predictor import Predictor

    torch.set_num_threads(2)
    torch.set_num_interop_threads(1)
    import_seconds = time.perf_counter() - imported
    config = yaml.safe_load((args.model / "cpu.yml").read_text())
    config["weights"] = str(args.model / "vgg_seq2seq.pth")
    started = time.perf_counter()
    recognizer = Predictor(config)
    initialization = {"import_seconds": round(import_seconds, 4), "model_load_seconds": round(time.perf_counter() - started, 4)}
    settings = {"model": model_manifest, "versions": {name: importlib.metadata.version(name) for name in ("torch", "torchvision", "vietocr", "numpy", "Pillow")},
                "crop": "paddle-ordered-quadrilateral-cubic-tall-rotate-v1", "threads": 2, "interop_threads": 1,
                "beamsearch": False, "device": "cpu", "normalization": "raw-engine-text-v1"}
    summary = execute(args.baseline, args.sample, args.output, args.cache, recognizer, settings, initialization, args.labels, args.limit)
    print(json.dumps(summary, ensure_ascii=False, indent=2))
    if any(summary["outcomes"].get(status) for status in ("ocr_error", "not_attempted", "baseline_unavailable")):
        raise SystemExit(1)


if __name__ == "__main__":
    main()
