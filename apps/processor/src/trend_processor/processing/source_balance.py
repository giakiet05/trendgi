"""Cap each platform's share of a run's documents so one high-volume source cannot dominate clustering."""

from __future__ import annotations

import hashlib
import math
from collections import Counter
from collections.abc import Sequence
from typing import Protocol, TypeVar


class _Sourced(Protocol):
    """A selected document: its platform and content item are all the cap needs."""

    @property
    def source(self) -> str: ...

    @property
    def content_item_id(self) -> str: ...


D = TypeVar("D", bound=_Sourced)


def source_limits(counts: Counter[str], max_share: float) -> dict[str, int]:
    """Return how many documents each source may keep so none exceeds `max_share` of the kept total.

    Water-filling: the largest sources share one ceiling T and every other source keeps all its documents.
    With the `n` largest capped, T = share x (documents of the rest) / (1 - share x n); the smallest `n` whose
    next source already fits under T is the answer. A share below 1/k (k sources present) cannot be met without
    emptying every source, so it is raised to 1/k, which levels the capped sources at the smallest one's count.

    Args:
        counts: Documents per source.
        max_share: Largest share of the kept documents one source may hold, in (0, 1].

    Returns:
        Documents to keep per source (equal to `counts` when nothing is over the share).

    Raises:
        ValueError: `max_share` is outside (0, 1].
    """

    if not 0 < max_share <= 1:
        raise ValueError("max_share must be in (0, 1]")
    limits = {source: count for source, count in counts.items() if count > 0}
    total = sum(limits.values())
    # A lone source cannot be capped without emptying it; one that already fits needs nothing.
    if len(limits) < 2 or max(limits.values()) <= max_share * total:
        return limits
    share = max(max_share, 1 / len(limits))
    ordered = sorted(limits.values(), reverse=True)
    for capped in range(1, len(ordered)):
        if share * capped >= 1:
            break
        rest = sum(ordered[capped:])
        ceiling = math.floor(share * rest / (1 - share * capped) + 1e-9)
        if ordered[capped] <= ceiling:
            return {source: min(count, ceiling) for source, count in limits.items()}
    # Unreachable for share >= 1/k: with k - 1 capped the ceiling equals the smallest count.
    return limits


def _rank(salt: str, content_item_id: str) -> str:
    """Return a stable pseudo-random rank of one content item."""

    return hashlib.sha256(f"{salt}:{content_item_id}".encode()).hexdigest()


def cap_source_share(documents: Sequence[D], max_share: float | None, *, salt: str) -> tuple[list[D], dict[str, int]]:
    """Keep at most `max_share` of the documents from any one source, dropping the rest by a stable hash.

    The hash depends only on the salt and the content item, so an item kept in one run stays kept in the next
    runs whose window still holds it; per-run random sampling would move items in and out of topics.

    Args:
        documents: Selected documents in their original order.
        max_share: Largest share of one source, in (0, 1]; None keeps every document.
        salt: Sampling salt (the run's seed), constant across a series.

    Returns:
        Kept documents in their original order, and documents dropped per source (only sources that lost some).

    Raises:
        ValueError: `max_share` is outside (0, 1].
    """

    if max_share is None:
        return list(documents), {}
    counts = Counter(document.source for document in documents)
    limits = source_limits(counts, max_share)
    dropped = {source: counts[source] - limit for source, limit in limits.items() if limit < counts[source]}
    if not dropped:
        return list(documents), {}
    keep: set[str] = set()
    for source in dropped:
        ranked = sorted((document.content_item_id for document in documents if document.source == source),
                        key=lambda item_id: _rank(salt, item_id))
        keep.update(ranked[:limits[source]])
    kept = [document for document in documents if document.source not in dropped or document.content_item_id in keep]
    return kept, dict(sorted(dropped.items()))
