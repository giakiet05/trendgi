"""Write `item_documents` documents."""

from __future__ import annotations

from collections.abc import Sequence

from pymongo import ReplaceOne
from pymongo.collection import Collection


def upsert_documents(collection: Collection, documents: Sequence[dict]) -> int:
    """Replace or insert documents by their deterministic `(item, version)` ID.

    Args:
        collection: `item_documents`.
        documents: Complete documents.

    Returns:
        Number of documents written.
    """

    if not documents:
        return 0
    result = collection.bulk_write([ReplaceOne({"_id": doc["_id"]}, doc, upsert=True) for doc in documents], ordered=False)
    return result.upserted_count + result.matched_count
