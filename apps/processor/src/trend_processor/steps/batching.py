"""Small helpers shared by Spark partition functions."""

from __future__ import annotations

from collections import Counter
from collections.abc import Iterable, Iterator
from itertools import islice


def chunked[T](values: Iterable[T], size: int) -> Iterator[list[T]]:
    """Yield consecutive lists of at most `size` values.

    Args:
        values: Input values.
        size: Positive chunk size.

    Returns:
        Iterator of non-empty lists.
    """

    iterator = iter(values)
    while chunk := list(islice(iterator, size)):
        yield chunk


def merge_counts(parts: Iterable[dict[str, int]]) -> dict[str, int]:
    """Sum per-partition counters into one dictionary.

    Args:
        parts: Counter dictionaries collected from partitions.

    Returns:
        Summed counters with keys sorted for stable storage.
    """

    total: Counter[str] = Counter()
    for part in parts:
        total.update(part)
    return dict(sorted(total.items()))


def slice_count(item_count: int, parallelism: int) -> int:
    """Choose how many Spark slices to split a list of item IDs into.

    Args:
        item_count: Number of IDs.
        parallelism: Spark default parallelism.

    Returns:
        Between 1 and `2 * parallelism`, never more than the item count.
    """

    return max(1, min(item_count, 2 * max(1, parallelism)))
