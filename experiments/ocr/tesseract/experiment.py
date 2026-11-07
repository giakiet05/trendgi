"""Compare isolated Tesseract whole-image and fixed-region OCR against frozen Paddle/VietOCR results."""

from __future__ import annotations

import argparse
from collections import Counter
import csv
import hashlib
from html import escape
import io
import json
import logging
import math
import os
from pathlib import Path
import resource
import subprocess
import time
from typing import Callable

from compare_vietocr import crop_region, edit_distance, normalize_for_cer
from main import cache_key

LOGGER = logging.getLogger("tesseract_experiment")
MODES = ("full_image", "fixed_regions")
PREPROCESSING = {"full_image": "RGB original pixels", "fixed_regions": "same Paddle quadrilateral crop; upscale to at least 48px height, at most 4x; 10px white border"}


def parse_tsv(output: str) -> dict:
    """Parse word-level Tesseract TSV into ordered lines/word boxes; reject malformed schema or scores instead of treating them as empty OCR."""
    reader = csv.DictReader(io.StringIO(output), delimiter="\t", quoting=csv.QUOTE_NONE)
    required = {"level", "page_num", "block_num", "par_num", "line_num", "left", "top", "width", "height", "conf", "text"}
    if reader.fieldnames is None or not required.issubset(reader.fieldnames):
        raise ValueError("Missing Tesseract TSV columns")
    lines, words = {}, []
    for row in reader:
        if int(row["level"]) != 5 or not row["text"].strip():
            continue
        confidence = float(row["conf"])
        box = [int(row[key]) for key in ("left", "top", "width", "height")]
        if not math.isfinite(confidence) or not 0 <= confidence <= 100 or min(box) < 0:
            raise ValueError("Invalid Tesseract word score or box")
        line = tuple(int(row[key]) for key in ("page_num", "block_num", "par_num", "line_num"))
        lines.setdefault(line, []).append(row["text"])
        words.append({"text": row["text"], "confidence_0_100": confidence, "box_xywh": box})
    return {"text": "\n".join(" ".join(words) for words in lines.values()), "words": words,
            "mean_word_confidence_0_100": sum(word["confidence_0_100"] for word in words) / len(words) if words else None,
            "word_coordinates": "Tesseract input image pixels, not original image coordinates for cropped regions"}


class TesseractEngine:
    """Run bounded offline CLI inference with an injectable subprocess boundary and local language models."""

    def __init__(self, models: Path, runner: Callable = subprocess.run):
        """Retain the model directory and command runner without spawning a process."""
        self.models, self.runner = models, runner

    def recognize(self, image: object, psm: int) -> dict:
        """Return parsed TSV from one RGB PIL image; propagate timeout, failed process, invalid UTF-8 or schema errors."""
        payload = io.BytesIO()
        image.convert("RGB").save(payload, format="PNG")
        command = ["tesseract", "stdin", "stdout", "--tessdata-dir", str(self.models),
                   "-l", "vie+eng", "--oem", "1", "--psm", str(psm), "--dpi", "300",
                   "-c", "tessedit_create_tsv=1"]
        completed = self.runner(command, input=payload.getvalue(), stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                                check=True, timeout=30)
        return parse_tsv(completed.stdout.decode("utf-8"))


def prepare_crop(image: object, polygon: list) -> object:
    """Rectify a frozen Paddle region, upscale small text within a fixed budget, and add a white border without writing image files."""
    from PIL import Image, ImageOps

    crop = crop_region(image, polygon)
    scale = min(4.0, max(1.0, 48 / crop.height))
    if scale > 1:
        crop = crop.resize((round(crop.width * scale), round(crop.height * scale)), Image.Resampling.LANCZOS)
    return ImageOps.expand(crop, border=10, fill="white")


def run_mode(image: object, original: dict, mode: str, engine: object, cache: Path, settings: dict) -> dict:
    """Compute or reuse one mode for one verified image; preserve all frozen region identities and cache only completed results."""
    key = cache_key(original["storage"]["sha256"], {**settings, "mode": mode})
    path = cache / f"{key}.json"
    if path.exists():
        payload = json.loads(path.read_text())
        if payload["key"] != key or payload["settings"] != settings or payload["mode"] != mode:
            raise ValueError("Tesseract cache metadata mismatch")
        return {**payload["result"], "cache_hit": True, "seconds": 0.0}
    started = time.perf_counter()
    if mode == "full_image":
        result = {**engine.recognize(image, 11), "regions": []}
    elif mode == "fixed_regions":
        regions = []
        for index, region in enumerate(original["regions"]):
            observed = engine.recognize(prepare_crop(image, region["polygon"]), 7)
            regions.append({**observed, "region_index": index, "polygon": region["polygon"], "paddle_text": region["text"]})
        result = {"regions": regions, "text": "\n".join(region["text"] for region in regions if region["text"].strip())}
    else:
        raise ValueError("Unknown OCR comparison mode")
    result.update(status="success" if result["text"] else "no_text_detected", cache_hit=False,
                  seconds=round(time.perf_counter() - started, 4),
                  native_calls=1 if mode == "full_image" else len(original["regions"]))
    path.write_text(json.dumps({"key": key, "settings": settings, "mode": mode, "result": result}, ensure_ascii=False, allow_nan=False))
    return result


def evaluate(rows: list[dict], vietocr: list[dict], labels: dict) -> dict:
    """Compute accent-sensitive CER on the preexisting provisional labels for three readers using exactly aligned regions."""
    records = {(row["source"], row["external_id"]): row for row in rows}
    others = {(row["source"], row["external_id"]): row for row in vietocr}
    totals, characters, details, seen = Counter(), 0, [], set()
    for label in labels["regions"]:
        identity = (label["source"], label["external_id"])
        index = label["region_index"]
        if (*identity, index) in seen:
            raise ValueError("Duplicate reference region")
        seen.add((*identity, index))
        row, previous = records[identity], others[identity]
        if row["storage"]["sha256"] != label["image_sha256"] or previous["storage"]["sha256"] != label["image_sha256"]:
            raise ValueError("Reference image identity mismatch")
        if row["fixed_regions"]["status"] not in ("success", "no_text_detected") or previous["status"] not in ("success", "no_text_detected"):
            raise ValueError("Labeled image inference was not completed")
        region = row["fixed_regions"]["regions"][index]
        other = previous["regions"][index]
        if region["polygon"] != other["polygon"] or region["paddle_text"] != other["paddle_text"]:
            raise ValueError("Reader comparisons use different frozen regions")
        reference = normalize_for_cer(label["reference"])
        if not reference:
            raise ValueError("Empty reference text")
        characters += len(reference)
        detail = {**label}
        for name, text in (("paddle", region["paddle_text"]), ("vietocr", other["text"]), ("tesseract", region["text"])):
            edits = edit_distance(reference, normalize_for_cer(text))
            totals[name] += edits
            detail[name] = {"text": text, "edits": edits, "cer": edits / len(reference)}
        details.append(detail)
    return {"scope": labels["scope"], "labeled_regions": len(details), "reference_characters": characters,
            "normalization": "same NFC/casefold/whitespace normalization; accents and punctuation retained",
            "engines": {name: {"edits": totals[name], "cer": totals[name] / characters if characters else None}
                        for name in ("paddle", "vietocr", "tesseract")}, "regions": details,
            "full_image_cer": "not measured: reference labels describe frozen crops, not complete images"}


def write_review(rows: list[dict], vietocr: list[dict], output: Path, image_root: Path, evaluation: dict | None) -> None:
    """Write a self-contained comparison page with local original images and escaped text from all readers."""
    previous = {(row["source"], row["external_id"]): row for row in vietocr}
    cards = []
    for row in rows:
        other = previous[(row["source"], row["external_id"])]
        boxes, lines = [], []
        for region in row["fixed_regions"].get("regions", []):
            index, polygon = region["region_index"], region["polygon"]
            points = " ".join(f"{x},{y}" for x, y in polygon)
            boxes.append(f'<polygon points="{escape(points)}"/><text x="{polygon[0][0]}" y="{polygon[0][1]}">{index}</text>')
            lines.append(f'<tr><td>{index}</td><td>{escape(region["paddle_text"])}</td><td>{escape(other["regions"][index]["text"])}</td><td>{escape(region["text"])}</td></tr>')
        relative = os.path.relpath(image_root / row["image_path"], output)
        cards.append(f'''<article><h2>{escape(row['source'])} · {escape(str(row['external_id']))}</h2>
<p>Whole image: {escape(row['full_image']['status'])} · fixed regions: {escape(row['fixed_regions']['status'])}</p>
<details><summary>Original title / caption</summary><pre>{escape((row.get('title') or '') + chr(10) + (row.get('caption') or ''))}</pre></details>
<div class="columns"><div class="image"><img loading="lazy" src="{escape(relative, quote=True)}" alt="Archived source image">
<svg viewBox="0 0 {row.get('width', 1)} {row.get('height', 1)}" preserveAspectRatio="none">{''.join(boxes)}</svg></div>
<div><h3>Same frozen regions · three readers</h3><div class="table"><table><tr><th>#</th><th>Paddle tiny</th><th>VietOCR</th><th>Tesseract best</th></tr>{''.join(lines)}</table></div>
<h3>Tesseract alone · whole image · PSM 11</h3><pre>{escape(row['full_image'].get('text') or '[No recognized text]')}</pre></div></div></article>''')
    scores = ""
    if evaluation is not None:
        scores = " · ".join(f"{name}: CER {value['cer']:.2%}" for name, value in evaluation["engines"].items())
    html = '''<!doctype html><html lang="vi"><meta charset="utf-8"><title>Tesseract / VietOCR / Paddle</title>
<style>body{font:16px system-ui;background:#f5f6f8;color:#172033;margin:24px}article{background:#fff;padding:20px;margin:24px 0;border-radius:12px}.columns{display:grid;grid-template-columns:minmax(240px,32%) minmax(0,1fr);gap:20px}.image{position:relative;align-self:start}.image img{width:100%;height:auto;display:block}.image svg{position:absolute;inset:0;width:100%;height:100%;pointer-events:none}polygon{fill:none;stroke:#ef4444;stroke-width:2}svg text{fill:#ef4444;font-size:18px}table{border-collapse:collapse;width:100%;min-width:560px;table-layout:fixed}td,th{border:1px solid #d0d5dd;padding:8px;vertical-align:top;text-align:left;overflow-wrap:anywhere}th:first-child{width:30px}.table{overflow-x:auto}pre{white-space:pre-wrap;overflow-wrap:anywhere;background:#f1f3f6;padding:12px}h2{overflow-wrap:anywhere}@media(max-width:1000px){.columns{grid-template-columns:1fr}}</style>
<h1>Tesseract best · Vietnamese + English</h1><p>Original 30-image sample. Region indices start at zero. The table compares fixed Paddle regions; whole-image OCR is a separate end-to-end observation. CER uses only 14 provisional reference lines, not overall dataset accuracy.</p>'''
    (output / "review.html").write_text(html + f"<p>{escape(scores)}</p>" + "".join(cards) + "</html>", encoding="utf-8")


def execute(baseline: Path, vietocr: Path, sample: Path, output: Path, cache: Path, engine: object,
            settings: dict, labels: Path | None = None, limit: int | None = None) -> dict:
    """Run independent full-image/fixed-region observations, preserve failures, and write new artifacts without modifying old inputs."""
    from PIL import Image

    output.mkdir(parents=True, exist_ok=False)
    cache.mkdir(parents=True, exist_ok=True)
    originals = [json.loads(line) for line in baseline.read_text().splitlines()]
    previous = [json.loads(line) for line in vietocr.read_text().splitlines()]
    if limit is not None:
        originals = originals[:limit]
    settings = {**settings, "baseline_sha256": hashlib.sha256(baseline.read_bytes()).hexdigest()}
    rows, failures = [], Counter()
    started = time.perf_counter()
    with (output / "results.jsonl").open("x", encoding="utf-8") as stream:
        for original in originals:
            row = {key: value for key, value in original.items() if key not in ("regions", "text", "cache_hit", "ocr_seconds", "cache_key", "status")}
            image = None
            try:
                path = sample.parent / original["image_path"]
                if hashlib.sha256(path.read_bytes()).hexdigest() != original["storage"]["sha256"]:
                    raise ValueError("Archived image checksum mismatch")
                with Image.open(path) as source:
                    image = source.convert("RGB")
            except Exception as error:
                LOGGER.exception("stage=image_read source=%s item_id=%s", row["source"], row["external_id"])
                for mode in MODES:
                    row[mode] = {"status": "image_error", "error_type": type(error).__name__, "text": None, "regions": []}
            if image is not None:
                for mode in MODES:
                    if failures[mode] >= 2:
                        row[mode] = {"status": "not_attempted", "reason": "consecutive_ocr_errors", "regions": []}
                        continue
                    try:
                        row[mode] = run_mode(image, original, mode, engine, cache, settings)
                        failures[mode] = 0
                    except Exception as error:
                        failures[mode] += 1
                        row[mode] = {"status": "ocr_error", "error_type": type(error).__name__, "regions": []}
                        LOGGER.exception("stage=tesseract source=%s item_id=%s mode=%s", row["source"], row["external_id"], mode)
                image.close()
            rows.append(row)
            stream.write(json.dumps(row, ensure_ascii=False, allow_nan=False) + "\n")
            stream.flush()
            LOGGER.info("stage=tesseract_image source=%s item_id=%s full=%s fixed=%s seconds=%.3f",
                        row["source"], row["external_id"], row["full_image"]["status"], row["fixed_regions"]["status"],
                        sum(row[mode].get("seconds", 0) for mode in MODES))
    summary = {"settings": settings, "selected": len(rows), "processing_seconds": round(time.perf_counter() - started, 4),
               "python_peak_rss_mib": round(resource.getrusage(resource.RUSAGE_SELF).ru_maxrss / 1024, 2),
               "largest_child_peak_rss_mib": round(resource.getrusage(resource.RUSAGE_CHILDREN).ru_maxrss / 1024, 2),
               "modes": {mode: {"outcomes": dict(Counter(row[mode]["status"] for row in rows)),
                                "cache_hits": sum(row[mode].get("cache_hit", False) for row in rows),
                                "native_calls": sum(row[mode].get("native_calls", 0) for row in rows if not row[mode].get("cache_hit")),
                                "seconds": round(sum(row[mode].get("seconds", 0) for row in rows), 4)} for mode in MODES}}
    peak = Path("/sys/fs/cgroup/memory.peak")
    if peak.exists():
        summary["container_peak_memory_mib_including_cache"] = round(int(peak.read_text()) / 1024 ** 2, 2)
    failed = any(row[mode]["status"] not in ("success", "no_text_detected") for row in rows for mode in MODES)
    evaluation = None
    if labels is not None and not failed:
        evaluation = evaluate(rows, previous, json.loads(labels.read_text()))
        evaluation["labels_sha256"] = hashlib.sha256(labels.read_bytes()).hexdigest()
        summary["manual_evaluation"] = {key: value for key, value in evaluation.items() if key != "regions"}
        (output / "evaluation.json").write_text(json.dumps(evaluation, ensure_ascii=False, indent=2) + "\n")
    write_review(rows, previous, output, sample.parent, evaluation)
    (output / "summary.json").write_text(json.dumps(summary, ensure_ascii=False, indent=2) + "\n")
    return summary


def main() -> None:
    """Verify frozen models, record engine settings and run the isolated experiment; exit nonzero if a mode fails."""
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--baseline", type=Path, default=Path("../output/sample-20261105/results.jsonl"))
    parser.add_argument("--vietocr", type=Path, default=Path("../output/vietocr-sample-20261105/results.jsonl"))
    parser.add_argument("--sample", type=Path, default=Path("../data/sample-20261105/sample.json"))
    parser.add_argument("--models", type=Path, default=Path("data/models-best"))
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--cache", type=Path, default=Path("output/cache"))
    parser.add_argument("--labels", type=Path)
    parser.add_argument("--limit", type=int)
    args = parser.parse_args()
    if args.limit is not None and args.limit < 1:
        parser.error("limit must be positive")
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
    manifest = json.loads((args.models / "manifest.json").read_text())
    for file in manifest["files"]:
        if hashlib.sha256((args.models / file["file"]).read_bytes()).hexdigest() != file["sha256"]:
            raise ValueError("Language model checksum mismatch")
    version = subprocess.run(["tesseract", "--version"], capture_output=True, text=True, check=True, timeout=10).stdout.splitlines()[0]
    settings = {"engine": version, "models": manifest, "language_order": "vie+eng", "oem": 1,
                "full_image_psm": 11, "fixed_region_psm": 7, "dpi_hint": 300, "threads": 2,
                "preprocessing": PREPROCESSING, "native_call_timeout_seconds": 30}
    result = execute(args.baseline, args.vietocr, args.sample, args.output, args.cache,
                     TesseractEngine(args.models), settings, args.labels, args.limit)
    print(json.dumps(result, ensure_ascii=False, indent=2))
    if any(status not in ("success", "no_text_detected") for mode in result["modes"].values() for status in mode["outcomes"]):
        raise SystemExit(1)


if __name__ == "__main__":
    main()
