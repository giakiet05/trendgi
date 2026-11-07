"""Download official Tesseract best models at one frozen revision for an isolated offline experiment."""

from __future__ import annotations

import argparse
import hashlib
import json
from pathlib import Path
from urllib.request import Request, urlopen


def prepare(destination: Path) -> dict:
    """Save English/Vietnamese model bytes and a source/hash manifest; propagate network failures or reject oversized assets."""
    destination.mkdir(parents=True, exist_ok=False)
    request = Request("https://api.github.com/repos/tesseract-ocr/tessdata_best/commits/main",
                      headers={"User-Agent": "thesis-tesseract-experiment"})
    with urlopen(request, timeout=30) as response:
        revision = json.load(response)["sha"]
    files = []
    for language in ("vie", "eng"):
        name = f"{language}.traineddata"
        url = f"https://raw.githubusercontent.com/tesseract-ocr/tessdata_best/{revision}/{name}"
        with urlopen(url, timeout=60) as response:
            content = response.read(40_000_001)
        if not content or len(content) > 40_000_000:
            raise ValueError("Tesseract language model is empty or exceeds the download budget")
        (destination / name).write_bytes(content)
        files.append({"file": name, "url": url, "bytes": len(content), "sha256": hashlib.sha256(content).hexdigest()})
    manifest = {"repository": "tesseract-ocr/tessdata_best", "revision": revision, "files": files,
                "total_bytes": sum(file["bytes"] for file in files), "checksum_origin": "computed locally for replay verification"}
    (destination / "manifest.json").write_text(json.dumps(manifest, indent=2) + "\n")
    return manifest


def main() -> None:
    """Prepare fresh model assets at the requested path; do not overwrite an existing model directory."""
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    print(json.dumps(prepare(args.output), indent=2))


if __name__ == "__main__":
    main()
