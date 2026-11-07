"""Prepare a small immutable image sample and official CPU OCR models."""

from __future__ import annotations

import argparse
from collections import Counter
from contextlib import closing
from datetime import datetime, timezone
import hashlib
import json
import logging
from pathlib import Path
import random
from typing import Callable
from urllib.request import urlopen

LOGGER = logging.getLogger("ocr_prepare")
MODEL_NAMES = ("PP-OCRv6_tiny_det", "PP-OCRv6_tiny_rec")
MODEL_FILES = ("inference.json", "inference.pdiparams", "inference.yml")
IMAGE_EXTENSIONS = {"image/jpeg": ".jpg", "image/png": ".png", "image/webp": ".webp"}


def select_images(path: Path, per_source: int = 10, seed: int = 42) -> dict:
    """Select unique stored image references across three sources; return a manifest without modifying raw records."""
    if per_source < 1:
        raise ValueError("per_source must be positive")
    candidates = {source: [] for source in ("threads", "tiktok", "youtube")}
    seen_items = set()
    for line in path.read_text(encoding="utf-8").splitlines():
        record = json.loads(line)
        source, identity = record.get("source"), record.get("external_id")
        if source not in candidates or (source, identity) in seen_items:
            continue
        media = record.get("content", {}).get("media") or []
        for image in sorted(media, key=lambda item: item.get("position", 0)):
            storage = image.get("storage")
            if image.get("status") != "STORED" or not isinstance(storage, dict):
                continue
            if storage.get("mime_type") not in IMAGE_EXTENSIONS:
                continue
            digest = storage.get("sha256", "")
            if len(digest) != 64 or any(char not in "0123456789abcdef" for char in digest):
                raise ValueError("Stored image must have a valid SHA-256")
            candidates[source].append({"source": source, "external_id": identity, "url": record["url"],
                                       "title": record["content"].get("title"), "caption": record["content"].get("text"),
                                       "media_role": image["role"], "media_position": image["position"],
                                       "storage": storage, "image_path": "images/" + digest + IMAGE_EXTENSIONS[storage["mime_type"]]})
            seen_items.add((source, identity))
            break
    selected, seen_hashes = [], set()
    for source, rows in candidates.items():
        random.Random(f"{seed}:{source}").shuffle(rows)
        count = 0
        for row in rows:
            digest = row["storage"]["sha256"]
            if digest in seen_hashes:
                continue
            seen_hashes.add(digest)
            selected.append(row)
            count += 1
            if count == per_source:
                break
    return {"input": str(path), "input_sha256": hashlib.sha256(path.read_bytes()).hexdigest(),
            "created_at": datetime.now(timezone.utc).isoformat(), "seed": seed, "per_source": per_source,
            "method": "seeded-per-source-first-stored-attachment-unique-hash-v1",
            "eligible_items_by_source": {source: len(rows) for source, rows in candidates.items()}, "items": selected}


def export_images(manifest: dict, destination: Path, fetch: Callable[[str, str], bytes]) -> dict:
    """Export selected objects through an injected reader; verify hashes/sizes and record failures without modifying storage."""
    destination.mkdir(parents=True, exist_ok=True)
    items = []
    for item in manifest["items"]:
        row = dict(item)
        storage = row["storage"]
        path = destination / row["image_path"]
        if path.parent != destination / "images":
            raise ValueError("Image path must remain under the sample image directory")
        path.parent.mkdir(exist_ok=True)
        try:
            data = path.read_bytes() if path.is_file() else fetch(storage["bucket"], storage["object_key"])
            if len(data) != storage["size_bytes"] or hashlib.sha256(data).hexdigest() != storage["sha256"]:
                raise ValueError("Archived image size or SHA-256 mismatch")
            if not path.exists():
                with path.open("xb") as stream:
                    stream.write(data)
            row.update(fetch_status="success", verified_sha256=True)
        except (OSError, ValueError, RuntimeError) as error:
            row.update(fetch_status="error", error_type=type(error).__name__)
        items.append(row)
    result = {**manifest, "items": items}
    (destination / "sample.json").write_text(json.dumps(result, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    return result


def fetch_s3_image(client: object, bucket: str, key: str) -> bytes:
    """Read at most 10 MiB from an existing S3 object; wrap SDK errors without exposing credentials or signed URLs."""
    try:
        response = client.get_object(Bucket=bucket, Key=key)
        with closing(response["Body"]) as stream:
            content = stream.read(10 * 1024 * 1024 + 1)
        if len(content) > 10 * 1024 * 1024:
            raise ValueError("Archived image exceeds the experiment size limit")
        return content
    except ValueError:
        raise
    except Exception:
        raise RuntimeError("Archived image could not be read") from None


def download_models(destination: Path) -> dict:
    """Download only three inference files per official model at resolved immutable revisions; return paths, sizes and SHA-256."""
    destination.mkdir(parents=True, exist_ok=True)
    models = []
    for name in MODEL_NAMES:
        endpoint = f"https://huggingface.co/api/models/PaddlePaddle/{name}/revision/main?blobs=true"
        with urlopen(endpoint, timeout=30) as response:
            metadata = json.load(response)
        revision = metadata["sha"]
        folder = destination / name / revision
        folder.mkdir(parents=True, exist_ok=True)
        files = []
        siblings = {item["rfilename"]: item for item in metadata["siblings"]}
        for filename in MODEL_FILES:
            path = folder / filename
            if not path.exists():
                with urlopen(f"https://huggingface.co/PaddlePaddle/{name}/resolve/{revision}/{filename}", timeout=60) as response:
                    content = response.read(16 * 1024 * 1024 + 1)
                if len(content) > 16 * 1024 * 1024:
                    raise ValueError("OCR model file exceeds the expected size budget")
                with path.open("xb") as stream:
                    stream.write(content)
            content = path.read_bytes()
            digest = hashlib.sha256(content).hexdigest()
            expected = siblings[filename].get("lfs", {}).get("sha256")
            if expected is not None and digest != expected:
                raise ValueError("Model checksum does not match the publisher metadata")
            files.append({"file": filename, "bytes": len(content), "sha256": digest})
        models.append({"model": name, "revision": revision, "directory": str(folder.relative_to(destination)), "files": files})
        LOGGER.info("stage=model_ready model=%s bytes=%d", name, sum(item["bytes"] for item in files))
    result = {"models": models, "total_bytes": sum(item["bytes"] for model in models for item in model["files"])}
    (destination / "models.json").write_text(json.dumps(result, indent=2) + "\n", encoding="utf-8")
    return result


def main() -> None:
    """Select data, export through the existing scraper SDK, or download model files; propagate invalid configuration/IO errors."""
    parser = argparse.ArgumentParser(description=__doc__)
    subparsers = parser.add_subparsers(dest="command", required=True)
    sample = subparsers.add_parser("select")
    sample.add_argument("--input", type=Path, required=True)
    sample.add_argument("--output", type=Path, required=True)
    sample.add_argument("--per-source", type=int, default=10)
    sample.add_argument("--seed", type=int, default=42)
    export = subparsers.add_parser("export")
    export.add_argument("--manifest", type=Path, required=True)
    export.add_argument("--output", type=Path, required=True)
    models = subparsers.add_parser("models")
    models.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
    if args.command == "select":
        result = select_images(args.input, args.per_source, args.seed)
        args.output.parent.mkdir(parents=True, exist_ok=True)
        with args.output.open("x", encoding="utf-8") as stream:
            stream.write(json.dumps(result, ensure_ascii=False, indent=2) + "\n")
        print(json.dumps({"selected": dict(Counter(row["source"] for row in result["items"]))}))
    elif args.command == "models":
        print(json.dumps(download_models(args.output), indent=2))
    else:
        import boto3
        from botocore.config import Config
        from scraper_shared.storage import S3Settings
        settings = S3Settings.from_environment()
        with closing(boto3.client("s3", endpoint_url=settings.endpoint, region_name=settings.region,
                                  config=Config(signature_version="s3v4", connect_timeout=5, read_timeout=15,
                                                retries={"total_max_attempts": 1}, s3={"addressing_style": settings.addressing_style}))) as client:
            result = export_images(json.loads(args.manifest.read_text()), args.output,
                                   lambda bucket, key: fetch_s3_image(client, bucket, key))
        print(json.dumps({"exported": dict(Counter(row["fetch_status"] for row in result["items"]))}))


if __name__ == "__main__":
    main()
