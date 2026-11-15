"""OCR results per archived image (`media_ocr`) and the images of an item."""

from __future__ import annotations

from collections.abc import Iterable, Mapping, Sequence
from dataclasses import dataclass
from datetime import datetime

from pymongo import ReplaceOne
from pymongo.collection import Collection

from trend_processor.steps.batching import chunked

MEDIA_OCR = "media_ocr"
LOOKUP_BATCH = 1000


@dataclass(frozen=True)
class ItemImage:
    """One stored image of an item's latest observation.

    Attributes:
        position: Position in the post (thumbnail 0, attachments 0..n).
        sha256: Content hash; also the deduplicated object identity.
        bucket: Bucket name.
        key: Object key.
    """

    position: int
    sha256: str
    bucket: str
    key: str


def item_images(observation: Mapping) -> list[ItemImage]:
    """Return the stored images of an observation in post order, each hash once.

    Args:
        observation: Stored observation (raw event with `content.media`).

    Returns:
        Images whose archive status is `STORED`.
    """

    images, seen = [], set()
    media = (observation.get("content") or {}).get("media") or []
    for entry in sorted(media, key=lambda item: item.get("position", 0)):
        storage = entry.get("storage") or {}
        digest = storage.get("sha256")
        if entry.get("status") != "STORED" or not digest or digest in seen or not storage.get("object_key"):
            continue
        seen.add(digest)
        images.append(ItemImage(int(entry.get("position", 0)), digest, storage["bucket"], storage["object_key"]))
    return images


def ocr_id(sha256: str, identity_key: str) -> str:
    """Return the `media_ocr` ID of an image and OCR identity."""

    return f"{sha256}:{identity_key}"


def stored_ocr(collection: Collection, hashes: Sequence[str], identity_key: str) -> dict[str, dict]:
    """Load stored OCR results of one identity.

    Args:
        collection: `media_ocr`.
        hashes: Image hashes.
        identity_key: OCR identity key.

    Returns:
        Result per image hash; images without a result are absent.
    """

    found: dict[str, dict] = {}
    for chunk in chunked(list(dict.fromkeys(hashes)), LOOKUP_BATCH):
        for row in collection.find({"_id": {"$in": [ocr_id(digest, identity_key) for digest in chunk]}},
                                   projection={"sha256": 1, "status": 1, "text": 1}):
            found[row["sha256"]] = row
    return found


def write_ocr(collection: Collection, rows: Iterable[tuple[ItemImage, dict]], *, identity: dict, identity_key: str,
              run_id: str, created_at: datetime) -> int:
    """Upsert OCR results of one identity.

    Args:
        collection: `media_ocr`.
        rows: `(image, result)` pairs; results come from the OCR engine.
        identity: OCR identity fields, stored for provenance.
        identity_key: OCR identity key.
        run_id: Run that computed the results.
        created_at: Write time.

    Returns:
        Number of results written.
    """

    operations = [ReplaceOne({"_id": ocr_id(image.sha256, identity_key)}, {
        "sha256": image.sha256, "identity_key": identity_key, "identity": identity, "status": result.get("status", "error"),
        "text": result.get("text", ""), "regions": len(result.get("regions") or []), "error_type": result.get("error_type"),
        "seconds": result.get("seconds"), "run_id": run_id, "created_at": created_at,
    }, upsert=True) for image, result in rows]
    if not operations:
        return 0
    collection.bulk_write(operations, ordered=False)
    return len(operations)


def ocr_text(images: Sequence[ItemImage], results: Mapping[str, Mapping]) -> str | None:
    """Join the OCR text of an item's images in post order.

    Args:
        images: Images of the item.
        results: Stored OCR result per image hash.

    Returns:
        Text of successful images joined by newlines, or None when no image has text.
    """

    texts = [results[image.sha256]["text"] for image in images
             if image.sha256 in results and results[image.sha256].get("status") == "success" and results[image.sha256].get("text")]
    return "\n".join(texts) or None
