"""Deterministic stratified sampling of documents for the topic ground-truth set.

The population is partitioned into disjoint strata (excluded by a junk flag, short text,
keyword-search results per target-topic group, seed-channel posts). Inside a stratum, documents are
drawn round-robin over a sub-key (query, cluster or channel) so no single query or outlet dominates.
Every ordering is a SHA-256 of the seed and the ID, so the same population always gives the same sample.
"""

from __future__ import annotations

import hashlib
from collections import defaultdict
from collections.abc import Iterable, Mapping, Sequence
from dataclasses import dataclass, field

# Substring of a normalized keyword query -> target-topic group. Finance is split because gold,
# stocks and crypto must be evaluated separately (docs/seed-channel-candidates.md section 8).
QUERY_GROUP_RULES: tuple[tuple[str, str], ...] = (
    ("olympia", "olympia"),
    ("pháp", "france_unrest"),
    ("iphone", "iphone_duo"),
    ("bigbang", "bigbang"),
    ("halloween", "halloween"),
    ("hiến", "organ_donation"),
    ("vàng", "finance_gold"),
    ("chứng khoán", "finance_stocks"),
    ("bitcoin", "finance_crypto"),
    ("california", "california_fitness"),
)


@dataclass(frozen=True)
class Candidate:
    """One document of the population.

    Attributes:
        content_item_id: Stable item ID; labels attach to it.
        document_id: `item_documents` ID of the evaluated preprocessing version.
        observation_id: Observation the document text was built from.
        source: Platform.
        scope: Discovery scope, `seed` or `expanded`.
        query: Keyword query that found the document; None for seed posts.
        channel: Channel key; None when the author is unknown.
        topic_id: Topic of the reference run; None for outliers and excluded documents.
        excluding_flag: First junk flag that removes the document from clustering; None when eligible.
        short_text: Whether the informational short-text flag is set.
    """

    content_item_id: str
    document_id: str
    observation_id: str
    source: str
    scope: str
    query: str | None
    channel: str | None
    topic_id: str | None
    excluding_flag: str | None
    short_text: bool


@dataclass(frozen=True)
class SamplingPlan:
    """Quotas of the sample.

    Attributes:
        seed: Seed of every hash ordering.
        expanded_group_quota: Documents per target-topic group among keyword-search results.
        expanded_source_power: Exponent of the per-source allocation inside a group (0.5 = square root).
        expanded_min_per_source: Minimum per source inside a group when available.
        expanded_outlier_share: Share of a group/source cell drawn from reference-run outliers.
        seed_quota: Documents per source and reference-run status among seed posts.
        excluded_quota: Documents removed by a junk flag (measures wrong exclusions).
        short_quota: Short-text documents that are still eligible.
        topic_minimum: Minimum labeled members per reference-run topic (top-up, unweighted).
    """

    seed: int
    expanded_group_quota: Mapping[str, int]
    expanded_source_power: float
    expanded_min_per_source: int
    expanded_outlier_share: float
    seed_quota: Mapping[str, Mapping[str, int]]
    excluded_quota: int
    short_quota: int
    topic_minimum: int


@dataclass(frozen=True)
class Sampled:
    """One sampled document.

    Attributes:
        candidate: The document.
        stratum: Stratum name.
        subkey: Sub-key used for the round-robin draw.
        weight: Estimated population documents represented; None for top-up documents.
    """

    candidate: Candidate
    stratum: str
    subkey: str
    weight: float | None


@dataclass
class SampleResult:
    """Outcome of sampling.

    Attributes:
        sampled: Sampled documents in presentation order (hash order, strata interleaved).
        strata: Per stratum `{"population": N, "sampled": n}`.
    """

    sampled: list[Sampled]
    strata: dict[str, dict[str, int]] = field(default_factory=dict)


def query_group(query: str) -> str:
    """Return the target-topic group of a keyword query.

    Args:
        query: Normalized (lowercase) keyword query.

    Returns:
        Group name.

    Raises:
        ValueError: The query matches no rule; the rules must be extended, never guessed.
    """

    for needle, group in QUERY_GROUP_RULES:
        if needle in query:
            return group
    raise ValueError(f"keyword query has no target-topic group: {query!r}")


def order_key(seed: int, *parts: str) -> str:
    """Return the deterministic sort key of an ID.

    Args:
        seed: Sampling seed.
        parts: Namespace and ID parts.

    Returns:
        SHA-256 hex digest.
    """

    return hashlib.sha256(":".join([str(seed), *parts]).encode("utf-8")).hexdigest()


def status_of(candidate: Candidate) -> str:
    """Return `clustered` or `outlier` for an eligible document of the reference run."""

    return "clustered" if candidate.topic_id else "outlier"


def stratum_of(candidate: Candidate) -> tuple[str, str]:
    """Return the stratum and sub-key of a document.

    Strata are disjoint and checked in this order: excluded by a junk flag, short text,
    keyword-search result, seed post.

    Args:
        candidate: Population document.

    Returns:
        `(stratum, subkey)`.

    Raises:
        ValueError: An expanded document has no query or an unknown query.
    """

    if candidate.excluding_flag:
        return f"excluded/{candidate.source}", candidate.excluding_flag
    if candidate.short_text:
        return f"short/{candidate.source}", status_of(candidate)
    if candidate.scope == "expanded":
        if not candidate.query:
            raise ValueError(f"expanded document {candidate.document_id} has no query")
        group = query_group(candidate.query)
        return f"expanded/{group}/{candidate.source}/{status_of(candidate)}", candidate.query
    if candidate.topic_id:
        # Round-robin over reference clusters so every cluster, large or small, gets labeled members.
        return f"seed/{candidate.source}/clustered", candidate.topic_id
    return f"seed/{candidate.source}/outlier", candidate.channel or "unknown"


def allocate(sizes: Mapping[str, int], total: int, *, power: float, minimum: int) -> dict[str, int]:
    """Split a quota over cells proportionally to `size ** power`.

    Each non-empty cell first gets `minimum` (capped by its size); the rest is distributed by the
    largest-remainder method and never exceeds a cell's size.

    Args:
        sizes: Population per cell.
        total: Quota to distribute.
        power: 1.0 for proportional, 0.5 for square-root allocation.
        minimum: Minimum per non-empty cell.

    Returns:
        Quota per cell; the sum is `min(total, sum(sizes))` unless minimums alone exceed `total`.
    """

    quota = {cell: min(size, minimum) for cell, size in sizes.items() if size > 0}
    remaining = total - sum(quota.values())
    while remaining > 0:
        room = {cell: sizes[cell] - quota[cell] for cell in quota if sizes[cell] > quota[cell]}
        if not room:
            break
        weights = {cell: sizes[cell] ** power for cell in room}
        scale = remaining / sum(weights.values())
        shares = {cell: min(room[cell], weights[cell] * scale) for cell in room}
        granted = {cell: int(share) for cell, share in shares.items()}
        leftover = remaining - sum(granted.values())
        # Largest remainder first; ties break on the cell name to stay deterministic.
        for cell in sorted(shares, key=lambda name: (-(shares[name] - granted[name]), name)):
            if leftover <= 0:
                break
            if granted[cell] < room[cell]:
                granted[cell] += 1
                leftover -= 1
        if not any(granted.values()):
            break
        for cell, count in granted.items():
            quota[cell] += count
        remaining = total - sum(quota.values())
    return quota


def draw(candidates: Sequence[Candidate], subkeys: Mapping[str, str], quota: int, seed: int) -> list[Candidate]:
    """Draw documents round-robin over sub-keys in hash order.

    Args:
        candidates: Documents of one stratum.
        subkeys: Sub-key per document ID.
        quota: Number of documents to draw.
        seed: Sampling seed.

    Returns:
        Up to `quota` documents.
    """

    queues: dict[str, list[Candidate]] = defaultdict(list)
    for candidate in candidates:
        queues[subkeys[candidate.document_id]].append(candidate)
    for queue in queues.values():
        queue.sort(key=lambda item: order_key(seed, "doc", item.content_item_id))
    order = sorted(queues, key=lambda name: order_key(seed, "subkey", name))
    drawn: list[Candidate] = []
    position = 0
    while len(drawn) < quota and any(queues.values()):
        queue = queues[order[position % len(order)]]
        if queue:
            drawn.append(queue.pop(0))
        position += 1
    return drawn


def stratum_quotas(sizes: Mapping[str, int], plan: SamplingPlan) -> dict[str, int]:
    """Turn the plan into a quota per stratum for the observed population.

    Args:
        sizes: Population per stratum.
        plan: Sampling plan.

    Returns:
        Quota per stratum (strata without quota are omitted).
    """

    quotas: dict[str, int] = {}
    for prefix, total in (("excluded", plan.excluded_quota), ("short", plan.short_quota)):
        cells = {name: size for name, size in sizes.items() if name.startswith(prefix + "/")}
        quotas.update(allocate(cells, total, power=0.5, minimum=1))
    for group, total in plan.expanded_group_quota.items():
        per_source: dict[str, int] = defaultdict(int)
        for name, size in sizes.items():
            parts = name.split("/")
            if parts[0] == "expanded" and parts[1] == group:
                per_source[parts[2]] += size
        source_quota = allocate(per_source, total, power=plan.expanded_source_power, minimum=plan.expanded_min_per_source)
        for source, quota in source_quota.items():
            outliers = sizes.get(f"expanded/{group}/{source}/outlier", 0)
            clustered = sizes.get(f"expanded/{group}/{source}/clustered", 0)
            wanted = max(1, round(plan.expanded_outlier_share * quota)) if outliers else 0
            from_outliers = min(outliers, wanted)
            from_clustered = min(clustered, quota - from_outliers)
            # A cell with too few clustered documents hands its remainder back to the outliers.
            from_outliers = min(outliers, quota - from_clustered)
            quotas[f"expanded/{group}/{source}/outlier"] = from_outliers
            quotas[f"expanded/{group}/{source}/clustered"] = from_clustered
    for source, by_status in plan.seed_quota.items():
        for status, quota in by_status.items():
            name = f"seed/{source}/{status}"
            quotas[name] = min(quota, sizes.get(name, 0))
    return {name: quota for name, quota in quotas.items() if quota > 0}


def _weights(drawn: Sequence[Candidate], population: Sequence[Candidate], subkeys: Mapping[str, str]) -> dict[str, float]:
    """Estimate how many population documents each drawn document represents.

    A sub-key is a simple random sub-stratum (`N_sub / n_sub`); sub-keys that were never drawn are
    covered by scaling the stratum back to its full size.
    """

    population_per_subkey: dict[str, int] = defaultdict(int)
    for candidate in population:
        population_per_subkey[subkeys[candidate.document_id]] += 1
    drawn_per_subkey: dict[str, int] = defaultdict(int)
    for candidate in drawn:
        drawn_per_subkey[subkeys[candidate.document_id]] += 1
    covered = sum(population_per_subkey[name] for name in drawn_per_subkey)
    scale = len(population) / covered if covered else 0.0
    return {candidate.document_id: scale * population_per_subkey[subkeys[candidate.document_id]]
            / drawn_per_subkey[subkeys[candidate.document_id]] for candidate in drawn}


def sample(population: Iterable[Candidate], plan: SamplingPlan) -> SampleResult:
    """Draw the stratified sample and the per-topic top-up.

    Args:
        population: Every document of the evaluation window (one per content item).
        plan: Sampling plan.

    Returns:
        Sampled documents with strata, sub-keys and weights, plus per-stratum counts.

    Raises:
        ValueError: A content item appears twice or a query has no group.
    """

    by_stratum: dict[str, list[Candidate]] = defaultdict(list)
    subkeys: dict[str, str] = {}
    seen: set[str] = set()
    for candidate in population:
        if candidate.content_item_id in seen:
            raise ValueError(f"content item {candidate.content_item_id} appears twice in the population")
        seen.add(candidate.content_item_id)
        stratum, subkey = stratum_of(candidate)
        by_stratum[stratum].append(candidate)
        subkeys[candidate.document_id] = subkey
    sizes = {name: len(members) for name, members in by_stratum.items()}
    quotas = stratum_quotas(sizes, plan)
    sampled: list[Sampled] = []
    for stratum in sorted(quotas):
        drawn = draw(by_stratum[stratum], subkeys, quotas[stratum], plan.seed)
        weights = _weights(drawn, by_stratum[stratum], subkeys)
        sampled.extend(Sampled(candidate, stratum, subkeys[candidate.document_id], round(weights[candidate.document_id], 4))
                       for candidate in drawn)
    strata = {name: {"population": sizes[name], "sampled": quotas.get(name, 0)} for name in sorted(sizes)}
    top_up = _topic_top_up(by_stratum, sampled, plan)
    if top_up:
        strata["topic_topup"] = {"population": 0, "sampled": len(top_up)}
        sampled.extend(top_up)
    sampled.sort(key=lambda item: order_key(plan.seed, "order", item.candidate.content_item_id))
    return SampleResult(sampled, strata)


def _topic_top_up(by_stratum: Mapping[str, Sequence[Candidate]], sampled: Sequence[Sampled], plan: SamplingPlan) -> list[Sampled]:
    """Add members of reference topics that have fewer than `topic_minimum` sampled documents.

    Top-up documents depend on the reference clustering, so they carry no weight and only serve
    per-cluster purity estimates.
    """

    taken = {item.candidate.document_id for item in sampled}
    per_topic: dict[str, int] = defaultdict(int)
    for item in sampled:
        if item.candidate.topic_id:
            per_topic[item.candidate.topic_id] += 1
    members: dict[str, list[Candidate]] = defaultdict(list)
    for candidates in by_stratum.values():
        for candidate in candidates:
            if candidate.topic_id and candidate.document_id not in taken:
                members[candidate.topic_id].append(candidate)
    extra: list[Sampled] = []
    for topic_id in sorted(members):
        missing = plan.topic_minimum - per_topic[topic_id]
        if missing <= 0:
            continue
        pool = sorted(members[topic_id], key=lambda item: order_key(plan.seed, "topup", item.content_item_id))
        extra.extend(Sampled(candidate, "topic_topup", topic_id, None) for candidate in pool[:missing])
    return extra
