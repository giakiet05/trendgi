"""Score a backtest series against a list of real events (pure functions, standard library only).

The prod window has no label per post, so it is scored one level up: each event has a name and a set of posts that
certainly belong to it. Terms:
    event posts     posts that certainly belong to one event; every other post is unknown and never counts for or against.
    topic posts     every post a topic held in any run of the series.
    topic's event   the event with most of the topic's event posts, when it holds at least `OWN_MIN_POSTS` of them and at
                    least `OWN_MIN_SHARE` of the topic's event posts.
    mixed topic     a topic with at least `OWN_MIN_POSTS` event posts but no event with that share of them.
    unlisted topic  a topic with fewer event posts than that: a new story, reported but never scored.
    may merge       events that may share one topic or have one each, because both readings are defensible. A topic that holds
                    such partners counts for each of them that has no topic of its own, and their posts are added up when
                    the share of the topic's event is measured.
    held event      an event the topic took a real part of: at least `OWN_MIN_POSTS` of its posts and `HELD_MIN_SHARE` of all
                    its posts. A topic that holds two events merged them.
    live topic      a topic that is not marked as removed when the series ends.
    event state     `one` or `several` live topics of its own; `merged` when it has none but a live topic holds it; else `missing`.
"""

from __future__ import annotations

import re
from collections import Counter, defaultdict
from collections.abc import Mapping, Sequence
from dataclasses import dataclass, field
from itertools import combinations

OWN_MIN_POSTS = 8
OWN_MIN_SHARE = 0.5
HELD_MIN_SHARE = 0.25


@dataclass(frozen=True)
class SeriesTopic:
    """One topic of a series.

    Attributes:
        topic_id: Topic ID.
        name: Name at the end of the series.
        removed: Whether the topic was merged away or taken down by the end.
        posts: Every post the topic held in any run.
        facet_names: Names of its content facets, or None when the series ran without facets.
        trends: Trends opened on the topic.
    """

    topic_id: str
    name: str
    removed: bool
    posts: frozenset[str]
    facet_names: tuple[str, ...] | None = None
    trends: int = 0


@dataclass
class EventResult:
    """What a series made of one event.

    Attributes:
        live: Live topics about the event, the largest first.
        created: Topics about the event ever created, live or not.
        trend_topics: Topics about the event that opened a trend, live or not.
    """

    live: list[SeriesTopic] = field(default_factory=list)
    created: int = 0
    trend_topics: int = 0


def validate_events(document: Mapping) -> dict:
    """Check an `events.json` document.

    Args:
        document: Parsed JSON.

    Returns:
        The events keyed by ID.

    Raises:
        ValueError: The share of due trends is missing or out of range, an event lacks a field, a pattern does not compile, a pair names an unknown event,
            or a pair is both forbidden and allowed to merge.
    """

    share = document["meta"].get("due_trends_min_share")
    if share is None or not 0 <= share <= 1:
        raise ValueError(f"meta.due_trends_min_share must be between 0 and 1, not {share!r}")
    events = document["events"]
    for key, event in events.items():
        missing = {"name", "kind", "should_open", "posts_from", "post_patterns"} - set(event)
        if missing:
            raise ValueError(f"event {key} lacks {sorted(missing)}")
        if event["kind"] not in ("EVENT", "INCIDENT") or event["posts_from"] not in ("all", "any"):
            raise ValueError(f"event {key} has an invalid kind or posts_from")
        if event["kind"] == "INCIDENT" and event.get("facets"):
            raise ValueError(f"event {key} is an incident, which has no facets")
        for pattern in (event["post_patterns"], event.get("post_excludes") or "", *(facet["patterns"] for facet in event.get("facets") or ())):
            try:
                re.compile(pattern)
            except re.error as error:
                raise ValueError(f"event {key} has an invalid pattern {pattern!r}") from error
    for kind in ("must_not_merge", "may_merge"):
        for group in document.get(kind, ()):
            unknown = set(group["events"]) - set(events)
            if unknown or len(set(group["events"])) < 2:
                raise ValueError(f"{kind} group {group['events']} is too small or names unknown events {sorted(unknown)}")
    both = _pairs(document["must_not_merge"]).keys() & _pairs(document.get("may_merge", ())).keys()
    if both:
        raise ValueError(f"pairs both forbidden and allowed to merge: {sorted(map(sorted, both))}")
    return dict(events)


def _pairs(groups: Sequence[Mapping]) -> dict[frozenset[str], str]:
    """Return every pair of events inside the groups with the reason of its group."""

    return {frozenset(pair): group["why"] for group in groups for pair in combinations(group["events"], 2)}


def pick_event_posts(events: Mapping[str, Mapping], topics: Mapping[str, Mapping[str, frozenset[str]]], openings: Mapping[str, str],
                     min_posts: int) -> dict[str, list[str]]:
    """Choose the posts that certainly belong to each event.

    A post qualifies when the reference series put it in a topic of the event (every series that has one, or any of them for
    `posts_from: any`), its opening names the event, and it qualifies for no other event. An event no series found takes every
    post that names it.

    Args:
        events: Output of `validate_events`.
        topics: Posts per topic ID, per reference series.
        openings: Opening text of every post of the window.
        min_posts: Events with fewer posts are left out.

    Returns:
        Sorted post IDs per event.
    """

    chosen: dict[str, set[str]] = {}
    for key, event in events.items():
        held = [frozenset().union(*(topics[series].get(topic, frozenset()) for topic in ids)) for series, ids in (event.get("topics") or {}).items()]
        if not held:
            candidates = frozenset(openings)
        else:
            candidates = frozenset.union(*held) if event["posts_from"] == "any" else frozenset.intersection(*held)
        names, excludes = re.compile(event["post_patterns"], re.IGNORECASE), event.get("post_excludes")
        excluded = re.compile(excludes, re.IGNORECASE) if excludes else None
        chosen[key] = {post for post in candidates if names.search(openings.get(post, ""))
                       and not (excluded and excluded.search(openings[post]))}
    count = Counter(post for posts in chosen.values() for post in posts)
    unique = {key: sorted(post for post in posts if count[post] == 1) for key, posts in chosen.items()}
    return {key: posts for key, posts in unique.items() if len(posts) >= min_posts}


def topic_event(posts: frozenset[str], event_of: Mapping[str, str], partners: Mapping[str, frozenset[str]] | None = None) -> str | None:
    """Return the event a topic is about, or None for a mixed or unlisted topic.

    Args:
        posts: Posts of the topic.
        event_of: Event per event post.
        partners: Events each event may merge with; their posts do not make a topic mixed.
    """

    counts = Counter(event_of[post] for post in posts if post in event_of)
    if not counts:
        return None
    event, count = min(counts.items(), key=lambda item: (-item[1], item[0]))
    together = count + sum(counts[partner] for partner in (partners or {}).get(event, ()))
    return event if count >= OWN_MIN_POSTS and together / sum(counts.values()) >= OWN_MIN_SHARE else None


def held_events(posts: frozenset[str], event_posts: Mapping[str, Sequence[str]]) -> list[str]:
    """Return every event a topic took a real part of, in alphabetical order.

    Args:
        posts: Posts of the topic.
        event_posts: Posts per event.
    """

    held = []
    for event, members in sorted(event_posts.items()):
        count = len(posts.intersection(members))
        if count >= OWN_MIN_POSTS and count / len(members) >= HELD_MIN_SHARE:
            held.append(event)
    return held


def check_facets(event: Mapping, topic: SeriesTopic) -> dict | None:
    """Compare a topic's facets with what its event needs.

    Args:
        event: Entry of `events.json`.
        topic: Largest live topic of the event.

    Returns:
        Whether the check passed and the parts that are missing; None when the event has no expectation or the series ran
        without facets. An incident must have no facets.
    """

    if topic.facet_names is None or (event["kind"] == "EVENT" and not event.get("facets")):
        return None
    if event["kind"] == "INCIDENT":
        return {"met": not topic.facet_names, "missing": [], "unexpected": list(topic.facet_names)}
    missing = [facet["name"] for facet in event["facets"] if not any(re.search(facet["patterns"], name, re.IGNORECASE) for name in topic.facet_names)]
    return {"met": not missing, "missing": missing, "unexpected": []}


def score_events(document: Mapping, event_posts: Mapping[str, Sequence[str]], topics: Sequence[SeriesTopic]) -> dict:
    """Score one series.

    Args:
        document: Valid `events.json`.
        event_posts: Posts per event, from `pick_event_posts`.
        topics: Every topic of the series.

    Returns:
        Totals over all events and over the large ones, the distinct forbidden pairs a live topic holds, every topic that holds
        several events, the mixed topics, the due trends with their pass mark, and one row per event. An event that should open a
        trend but did not is listed, never a failure on its own: only the share over all of them passes or fails.
    """

    events = {key: document["events"][key] for key in event_posts}
    event_of = {post: event for event, posts in event_posts.items() for post in posts}
    large = {key for key, posts in event_posts.items() if len(posts) >= document["meta"]["large_posts"]}
    results: dict[str, EventResult] = defaultdict(EventResult)
    partners: dict[str, frozenset[str]] = defaultdict(frozenset)
    for pair in _pairs(document.get("may_merge", ())):
        for event in pair:
            partners[event] |= pair - {event}
    unlisted, mixed, live_held, shared = 0, [], set(), []
    for topic in topics:
        if not topic.removed:
            live_held.update(held_events(topic.posts, event_posts))
        event = topic_event(topic.posts, event_of, partners)
        if event is None:
            if sum(post in event_of for post in topic.posts) >= OWN_MIN_POSTS:
                mixed.append({"topic_id": topic.topic_id, "name": topic.name, "removed": topic.removed, "trends": topic.trends})
            else:
                unlisted += not topic.removed
            continue
        result = results[event]
        result.created += 1
        result.trend_topics += topic.trends > 0
        if not topic.removed:
            result.live.append(topic)
        shared += [(partner, topic) for partner in held_events(topic.posts, event_posts) if partner in partners[event]]
    own_live, own_trends = ({key for key, result in results.items() if getattr(result, name)} for name in ("live", "trend_topics"))
    for partner, topic in shared:
        # Merging these events is as good as splitting them, so the shared topic stands in for the one the partner lacks.
        if partner not in own_live and not topic.removed:
            results[partner].live.append(topic)
        if partner not in own_trends and topic.trends:
            results[partner].trend_topics = 1
    held_by_any = frozenset().union(*(topic.posts for topic in topics)) if topics else frozenset()
    rows = []
    for key, event in events.items():
        result = results[key]
        result.live.sort(key=lambda topic: (-len(topic.posts), topic.topic_id))
        posts = event_posts[key]
        state = "several" if len(result.live) > 1 else "one" if result.live else "merged" if key in live_held else "missing"
        rows.append({"event": key, "name": event["name"], "state": state, "large": key in large, "posts": len(posts), "should_open": event["should_open"],
                     "found": round(len(held_by_any.intersection(posts)) / len(posts), 4),
                     "live_topics": len(result.live), "topics_created": result.created, "trend_topics": result.trend_topics,
                     "live_names": [topic.name for topic in result.live],
                     "facets": check_facets(event, result.live[0]) if result.live else None})
    rows.sort(key=lambda row: (-row["posts"], row["event"]))
    forbidden = _pairs(document["must_not_merge"])
    merges, wrong_pairs = [], set()
    for topic in topics:
        held = held_events(topic.posts, event_posts)
        if len(held) > 1:
            pairs = [sorted(pair) for pair in combinations(held, 2) if frozenset(pair) in forbidden]
            if not topic.removed:
                wrong_pairs.update(map(tuple, pairs))
            merges.append({"topic_id": topic.topic_id, "name": topic.name, "removed": topic.removed, "events": held, "forbidden_pairs": pairs})
    due = [row for row in rows if row["should_open"] is True]
    unopened = [row["event"] for row in due if not row["trend_topics"]]
    share, needed = (len(due) - len(unopened)) / len(due) if due else None, document["meta"]["due_trends_min_share"]
    return {"due_trends": {"opened": len(due) - len(unopened), "events": len(due), "share": None if share is None else round(share, 4),
                           "min_share": needed, "met": None if share is None else share >= needed, "not_opened": unopened},
            "all": _totals(rows), "large": _totals([row for row in rows if row["large"]]),
            "forbidden_pairs_merged": len(wrong_pairs), "merged_events": merges, "mixed_topics": mixed,
            "live_topics_outside_list": unlisted, "events": rows}


def _totals(rows: Sequence[Mapping]) -> dict:
    """Add up event rows: how many events ended with one topic, with several, and how many trends were duplicates."""

    states = Counter(row["state"] for row in rows)
    due = [row for row in rows if row["should_open"] is True]
    facets = [row["facets"]["met"] for row in rows if row["facets"] is not None]
    return {"events": len(rows), **{state: states[state] for state in ("one", "several", "merged", "missing")},
            "extra_topics": sum(max(0, row["live_topics"] - 1) for row in rows), "topics_created": sum(row["topics_created"] for row in rows),
            "duplicate_trends": sum(max(0, row["trend_topics"] - 1) for row in rows),
            "due_trends": len(due), "due_trends_opened": sum(row["trend_topics"] > 0 for row in due),
            "facets_met": sum(facets) if facets else None, "facets_checked": len(facets) if facets else None}
