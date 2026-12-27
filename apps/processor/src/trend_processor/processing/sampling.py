"""Random samples that stay the same while their pool stays the same."""

from __future__ import annotations

from collections.abc import Sequence
from hashlib import blake2b


def pick(members: Sequence[str], limit: int, seed: int) -> list[str]:
    """Return a random sample that changes only as much as the members do.

    Every member gets a fixed random rank from its ID and the lowest ranks are taken. A cluster that keeps its posts
    therefore shows the language model the same ones in the next run, so an answer changes because the cluster did.

    Args:
        members: Document IDs.
        limit: Largest sample.
        seed: Changes every rank.

    Returns:
        At most `limit` members, in member order.
    """

    if len(members) <= limit:
        return list(members)
    ranked = sorted(members, key=lambda member: blake2b(f"{seed}:{member}".encode(), digest_size=8).digest())
    chosen = set(ranked[:limit])
    return [member for member in members if member in chosen]
