"""Freeze official VietOCR configuration and seq2seq weights for offline CPU comparison."""

from __future__ import annotations

import argparse
import hashlib
import json
from pathlib import Path
from urllib.request import urlopen

COMMIT = "fe8c3a7fc714aec57ab81cec844eb3adf0c1636c"
WEIGHTS_URL = "https://vocr.vn/data/vietocr/vgg_seq2seq.pth"


def download_file(url: str, destination: Path, maximum_bytes: int) -> dict:
    """Fetch a bounded public model asset once; return its source/checksum or raise on network/size errors."""
    if not destination.exists():
        with urlopen(url, timeout=60) as response:
            content = response.read(maximum_bytes + 1)
        if len(content) > maximum_bytes:
            raise ValueError("VietOCR asset exceeds its size budget")
        with destination.open("xb") as stream:
            stream.write(content)
    content = destination.read_bytes()
    return {"file": destination.name, "url": url, "bytes": len(content),
            "sha256": hashlib.sha256(content).hexdigest()}


def prepare(destination: Path) -> dict:
    """Save upstream config/weights plus a local-only CPU config and manifest; reject an incomplete Vietnamese alphabet."""
    import yaml

    destination.mkdir(parents=True, exist_ok=True)
    files = []
    for filename in ("base.yml", "vgg-seq2seq.yml"):
        url = f"https://raw.githubusercontent.com/pbcquoc/vietocr/{COMMIT}/config/{filename}"
        files.append(download_file(url, destination / filename, 100_000))
    files.append(download_file(WEIGHTS_URL, destination / "vgg_seq2seq.pth", 120_000_000))
    config = yaml.safe_load((destination / "base.yml").read_text())
    config.update(yaml.safe_load((destination / "vgg-seq2seq.yml").read_text()))
    config["device"] = "cpu"
    config["weights"] = "vgg_seq2seq.pth"
    config["cnn"]["pretrained"] = False
    config["predictor"]["beamsearch"] = False
    alphabet = "ăâđêôơưĂÂĐÊÔƠƯ" + "".join(chr(code) for code in range(0x1EA0, 0x1EFA))
    missing = sorted(set(alphabet) - set(config["vocab"]))
    if missing:
        raise ValueError(f"VietOCR vocabulary is missing Vietnamese characters: {missing}")
    local = destination / "cpu.yml"
    local.write_text(yaml.safe_dump(config, allow_unicode=True, sort_keys=False), encoding="utf-8")
    files.append({"file": local.name, "bytes": local.stat().st_size,
                  "sha256": hashlib.sha256(local.read_bytes()).hexdigest()})
    manifest = {"engine": "VietOCR", "model": "vgg_seq2seq", "source_commit": COMMIT,
                "files": files, "vietnamese_alphabet_checked": True,
                "weight_checksum_origin": "Locally computed; upstream does not publish a trusted checksum"}
    (destination / "manifest.json").write_text(json.dumps(manifest, indent=2) + "\n")
    return manifest


def main() -> None:
    """Prepare frozen model assets in the specified directory; propagate download/configuration failures."""
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    print(json.dumps(prepare(args.output), indent=2))


if __name__ == "__main__":
    main()
