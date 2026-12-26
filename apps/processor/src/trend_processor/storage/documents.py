"""Write `item_documents` documents."""

from __future__ import annotations

from collections.abc import Sequence

from pymongo import ReplaceOne
from pymongo.collection import Collection


def upsert_documents(collection: Collection, documents: Sequence[dict]) -> int:
    """Insert new documents and replace those whose content changed, by their deterministic `(item, version)` ID.

    Args:
        collection: `item_documents`.
        documents: Complete documents with `content_sha256`.

    Returns:
        Number of documents written; unchanged ones are left alone.
    """

    if not documents:
        return 0
    stored = {row["_id"]: row.get("content_sha256") for row in collection.find(
        {"_id": {"$in": [document["_id"] for document in documents]}}, projection={"content_sha256": 1})}
    changed = [document for document in documents if stored.get(document["_id"]) != document["content_sha256"]]
    if not changed:
        return 0
    result = collection.bulk_write([ReplaceOne({"_id": doc["_id"]}, doc, upsert=True) for doc in changed], ordered=False)
    return result.upserted_count + result.matched_count


def delete_documents(collection: Collection, document_ids: Sequence[str]) -> int:
    """Delete documents whose post was edited down to junk, so an earlier version of the text does not linger.

    Args:
        collection: `item_documents`.
        document_ids: Documents that must not exist.

    Returns:
        Number of documents deleted.
    """

    return collection.delete_many({"_id": {"$in": list(document_ids)}}).deleted_count if document_ids else 0
