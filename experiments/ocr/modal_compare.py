"""Run the deployed Modal OCR app on the frozen 05/11 sample and compare it with the CPU VietOCR run.

Read-only on the sample; writes one JSON report. Run from the repository root:
    uvx --with modal==1.6.4 python experiments/ocr/modal_compare.py --output experiments/ocr/output/modal-gpu-20261115
"""

from __future__ import annotations

import argparse
import json
import logging
import time
import unicodedata
from pathlib import Path

LOGGER = logging.getLogger("ocr_modal_compare")
ROOT = Path(__file__).resolve().parent


def normalize(text: str) -> str:
    """Normalize NFC, case and whitespace for CER, keeping accents (same rule as compare_vietocr.py)."""

    return " ".join(unicodedata.normalize("NFC", text).casefold().split())


def edit_distance(left: str, right: str) -> int:
    """Return the Levenshtein distance between two strings."""

    previous = list(range(len(right) + 1))
    for i, a in enumerate(left, start=1):
        current = [i]
        for j, b in enumerate(right, start=1):
            current.append(min(previous[j] + 1, current[j - 1] + 1, previous[j - 1] + (a != b)))
        previous = current
    return previous[-1]


def cer(reference: str, hypothesis: str) -> tuple[int, int]:
    """Return (edits, reference characters) after normalization."""

    reference, hypothesis = normalize(reference), normalize(hypothesis)
    return edit_distance(reference, hypothesis), len(reference)


def main() -> None:
    """Call the Modal app on every sampled image and write agreement and labeled-region CER."""

    import modal

    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--sample", type=Path, default=ROOT / "data/sample-20261105/sample.json")
    parser.add_argument("--cpu", type=Path, default=ROOT / "output/vietocr-sample-20261105/results.jsonl")
    parser.add_argument("--labels", type=Path, default=ROOT / "reference-regions-20261105.json")
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
    sample = json.loads(args.sample.read_text(encoding="utf-8"))["items"]
    cpu = {(row["source"], row["external_id"]): row for row in map(json.loads, args.cpu.read_text(encoding="utf-8").splitlines())}
    images = [(args.sample.parent / item["image_path"]).read_bytes() for item in sample]
    ocr = modal.Cls.from_name("trend-ocr", "Ocr")()
    started = time.perf_counter()
    info = ocr.describe.remote()
    results = ocr.extract.remote(images)
    seconds = round(time.perf_counter() - started, 1)
    rows, agreement = [], [0, 0]
    for item, result in zip(sample, results, strict=True):
        baseline = cpu.get((item["source"], item["external_id"]))
        row = {"source": item["source"], "external_id": item["external_id"], "status": result["status"],
               "regions": len(result["regions"]), "seconds": result["seconds"], "gpu_text": result["text"],
               "cpu_status": baseline["status"] if baseline else None, "cpu_text": baseline.get("text", "") if baseline else ""}
        if baseline and baseline.get("text"):
            edits, characters = cer(baseline["text"], result["text"])
            agreement[0] += edits
            agreement[1] += characters
            row["cer_vs_cpu"] = round(edits / characters, 4) if characters else None
        rows.append((item, result, row))
    labels = json.loads(args.labels.read_text(encoding="utf-8"))["regions"]
    totals = {"gpu": [0, 0], "cpu": [0, 0]}
    by_identity = {(item["source"], item["external_id"]): (result, row) for item, result, row in rows}
    for label in labels:
        result, _ = by_identity[(label["source"], label["external_id"])]
        cpu_row = cpu[(label["source"], label["external_id"])]
        index = label["region_index"]
        gpu_text = result["regions"][index]["text"] if index < len(result["regions"]) else ""
        for engine, text in (("gpu", gpu_text), ("cpu", cpu_row["regions"][index]["text"])):
            edits, characters = cer(label["reference"], text)
            totals[engine][0] += edits
            totals[engine][1] += characters
    report = {"modal": info, "images": len(images), "seconds_total": seconds,
              "outcomes": {status: sum(r["status"] == status for _, r, _ in rows) for status in ("success", "no_text_detected", "error")},
              "gpu_vs_cpu_cer": round(agreement[0] / agreement[1], 4) if agreement[1] else None,
              "labeled_regions": len(labels),
              "labeled_cer": {engine: round(edits / characters, 4) for engine, (edits, characters) in totals.items()},
              "rows": [row for _, _, row in rows]}
    args.output.mkdir(parents=True, exist_ok=True)
    (args.output / "report.json").write_text(json.dumps(report, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print(json.dumps({key: value for key, value in report.items() if key not in ("rows", "modal")} | {"device": info["device"]},
                     ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
