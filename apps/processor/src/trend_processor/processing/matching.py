"""Match the clusters of one run to existing topics so topic IDs stay stable across runs.

Two matchers, chosen per run by `topic_match_mode`:

- `match_clusters` (centroid): adapted from BERTrend's cross-slice merge (cosine similarity of topic
  centroids), with two fixes: matches are one-to-one, and a matched topic takes the new centroid so it
  can follow a drifting event. Measured in v0.4 round 0, the centroids of unrelated topics are already
  0.91-0.96 alike, so its threshold rejects almost nothing.
- `match_by_shared_items` (shared_items): consecutive runs re-cluster an overlapping item window, so a
  cluster continues the topic whose previous members it contains (exact content item IDs, no vectors).
  Optionally (v0.7 round 3) a split part also joins the topic when it holds enough of the topic's items
  and looks like the cluster that kept the topic, so one topic may take several clusters of a run.
"""

from __future__ import annotations

import uuid
from collections import Counter, defaultdict
from collections.abc import Callable, Mapping, Sequence, Set
from dataclasses import dataclass

import numpy as np

# Fixed namespace: the same run and cluster label always produce the same new topic ID, so retries are idempotent.
TOPIC_NAMESPACE = uuid.UUID("7b8f3c1e-52a4-4d55-9c1e-2f6d0b4a9e31")


@dataclass(frozen=True)
class CandidateTopic:
    """An existing topic eligible for matching.

    Attributes:
        id: Topic ID.
        centroid: L2-normalized centroid as it was before this run.
        member_run_id: Run whose assignments hold the topic's latest members before this run; None
            when unknown (shared_items mode then cannot continue the topic).
    """

    id: str
    centroid: np.ndarray
    member_run_id: str | None = None


@dataclass(frozen=True)
class Match:
    """Topic chosen for one cluster.

    Attributes:
        label: Cluster label.
        topic_id: Existing or new topic ID.
        similarity: Match score: cosine similarity (centroid mode) or the share of the cluster's items
            that belonged to the topic (shared_items mode); None for a new topic.
        joined: True when the cluster joined a topic another cluster of the run already continued.
    """

    label: int
    topic_id: str
    similarity: float | None
    joined: bool = False

    @property
    def is_new(self) -> bool:
        """Return True when the cluster created a new topic."""

        return self.similarity is None


def new_topic_id(run_id: str, label: int) -> str:
    """Return the deterministic ID of a topic created by a run.

    Args:
        run_id: Pipeline run ID.
        label: Cluster label within the run.

    Returns:
        UUIDv5 string.
    """

    return str(uuid.uuid5(TOPIC_NAMESPACE, f"{run_id}:{label}"))


def match_clusters(
    centroids: Mapping[int, np.ndarray],
    candidates: Sequence[CandidateTopic],
    *,
    threshold: float,
    run_id: str,
) -> list[Match]:
    """Greedily pair clusters and topics by descending cosine similarity.

    Each cluster and each topic is used at most once; pairs below `threshold` are never matched,
    so an unmatched cluster becomes a new topic. Ties break on label, then topic ID.

    Args:
        centroids: L2-normalized centroid per cluster label.
        candidates: Existing topics (normalized centroids).
        threshold: Minimum cosine similarity for a match.
        run_id: Pipeline run ID used for new topic IDs.

    Returns:
        One match per cluster, ordered by label.
    """

    labels = sorted(centroids)
    pairs: list[tuple[float, int, str]] = []
    if labels and candidates:
        cluster_matrix = np.stack([centroids[label] for label in labels])
        topic_matrix = np.stack([candidate.centroid for candidate in candidates])
        similarity = cluster_matrix @ topic_matrix.T
        for row, label in enumerate(labels):
            for column, candidate in enumerate(candidates):
                if similarity[row, column] >= threshold:
                    pairs.append((float(similarity[row, column]), label, candidate.id))
    pairs.sort(key=lambda pair: (-pair[0], pair[1], pair[2]))
    chosen: dict[int, tuple[str, float]] = {}
    used: set[str] = set()
    for score, label, topic_id in pairs:
        if label not in chosen and topic_id not in used:
            chosen[label] = (topic_id, score)
            used.add(topic_id)
    return [Match(label, *chosen[label]) if label in chosen else Match(label, new_topic_id(run_id, label), None)
            for label in labels]


def item_owners(topic_items: Mapping[str, Set[str]], recency: Mapping[str, str] | None = None) -> dict[str, str]:
    """Give every item one owner among the topics that list it.

    A topic last seen days ago still lists items that moved on since, so an item can appear in several
    candidates. With ``recency`` the owner is the topic that held it last (plan v0.7 section 3.11); without
    it the smallest topic ID wins, the original rule, which depends on run IDs and so differs between
    backtest series built from identical clusters.

    Args:
        topic_items: Content item IDs per candidate topic at its latest appearance.
        recency: Sortable key of each topic's latest appearance (later sorts higher; ties: topic ID).

    Returns:
        Owner topic ID per content item ID.
    """

    owner: dict[str, str] = {}
    if recency is None:
        for topic_id in sorted(topic_items):
            for item_id in topic_items[topic_id]:
                owner.setdefault(item_id, topic_id)
        return owner
    for topic_id in sorted(topic_items, key=lambda key: (recency.get(key, ""), key)):
        owner.update(dict.fromkeys(topic_items[topic_id], topic_id))
    return owner


def shared_item_pairs(
    cluster_items: Mapping[int, Set[str]],
    topic_items: Mapping[str, Set[str]],
    *,
    min_overlap: float,
    recency: Mapping[str, str] | None = None,
) -> list[tuple[int, float, int, str]]:
    """List every (cluster, topic) pair whose shared items reach `min_overlap`, best first.

    Args:
        cluster_items: Content item IDs per cluster label of this run.
        topic_items: Content item IDs per candidate topic at its latest appearance before this run.
        min_overlap: Minimum share of a cluster's items that must come from the topic.
        recency: Topic recency for `item_owners`; None keeps the smallest-topic-ID rule.

    Returns:
        `(shared, overlap, label, topic_id)` tuples sorted by descending shared count, then overlap,
        then label and topic ID.
    """

    owner = item_owners(topic_items, recency)
    pairs: list[tuple[int, float, int, str]] = []
    for label in sorted(cluster_items):
        items = cluster_items[label]
        if not items:
            continue
        shared = Counter(owner[item_id] for item_id in items if item_id in owner)
        for topic_id, count in shared.items():
            overlap = count / len(items)
            if overlap >= min_overlap:
                pairs.append((count, overlap, label, topic_id))
    pairs.sort(key=lambda pair: (-pair[0], -pair[1], pair[2], pair[3]))
    return pairs


def centred(vector: np.ndarray, mean: np.ndarray) -> np.ndarray:
    """Return `vector - mean`, L2-normalized (unchanged direction when the norm is zero).

    Raw centroids of unrelated topics are 0.91-0.96 alike (v0.4 round 0); subtracting a mean centroid
    removes the shared direction so cosine separates subjects.

    Args:
        vector: Vector to centre.
        mean: Mean vector to subtract.

    Returns:
        Centred, normalized vector.
    """

    shifted = vector - mean
    norm = float(np.linalg.norm(shifted))
    return shifted / norm if norm else shifted


def top_term_weights(docs_tokens: Sequence[str | None], top_n: int = 30) -> dict[str, float]:
    """Build an L2-normalized top-term frequency map from stored keyword tokens (ADR-0042).

    Args:
        docs_tokens: Stored `keyword_tokens` strings per document (None where absent).
        top_n: Maximum distinct terms retained per cluster.

    Returns:
        L2-normalized `{term: weight}` dictionary; empty when no tokens are present.
    """

    counts: Counter[str] = Counter()
    for encoded in docs_tokens:
        if not encoded:
            continue
        for part in encoded.split():
            if part != "|":
                counts[part] += 1
    if not counts:
        return {}
    top = counts.most_common(top_n)
    norm = float(np.sqrt(sum(count * count for _, count in top)))
    return {term: count / norm for term, count in top} if norm > 0 else {}


def lexical_cosine(first: Mapping[str, float] | None, second: Mapping[str, float] | None) -> float:
    """Compute the cosine dot product between two L2-normalized sparse term weight maps.

    Args:
        first: First normalized term map (or None).
        second: Second normalized term map (or None).

    Returns:
        Dot product in `[0, 1]`, or `0.0` when either map is empty.
    """

    if not first or not second:
        return 0.0
    if len(first) > len(second):
        first, second = second, first
    return float(sum(weight * second[term] for term, weight in first.items() if term in second))


def join_split_clusters(
    pairs: Sequence[tuple[int, float, int, str]],
    chosen: Mapping[int, str],
    primary: Mapping[str, int],
    centroids: Mapping[int, np.ndarray] | None,
    *,
    join_min_overlap: float,
    join_min_cos: float | None,
    join_min_lex_cos: float | None = None,
    cluster_lex: Mapping[int, Mapping[str, float]] | None = None,
) -> dict[int, str]:
    """Let clusters left unmatched by the one-to-one pass join the topic they split from.

    A cluster joins a topic another cluster already continued when at least `join_min_overlap` of its
    items were the topic's members and, with `join_min_cos`, its centroid has at least that cosine with
    the centroid of the cluster that kept the topic, both centred on the mean centroid of the run.
    When `join_min_lex_cos` is set (ADR-0042), the joining cluster must also share at least that top-term
    lexical cosine with the kept cluster so distinct carved events are not pulled back into broad containers.

    Args:
        pairs: `shared_item_pairs` output, best first.
        chosen: Topic per cluster label from the one-to-one pass.
        primary: Cluster label that kept each continued topic.
        centroids: L2-normalized centroid per cluster label; required with `join_min_cos`.
        join_min_overlap: Minimum share of the cluster's items from the topic, in (0, 1].
        join_min_cos: Minimum centred cosine with the kept cluster; None disables the guard.
        join_min_lex_cos: Minimum lexical top-term cosine with the kept cluster; None disables it.
        cluster_lex: Normalized top-term weight map per cluster label; used with `join_min_lex_cos`.

    Returns:
        Topic ID per joining cluster label.

    Raises:
        ValueError: `join_min_cos` set without centroids.
    """

    if not pairs:
        # A run without clusters (REPROCESS, too few documents) has nothing to join and no centroids.
        return {}
    if join_min_cos is not None and not centroids:
        raise ValueError("join_min_cos needs cluster centroids")
    mean = np.mean(np.stack(list(centroids.values())), axis=0) if join_min_cos is not None and centroids else None
    joins: dict[int, str] = {}
    for _count, overlap, label, topic_id in pairs:
        # Pairs are best first, so a split part joins the topic it shares the most items with.
        if label in chosen or label in joins or topic_id not in primary or overlap < join_min_overlap:
            continue
        if mean is not None and centroids is not None and float(
                centred(centroids[label], mean) @ centred(centroids[primary[topic_id]], mean)) < join_min_cos:
            continue
        if join_min_lex_cos is not None and join_min_lex_cos > 0.0 and cluster_lex is not None:
            if lexical_cosine(cluster_lex.get(label), cluster_lex.get(primary[topic_id])) < join_min_lex_cos:
                continue
        joins[label] = topic_id
    return joins


# A split is ambiguous when another cluster holds at least this share of the leading cluster's shared items.
SPLIT_ANCHOR_RATIO = 0.5
# The contender takes the topic only with a decisive anchor lead: at least this many times the leader's anchors and
# this many more. Anchors mix centroid representatives with a random sample, so near ties are noise (66k replay:
# a 13-vs-10 lead moved a Shark Bình trial topic to an unrelated cluster).
SPLIT_ANCHOR_MIN_FACTOR = 2.0
SPLIT_ANCHOR_MIN_LEAD = 3


def prefer_anchor_holders(
    pairs: Sequence[tuple[int, float, int, str]],
    cluster_items: Mapping[int, Set[str]],
    topic_items: Mapping[str, Set[str]],
    anchors: Mapping[str, Set[str]],
    *,
    min_topic_share: float = 0.0,
    ratio: float = SPLIT_ANCHOR_RATIO,
) -> list[tuple[int, float, int, str]]:
    """Reorder `shared_item_pairs` so that, on an ambiguous split, the part holding the topic's anchors continues it.

    A topic that mixed two stories splits into clusters of similar shared counts; the bare count then hands the ID
    (and its analysis and trend) to whichever part is larger, even when the topic was named after the other one
    (v0.9.1 plan 2.1, Thân Nhơn/Sơn La: 45 vs 40 shared items, all representatives in the 40). Anchors are the
    representative and sample items of the topic's latest appearance, the evidence its name and analysis came from.
    Among the clusters whose shared count reaches `ratio` of the leader's, the one with a decisive anchor lead
    (`SPLIT_ANCHOR_MIN_FACTOR` times and `SPLIT_ANCHOR_MIN_LEAD` more than the leader) is moved ahead of it; clear
    splits (one dominant part) and close anchor counts keep the count order.

    Args:
        pairs: `shared_item_pairs` output, best first.
        cluster_items: Content item IDs per cluster label of this run.
        topic_items: Content item IDs per candidate topic at its latest appearance.
        anchors: Anchor content item IDs per candidate topic.
        min_topic_share: Same one-to-one gate as `match_by_shared_items`; pairs failing it never lead or contend.
        ratio: Share of the leader's shared count a cluster needs to contend.

    Returns:
        The pairs in matching order.
    """

    def eligible(count: int, topic_id: str) -> bool:
        return min_topic_share <= 0.0 or count / max(len(topic_items.get(topic_id, ())), 1) >= min_topic_share

    by_topic: dict[str, list[tuple[int, float, int, str]]] = defaultdict(list)
    for pair in pairs:
        if eligible(pair[0], pair[3]):
            by_topic[pair[3]].append(pair)
    promoted: dict[tuple[int, str], int] = {}
    for topic_id, group in by_topic.items():
        anchor_set = anchors.get(topic_id)
        if len(group) < 2 or not anchor_set:
            continue
        leader = group[0]
        held = {pair[2]: len(cluster_items[pair[2]] & anchor_set) for pair in group}
        needed = max(SPLIT_ANCHOR_MIN_FACTOR * held[leader[2]], held[leader[2]] + SPLIT_ANCHOR_MIN_LEAD)
        contenders = [pair for pair in group[1:] if pair[0] >= ratio * leader[0] and held[pair[2]] >= needed]
        if contenders:
            best = max(contenders, key=lambda pair: (held[pair[2]], pair[0], -pair[2]))
            promoted[(best[2], topic_id)] = leader[0]
    if not promoted:
        return list(pairs)
    return sorted(pairs, key=lambda pair: (-promoted.get((pair[2], pair[3]), pair[0]), (pair[2], pair[3]) not in promoted,
                                           -pair[1], pair[2], pair[3]))


# A topic no cluster continued counts as absorbed when at least this share of its latest items sit in one topic
# that this run continued or created (v0.9.1 plan 3.7: Shark Thủy 167 -> 467, Quán Nhà Haha 26 -> 103) and both
# centroids, centred on the run mean, are this alike. Prod replay of 2026-12-05: true duplicates scored 0.94-1.0,
# small events swallowed by an unrelated broad cluster scored below 0.92 (air pollution -> showbiz: -0.01).
ABSORBED_MIN_SHARE = 0.5
ABSORBED_MIN_COS = 0.93


def absorbed_topics(topic_items: Mapping[str, Set[str]], item_topic: Mapping[str, str], seen: Set[str],
                    *, cosine: Callable[[str, str], float | None] | None = None, min_share: float = ABSORBED_MIN_SHARE,
                    min_cos: float = ABSORBED_MIN_COS) -> dict[str, tuple[str, float]]:
    """Find candidate topics this run did not continue whose items moved, mostly, into one topic of this run.

    Such a topic still shows as ACTIVE for a day next to the topic that took its story, which reads as a duplicate.
    Marking it is display state only: it stays a matching candidate, so a later cluster can still continue it
    (retiring it from matching was measured in v0.7 round 2 and fragmented later runs).

    Args:
        topic_items: Content item IDs per candidate topic at its latest appearance before this run.
        item_topic: Topic each content item was assigned to in this run.
        seen: Topics written by this run (continued, joined or created).
        cosine: Centred cosine between a candidate topic and a topic of this run, or None when unknown; None skips
            the similarity check.
        min_share: Minimum share of the topic's items held by one topic of this run.
        min_cos: Minimum `cosine` for the topic to count as a duplicate of its holder.

    Returns:
        `(absorbing topic ID, share)` per absorbed topic ID.
    """

    absorbed: dict[str, tuple[str, float]] = {}
    for topic_id in sorted(topic_items):
        items = topic_items[topic_id]
        if topic_id in seen or not items:
            continue
        holders = Counter(item_topic[item] for item in items if item in item_topic and item_topic[item] != topic_id)
        if not holders:
            continue
        holder, count = min(holders.items(), key=lambda entry: (-entry[1], entry[0]))
        share = count / len(items)
        if share < min_share:
            continue
        similarity = cosine(topic_id, holder) if cosine is not None else None
        if cosine is not None and (similarity is None or similarity < min_cos):
            continue
        absorbed[topic_id] = (holder, round(share, 4))
    return absorbed


def match_by_shared_items(
    cluster_items: Mapping[int, Set[str]],
    topic_items: Mapping[str, Set[str]],
    *,
    min_overlap: float,
    run_id: str,
    min_topic_share: float = 0.0,
    join_min_overlap: float | None = None,
    join_min_cos: float | None = None,
    join_min_lex_cos: float | None = None,
    centroids: Mapping[int, np.ndarray] | None = None,
    cluster_lex: Mapping[int, Mapping[str, float]] | None = None,
    recency: Mapping[str, str] | None = None,
    anchors: Mapping[str, Set[str]] | None = None,
) -> list[Match]:
    """Greedily pair clusters and topics by the content items they share.

    `shared(C, T)` counts the items of cluster C that were members of topic T at T's latest
    appearance; `overlap = shared / |C|`. Pairs below `min_overlap` are dropped so a large new cluster
    that happens to hold a few old items cannot take the topic. When `min_topic_share > 0` (ADR-0042),
    one-to-one continuation also requires `shared / |T| >= min_topic_share`, preventing a small newly
    carved event from hijacking a broad container topic's ID. Remaining pairs are taken by descending
    `shared` (absolute count), so when a topic splits, the part keeping most of its old items keeps
    the ID unless `anchors` show the topic's own evidence went to a comparable part (v0.9.1 plan 3.7); ties
    break on overlap, then label, then topic ID. Each cluster and topic is used at most once.

    Args:
        cluster_items: Content item IDs per cluster label of this run.
        topic_items: Content item IDs per candidate topic at its latest appearance before this run.
        min_overlap: Minimum share of a cluster's items that must come from the topic, in (0, 1].
        run_id: Pipeline run ID used for new topic IDs.
        min_topic_share: Minimum share of a topic's previous items required to continue its ID; 0 disables it.
        join_min_overlap: When set, clusters left over may join a continued topic (`join_split_clusters`).
        join_min_cos: Cosine guard of the join; None disables it.
        join_min_lex_cos: Lexical top-term cosine guard of the join; None disables it.
        centroids: Cluster centroids, required when `join_min_cos` is set.
        cluster_lex: Normalized top-term maps per cluster label, used when `join_min_lex_cos` is set.
        recency: Topic recency for `item_owners`; None keeps the smallest-topic-ID rule.
        anchors: Representative/sample content items per topic; on an ambiguous split the part holding more of
            them continues the topic (`prefer_anchor_holders`). None keeps the shared-count order.

    Returns:
        One match per cluster, ordered by label; `similarity` holds the overlap.

    Raises:
        ValueError: `join_min_cos` set without centroids.
    """

    labels = sorted(cluster_items)
    pairs = shared_item_pairs(cluster_items, topic_items, min_overlap=min_overlap, recency=recency)
    if anchors:
        pairs = prefer_anchor_holders(pairs, cluster_items, topic_items, anchors, min_topic_share=min_topic_share)
    chosen: dict[int, str] = {}
    primary: dict[str, int] = {}
    overlap_of = {(label, topic_id): overlap for _count, overlap, label, topic_id in pairs}
    for count, _overlap, label, topic_id in pairs:
        if label in chosen or topic_id in primary:
            continue
        if min_topic_share > 0.0 and count / max(len(topic_items[topic_id]), 1) < min_topic_share:
            continue
        chosen[label] = topic_id
        primary[topic_id] = label
    joins = join_split_clusters(pairs, chosen, primary, centroids, join_min_overlap=join_min_overlap,
                                join_min_cos=join_min_cos, join_min_lex_cos=join_min_lex_cos,
                                cluster_lex=cluster_lex) if join_min_overlap else {}
    matches = []
    for label in labels:
        topic_id = chosen.get(label) or joins.get(label)
        if topic_id is None:
            matches.append(Match(label, new_topic_id(run_id, label), None))
        else:
            matches.append(Match(label, topic_id, overlap_of[(label, topic_id)], joined=label in joins))
    return matches


def guard_merged_clusters(
    cluster_items: Mapping[int, Set[str]],
    topic_items: Mapping[str, Set[str]],
    chosen: Mapping[int, str],
    *,
    recency: Mapping[str, str],
    min_items: int,
    min_share: float,
    trending: Set[str] = frozenset(),
    trend_min_items: int = 0,
) -> dict[int, dict[str, str]]:
    """Find clusters that merge two or more live topics and hand their old items back (v0.7 T5, ADR-0026).

    HDBSCAN sometimes puts two topics into one cluster; the one-to-one match then gives the whole cluster
    to one topic and the other topic loses its items. Each item belongs to its owner: the most recent
    topic that held it. A topic last seen days ago still lists items that moved on since, and counting
    those would let stale topics claim clusters and come back to life. A cluster counts as a merge when
    at least two topics each qualify: they own `min_items` of its items and `min_share` of the cluster,
    or (plan v0.9 section 3.5) they carry an open trend and own `trend_min_items` of its items, whatever
    their share. A trending topic that qualifies and lost the cluster is handed its items back even when
    it is the only one that qualifies. Their items go back to them; every other item of the cluster
    follows `chosen`.

    The trend rule exists because a broad container topic (traffic accidents, labour) swallows an event
    that is trending: the event is a small share of the merged cluster, so the share rule never fires and
    the trend is left on a topic with no items (bt-66k-v08-notx-r2, 03/11 23:00: the plane-crash topic carrying
    the Learjet trend owned 173 of 608 items, 0.28, and lost them to the traffic topic).

    Args:
        cluster_items: Content item IDs per cluster label of this run.
        topic_items: Content item IDs per candidate topic at its latest appearance before this run.
        chosen: Topic per cluster label from matching (existing or new topic ID).
        recency: Sortable key of each topic's latest appearance (later sorts higher; ties: topic ID).
        min_items: Minimum items of a topic in the cluster; 0 disables the share rule.
        min_share: Minimum share of the cluster's items from that topic, in (0, 1].
        trending: Topics with an open trend before this run.
        trend_min_items: Minimum items of a trending topic in the cluster; 0 disables the trend rule.

    Returns:
        For each guarded cluster label, the topic of each item that goes back to a merged topic other
        than the chosen one; clusters not guarded are absent.
    """

    if min_items <= 0 and (trend_min_items <= 0 or not trending):
        return {}
    owner = item_owners(topic_items, recency)
    guarded: dict[int, dict[str, str]] = {}

    def qualifies(topic_id: str, count: int, size: int) -> bool:
        """Return True when a topic's items in a cluster are enough to count it as merged there."""

        if min_items > 0 and count >= min_items and count / size >= min_share:
            return True
        return trend_min_items > 0 and topic_id in trending and count >= trend_min_items

    for label in sorted(cluster_items):
        items = cluster_items[label]
        if not items:
            continue
        counts = Counter(owner[item] for item in items if item in owner)
        merged = {topic_id for topic_id, count in counts.items() if qualifies(topic_id, count, len(items))}
        target = chosen[label]
        # A trending topic that lost the cluster takes its items back even when nothing else qualifies:
        # the topic that won may be a container far below min_items (or the share rule may be off).
        if len(merged) < 2 and not (trend_min_items > 0 and (merged - {target}) & trending):
            continue
        moved = {item: owner[item] for item in sorted(items) if owner.get(item) in merged and owner[item] != target}
        if moved:
            guarded[label] = moved
    return guarded
