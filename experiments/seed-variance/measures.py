"""Pure measurements of the seed study: event clusters, fate of a cluster under another seed, best branch of a tree."""

from __future__ import annotations

from collections.abc import Iterable, Mapping, Sequence

import numpy as np

HALF, OWN_SHARE, FRAGMENT_SHARE = 0.5, 0.6, 0.1


def own_cluster(labels: np.ndarray, event: np.ndarray, known: np.ndarray) -> tuple[bool, float, float]:
    """Tell whether an event has a cluster of its own.

    Args:
        labels: Cluster per post; -1 is no cluster.
        event: Mask of the posts of the event.
        known: Mask of the posts that carry a certain label; others are ignored.

    Returns:
        Whether one cluster holds at least half of the event and is at least 60% about it, then the share of the event
        and the purity of the cluster holding most of it (zeros without a cluster).
    """

    inside = labels[event & known]
    inside = inside[inside >= 0]
    if not len(inside):
        return False, 0.0, 0.0
    counts = np.bincount(inside)
    best = int(counts.argmax())
    coverage = counts[best] / int((event & known).sum())
    purity = counts[best] / int(((labels == best) & known).sum())
    return bool(coverage >= HALF and purity >= OWN_SHARE), float(coverage), float(purity)


def fate(old: np.ndarray, labels: np.ndarray) -> str:
    """Classify what another clustering did to one cluster.

    Args:
        old: Mask of the posts of the original cluster.
        labels: New cluster per post; -1 is no cluster.

    Returns:
        `kept` (same cluster), `glued` (inside a cluster made mostly of other posts), `split` (spread over clusters) or
        `dissolved` (mostly left alone).
    """

    inside = labels[old]
    inside = inside[inside >= 0]
    if not len(inside):
        return "dissolved"
    counts = np.bincount(inside)
    best, size = int(counts.argmax()), int(old.sum())
    if counts[best] / size >= HALF:
        return "kept" if counts[best] / int((labels == best).sum()) >= HALF else "glued"
    return "split" if len(inside) / size >= HALF else "dissolved"


def hot_clusters(labels: np.ndarray, recent: np.ndarray, source: np.ndarray, channel: np.ndarray, *, posts: int = 40, channels: int = 10,
                 sources: int = 3) -> set[int]:
    """Return the clusters whose last 24 hours could open a trend.

    Args:
        labels: Cluster per post; negative is no cluster.
        recent: Mask of the posts of the last 24 hours.
        source: Source number per post.
        channel: Channel number per post; -1 is unknown.
        posts: Posts needed.
        channels: Distinct known channels needed.
        sources: Distinct sources needed.

    Returns:
        Labels reaching all three numbers.
    """

    inside = recent & (labels >= 0)
    result = set()
    for label in np.flatnonzero(np.bincount(labels[inside]) >= posts) if inside.any() else ():
        members = inside & (labels == label)
        if len(set(channel[members].tolist()) - {-1}) >= channels and len(set(source[members].tolist())) >= sources:
            result.add(int(label))
    return result


def matched(old: np.ndarray, new: np.ndarray, shared: np.ndarray) -> set[int]:
    """Return the new clusters that are the same as some old cluster.

    Args:
        old: Old cluster per post; negative is no cluster.
        new: New cluster per post; negative is no cluster.
        shared: Mask of the posts both clusterings saw; others are ignored.

    Returns:
        New labels holding at least half of an old cluster, half of which came from that cluster.
    """

    result = set()
    old, new = old[shared], new[shared]
    for label in set(old[old >= 0].tolist()):
        mask = old == label
        if fate(mask, new) == "kept":
            inside = new[mask]
            result.add(int(np.bincount(inside[inside >= 0]).argmax()))
    return result


def event_scores(windows: Iterable[tuple[np.ndarray, np.ndarray, np.ndarray]]) -> tuple[float, float, float]:
    """Score one event over several windows as if topics were matched perfectly.

    Args:
        windows: For each window the cluster labels, the mask of the event and the mask of posts with a certain label.

    Returns:
        Coverage (event posts inside clusters that are at least 60% about it), purity of those clusters, and the mean
        number of clusters holding at least a tenth of the event. Zeros when nothing was found.
    """

    total = right = clustered = 0
    pieces = []
    for labels, event, known in windows:
        event = event & known
        if not event.any():
            continue
        total += int(event.sum())
        inside = labels[event]
        counts = np.bincount(inside[inside >= 0]) if (inside >= 0).any() else np.zeros(0, dtype=int)
        pieces.append(int((counts >= FRAGMENT_SHARE * event.sum()).sum()))
        for label in np.flatnonzero(counts):
            size = int(((labels == label) & known).sum())
            if counts[label] / size >= OWN_SHARE:
                right += int(counts[label])
                clustered += size
    if not total:
        return 0.0, 0.0, 0.0
    return right / total, right / clustered if clustered else 0.0, float(np.mean(pieces))


def checks_met(scores: tuple[float, float, float], limits: Mapping[str, float]) -> int:
    """Count how many of the three clustering expectations of an event are met.

    Args:
        scores: Output of `event_scores`.
        limits: `coverage_min`, `purity_min` and `fragments_max` of the benchmark.

    Returns:
        Number from 0 to 3; an event without any cluster meets none.
    """

    coverage, purity, pieces = scores
    if not pieces:
        return 0
    return int(coverage >= limits["coverage_min"]) + int(purity >= limits["purity_min"]) + int(pieces <= limits["fragments_max"])


def spread(values: Sequence[float]) -> dict[str, float]:
    """Summarise one number over seeds.

    Args:
        values: One value per seed, at least two.

    Returns:
        Mean, sample standard deviation, lowest and highest value.
    """

    data = np.asarray(values, dtype=float)
    return {"mean": round(float(data.mean()), 3), "sd": round(float(data.std(ddof=1)), 3), "min": float(data.min()), "max": float(data.max())}


def best_branch(children: np.ndarray, story: np.ndarray, *, min_size: int, purity: float = 0.9, coverage: float = HALF) -> dict:
    """Find the branch of a merge tree that isolates a story best.

    Args:
        children: Merge table `(n - 1, 2)`; IDs from n upward are earlier merges, as in scikit-learn and SciPy.
        story: Mask of the story over the n leaves.
        min_size: Smallest branch considered.
        purity: Share of the branch that must be the story.
        coverage: Share of the story the branch must hold.

    Returns:
        `separable`, plus `size`, `purity` and `coverage` of the branch with the highest F1.
    """

    leaves, total = len(story), int(story.sum())
    sizes, hits = np.ones(2 * leaves - 1, dtype=int), np.zeros(2 * leaves - 1, dtype=int)
    hits[:leaves] = story
    for index, (left, right) in enumerate(np.asarray(children, dtype=int)):
        sizes[leaves + index] = sizes[left] + sizes[right]
        hits[leaves + index] = hits[left] + hits[right]
    return best_group(sizes, hits, total, min_size=min_size, purity=purity, coverage=coverage)


def best_group(sizes: np.ndarray, hits: np.ndarray, total: int, *, min_size: int, purity: float = 0.9, coverage: float = HALF) -> dict:
    """Pick the group that isolates a story best among candidate groups.

    Args:
        sizes: Posts per group.
        hits: Story posts per group.
        total: Story posts overall.
        min_size: Smallest group considered.
        purity: Share of the group that must be the story.
        coverage: Share of the story the group must hold.

    Returns:
        `separable`, plus `size`, `purity` and `coverage` of the passing group with the highest F1, or of the highest F1
        overall when none passes.
    """

    sizes, hits = np.asarray(sizes), np.asarray(hits)
    allowed = sizes >= min_size
    if not allowed.any() or not total:
        return {"separable": False, "size": 0, "purity": 0.0, "coverage": 0.0}
    score = np.where(allowed, 2 * hits / (sizes + total), -1.0)
    passing = allowed & (hits >= purity * sizes) & (hits >= coverage * total)
    best = int(np.where(passing, score, -1.0).argmax() if passing.any() else score.argmax())
    return {"separable": bool(passing.any()), "size": int(sizes[best]), "purity": round(float(hits[best] / sizes[best]), 3),
            "coverage": round(float(hits[best] / total), 3)}
