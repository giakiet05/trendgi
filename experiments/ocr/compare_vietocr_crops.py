"""Rerun frozen-region VietOCR while preserving and displaying the exact PIL crops passed to the recognizer."""

from __future__ import annotations

import argparse
import hashlib
from html import escape
import importlib.metadata
import json
import logging
import os
from pathlib import Path
import time

from compare_vietocr import LineRecognizer, execute


class CropRecorder:
    """Record exact inference crop pixels around an injected recognizer without changing cropping or recognition behavior."""

    def __init__(self, recognizer: LineRecognizer, output: Path):
        """Retain the caller's recognizer/output and initialize ordered observations; do not create the output directory early."""
        self.recognizer = recognizer
        self.output = output
        self.observations: list[dict] = []

    def predict(self, image: object, return_prob: bool = True) -> tuple[str, float]:
        """Save lossless RGB crop pixels immediately before forwarding the same image object; propagate IO/inference errors or mutations."""
        if image.mode != "RGB":
            raise ValueError("Expected the existing crop helper to produce RGB pixels")
        relative = Path("crops") / f"{len(self.observations):04d}.png"
        path = self.output / relative
        path.parent.mkdir(exist_ok=True)
        pixel_hash = hashlib.sha256(image.tobytes()).hexdigest()
        with path.open("xb") as stream:
            image.save(stream, format="PNG")
        metadata = {"path": str(relative), "width": image.width, "height": image.height, "mode": image.mode,
                    "png_sha256": hashlib.sha256(path.read_bytes()).hexdigest(), "rgb_sha256": pixel_hash,
                    "stage": "Exact RGB PIL crop passed to Predictor.predict, before VietOCR internal resize"}
        text, score = self.recognizer.predict(image, return_prob=return_prob)
        if hashlib.sha256(image.tobytes()).hexdigest() != pixel_hash:
            raise ValueError("Recognizer unexpectedly mutated its PIL crop")
        self.observations.append({"crop": metadata, "text": text, "score": float(score)})
        return text, score


def attach_crops(rows: list[dict], observations: list[dict]) -> list[dict]:
    """Attach capture metadata in inference order without modifying supplied records; reject missing or misaligned observations."""
    if sum(len(row["regions"]) for row in rows) != len(observations):
        raise ValueError("Captured crop count does not match recognized regions")
    captures = iter(observations)
    enriched = []
    for row in rows:
        regions = []
        for index, region in enumerate(row["regions"]):
            capture = next(captures)
            if region["text"] != capture["text"] or region["score"] != capture["score"]:
                raise ValueError("Captured crop prediction does not match its region")
            regions.append({**region, "region_index": index, "crop": capture["crop"]})
        enriched.append({**row, "regions": regions})
    return enriched


def write_crop_review(rows: list[dict], output: Path, image_root: Path) -> None:
    """Write escaped original-image/quad/crop/text comparisons; link lossless crops at native resolution without altering saved pixels."""
    cards, navigation = [], []
    for item_index, row in enumerate(rows):
        identity = f"{row['source']} · {row['external_id']}"
        navigation.append(f'<a href="#image-{item_index}">{item_index + 1}. {escape(row["source"])}</a>')
        relative = os.path.relpath(image_root / row["image_path"], output)
        polygons, lines = [], []
        for region in row["regions"]:
            index, polygon, crop = region["region_index"], region["polygon"], region["crop"]
            points = " ".join(f"{x},{y}" for x, y in polygon)
            polygons.append(f'<polygon points="{escape(points)}"/><text x="{polygon[0][0]}" y="{polygon[0][1]}">{index}</text>')
            source = escape(crop["path"], quote=True)
            lines.append(f'''<tr><td>{index}</td><td class="crop-cell"><a href="{source}" target="_blank" rel="noopener"><img class="crop" loading="lazy" src="{source}" alt="Exact crop for region {index}"></a><small>{crop['width']} × {crop['height']} px · click for original size</small></td><td>{escape(region['paddle_text'])}</td><td>{escape(region['text'])}</td></tr>''')
        table = (f'<div class="table"><table><thead><tr><th>#</th><th>Exact crop passed to VietOCR</th><th>Paddle tiny</th><th>VietOCR seq2seq</th></tr></thead><tbody>{"".join(lines)}</tbody></table></div>'
                 if lines else '<p>No Paddle regions were available for this image. No crops were sent to VietOCR.</p>')
        cards.append(f'''<article id="image-{item_index}"><h2>{item_index + 1}. {escape(identity)}</h2><p>{escape(row['status'])} · {len(row['regions'])} regions · {row.get('ocr_seconds', 0):.3f}s</p>
<details><summary>Original title / caption</summary><pre>{escape((row.get('title') or '') + chr(10) + (row.get('caption') or ''))}</pre></details>
<div class="columns"><div class="image"><a href="{escape(relative, quote=True)}" target="_blank" rel="noopener"><img loading="lazy" src="{escape(relative, quote=True)}" alt="Original archived image"></a><svg viewBox="0 0 {row.get('width', 1)} {row.get('height', 1)}" preserveAspectRatio="none">{''.join(polygons)}</svg></div><div>{table}</div></div></article>''')
    html = '''<!doctype html><html lang="vi"><meta charset="utf-8"><title>VietOCR crop inspection</title>
<style>body{font:16px system-ui;margin:24px;background:#f5f6f8;color:#172033}article{background:white;padding:20px;margin:24px 0;border-radius:12px}.columns{display:grid;grid-template-columns:minmax(220px,30%) minmax(0,1fr);gap:20px}.image{position:relative;align-self:start}.image img{display:block;width:100%;height:auto}.image svg{position:absolute;inset:0;width:100%;height:100%;pointer-events:none}polygon{fill:none;stroke:#ef4444;stroke-width:2}svg text{fill:#ef4444;font-size:18px;font-weight:700;paint-order:stroke;stroke:white;stroke-width:2}.table{overflow-x:auto}table{border-collapse:collapse;width:100%;min-width:760px;table-layout:fixed}th,td{border:1px solid #d0d5dd;padding:10px;vertical-align:top;text-align:left;overflow-wrap:anywhere}th:first-child{width:28px}th:nth-child(2){width:42%}.crop-cell{background:#e5e7eb}.crop{display:block;max-width:100%;height:auto;margin:4px 0 10px}small{font-size:12px;color:#475467}pre{white-space:pre-wrap;overflow-wrap:anywhere}nav{display:flex;flex-wrap:wrap;gap:10px}h2{overflow-wrap:anywhere}@media(max-width:1000px){.columns{grid-template-columns:1fr}.image{max-width:600px}}</style>
<h1>VietOCR · inspect the actual crops</h1><p>Left: original image with numbered Paddle quadrilaterals. Right: the exact lossless crop supplied to VietOCR and its recognized text. Region indices start at zero within each image. Click a crop to inspect native pixels.</p><p>These crops are recorded after perspective correction/optional tall-crop rotation, before VietOCR resizes them internally. Model configuration remains unchanged: height 32 px, width constrained to 32–512 px. No OCR cache is reused in this run.</p>'''
    (output / "review.html").write_text(html + "<nav>" + "".join(navigation) + "</nav>" + "".join(cards) + "</html>", encoding="utf-8")


def run_review(baseline: Path, sample: Path, output: Path, recognizer: LineRecognizer, settings: dict,
               initialization: dict, labels: Path | None = None) -> dict:
    """Rerun all frozen regions with a fresh per-run cache, then attach captured crops and write a new review; fail on incomplete inference."""
    recorder = CropRecorder(recognizer, output)
    summary = execute(baseline, sample, output, output / "cache", recorder, settings, initialization, labels)
    if any(summary["outcomes"].get(status) for status in ("ocr_error", "not_attempted", "baseline_unavailable")):
        raise RuntimeError("Crop inspection inference did not complete; per-image errors are saved in the new output")
    rows = [json.loads(line) for line in (output / "results.jsonl").read_text().splitlines()]
    enriched = attach_crops(rows, recorder.observations)
    (output / "results.jsonl").write_text("".join(json.dumps(row, ensure_ascii=False, allow_nan=False) + "\n" for row in enriched))
    (output / "crop-manifest.json").write_text(json.dumps(recorder.observations, ensure_ascii=False, indent=2) + "\n")
    write_crop_review(enriched, output, sample.parent)
    summary["crop_review"] = {"saved_crops": len(recorder.observations), "inference_rerun": True,
                              "crop_png_bytes": sum((output / record["crop"]["path"]).stat().st_size for record in recorder.observations),
                              "stage": "PIL input to VietOCR before internal resize", "original_crop_function_unchanged": True}
    (output / "summary.json").write_text(json.dumps(summary, ensure_ascii=False, indent=2) + "\n")
    return summary


def main() -> None:
    """Verify existing local model assets and run an isolated CPU crop-inspection experiment without modifying earlier outputs."""
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--baseline", type=Path, default=Path("output/sample-20261105/results.jsonl"))
    parser.add_argument("--sample", type=Path, default=Path("data/sample-20261105/sample.json"))
    parser.add_argument("--model", type=Path, default=Path("data/vietocr-model"))
    parser.add_argument("--labels", type=Path, default=Path("reference-regions-20261105.json"))
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
    manifest = json.loads((args.model / "manifest.json").read_text())
    for file in manifest["files"]:
        if hashlib.sha256((args.model / file["file"]).read_bytes()).hexdigest() != file["sha256"]:
            raise ValueError("VietOCR model asset checksum mismatch")
    started = time.perf_counter()
    import torch
    import yaml
    from vietocr.tool.predictor import Predictor

    torch.set_num_threads(2)
    torch.set_num_interop_threads(1)
    import_seconds = time.perf_counter() - started
    config = yaml.safe_load((args.model / "cpu.yml").read_text())
    config["weights"] = str(args.model / "vgg_seq2seq.pth")
    started = time.perf_counter()
    recognizer = Predictor(config)
    initialization = {"import_seconds": round(import_seconds, 4), "model_load_seconds": round(time.perf_counter() - started, 4)}
    settings = {"model": manifest, "versions": {name: importlib.metadata.version(name) for name in ("torch", "torchvision", "vietocr", "numpy", "Pillow")},
                "crop": "paddle-ordered-quadrilateral-cubic-tall-rotate-v1", "threads": 2, "interop_threads": 1,
                "beamsearch": False, "device": "cpu", "normalization": "raw-engine-text-v1"}
    print(json.dumps(run_review(args.baseline, args.sample, args.output, recognizer, settings, initialization, args.labels), ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
