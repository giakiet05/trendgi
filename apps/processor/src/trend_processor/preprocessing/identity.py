"""Derive deterministic identifiers so replays and retries never create duplicates."""

from __future__ import annotations

import json
from uuid import UUID, uuid5

# Fixed namespaces; changing them would re-key every stored item and document.
_ITEM_NAMESPACE = UUID("6f1d3a52-5b0e-4f7c-9a59-2b8a4c1e7d10")
_DOCUMENT_NAMESPACE = UUID("b3c2e9a4-0d71-4c8e-8f3a-5e6d7c9b1a24")


def content_item_id(source: str, external_id: str) -> str:
    """Return the stable item ID for one `(source, external_id)` pair.

    Args:
        source: Contract source value.
        external_id: Platform item ID.

    Returns:
        UUIDv5 string, identical for every observation of the same item.
    """

    return str(uuid5(_ITEM_NAMESPACE, json.dumps([source, external_id], ensure_ascii=False)))


def document_id(item_id: str, version: str) -> str:
    """Return the stable ID of an item's document for one preprocessing version.

    Args:
        item_id: Content item ID.
        version: Preprocessing rule version.

    Returns:
        UUIDv5 string.
    """

    return str(uuid5(_DOCUMENT_NAMESPACE, f"{item_id}:{version}"))
