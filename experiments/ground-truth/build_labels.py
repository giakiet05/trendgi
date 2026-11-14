"""Merge annotation batches with the sample into `labels.jsonl` and a review sheet.

Annotation lines are `n|CODE|detail|related|unsure|note`. `detail` is the finance sub-label for FIN
and the reason for OUT. The review sheet (`review.csv`) repeats the annotation next to the raw text
and leaves two empty columns for a human reviewer.
"""

from __future__ import annotations

import argparse
import csv
import json
import sys
from pathlib import Path

LABELS = {
    "OLY": "olympia", "FRA": "france_unrest", "IPH": "iphone_duo", "BIG": "bigbang", "HAL": "halloween",
    "ORG": "organ_donation", "FIN": "finance", "CAL": "california_fitness",
    "OTH": "other_meaningful", "OUT": "out_of_scope",
}
FINANCE_SUB_LABELS = {"gold", "stocks", "crypto", "mixed"}
OUT_OF_SCOPE_REASONS = {"commerce", "chitchat", "unclear"}
# The annotator saw at most this many characters of title and text (view.py LIMIT).
CHARS_SHOWN = 600


def parse_annotation(line: str) -> dict:
    """Parse and validate one annotation line.

    Args:
        line: `n|CODE|detail|related|unsure|note`.

    Returns:
        Normalized annotation with full label names.

    Raises:
        ValueError: The line is malformed or uses an unknown code, detail or flag.
    """

    parts = line.rstrip("\n").split("|")
    if len(parts) != 6:
        raise ValueError(f"expected 6 fields, got {len(parts)}: {line!r}")
    number, code, detail, related, unsure, note = (part.strip() for part in parts)
    if code not in LABELS:
        raise ValueError(f"unknown label code {code!r} in {line!r}")
    if related and (related not in LABELS or related in ("OTH", "OUT")):
        raise ValueError(f"unknown related code {related!r} in {line!r}")
    if unsure not in ("0", "1"):
        raise ValueError(f"unsure must be 0 or 1 in {line!r}")
    allowed = FINANCE_SUB_LABELS if code == "FIN" else OUT_OF_SCOPE_REASONS if code == "OUT" else {""}
    if detail not in allowed:
        raise ValueError(f"detail {detail!r} is not valid for {code} in {line!r}")
    return {
        "n": int(number), "label": LABELS[code],
        "sub_label": detail if code == "FIN" else None,
        "out_of_scope_reason": detail if code == "OUT" else None,
        "related_label": LABELS[related] if related else None,
        "unsure": unsure == "1", "note": note or None,
    }


def load_annotations(directory: Path) -> dict[int, dict]:
    """Load every `batch-*.txt` file of a directory.

    Args:
        directory: Annotation directory.

    Returns:
        Annotation per sample number.

    Raises:
        ValueError: A sample number is annotated twice or a line is invalid.
    """

    annotations: dict[int, dict] = {}
    for path in sorted(directory.glob("batch-*.txt")):
        for line in path.read_text(encoding="utf-8").splitlines():
            if not line.strip():
                continue
            annotation = parse_annotation(line)
            if annotation["n"] in annotations:
                raise ValueError(f"sample {annotation['n']} is annotated twice ({path.name})")
            annotations[annotation["n"]] = annotation
    return annotations


def read_jsonl(path: Path) -> list[dict]:
    """Read a JSON Lines file."""

    return [json.loads(line) for line in path.read_text(encoding="utf-8").splitlines() if line.strip()]


def build(directory: Path, annotator: str) -> int:
    """Write `labels.jsonl` and `review.csv` for one labeled set.

    Args:
        directory: Set directory holding `sample.jsonl`, `texts.jsonl` and `annotations/`.
        annotator: Who produced the annotations (recorded on every label).

    Returns:
        Number of labels written.

    Raises:
        ValueError: The annotations do not cover the sample exactly.
    """

    sample = read_jsonl(directory / "sample.jsonl")
    texts = {row["n"]: row for row in read_jsonl(directory / "texts.jsonl")}
    annotations = load_annotations(directory / "annotations")
    numbers = {row["n"] for row in sample}
    if set(annotations) != numbers:
        missing, extra = sorted(numbers - set(annotations)), sorted(set(annotations) - numbers)
        raise ValueError(f"annotations do not match the sample: missing {missing[:10]}, unknown {extra[:10]}")
    with (directory / "labels.jsonl").open("w", encoding="utf-8") as labels_file:
        for row in sample:
            annotation = annotations[row["n"]]
            labels_file.write(json.dumps({"n": row["n"], "content_item_id": row["content_item_id"],
                                          **{key: value for key, value in annotation.items() if key != "n"},
                                          "annotator": annotator, "chars_shown": CHARS_SHOWN}, ensure_ascii=False) + "\n")
    columns = ["n", "source", "author", "published_at", "url", "title", "text", "label", "sub_label",
               "out_of_scope_reason", "related_label", "unsure", "note", "reviewer_label", "reviewer_note"]
    with (directory / "review.csv").open("w", encoding="utf-8", newline="") as review_file:
        writer = csv.DictWriter(review_file, fieldnames=columns)
        writer.writeheader()
        for row in sample:
            text, annotation = texts[row["n"]], annotations[row["n"]]
            writer.writerow({"n": row["n"], "source": row["source"], "author": text.get("author"),
                             "published_at": text.get("published_at"), "url": text.get("url"),
                             "title": text.get("title"), "text": text.get("text"),
                             **{key: annotation[key] for key in ("label", "sub_label", "out_of_scope_reason", "related_label", "note")},
                             "unsure": int(annotation["unsure"]), "reviewer_label": "", "reviewer_note": ""})
    return len(sample)


def main(argv: list[str] | None = None) -> int:
    """Run the merge.

    Args:
        argv: Command-line arguments; defaults to `sys.argv[1:]`.

    Returns:
        Process exit code.
    """

    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("directory", type=Path)
    parser.add_argument("--annotator", required=True)
    args = parser.parse_args(argv)
    try:
        count = build(args.directory, args.annotator)
    except ValueError as error:
        print(f"error: {error}", file=sys.stderr)
        return 1
    print(f"wrote {count} labels to {args.directory / 'labels.jsonl'} and {args.directory / 'review.csv'}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
