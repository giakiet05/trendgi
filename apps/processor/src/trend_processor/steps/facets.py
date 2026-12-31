"""Divide the large topics of a run into facets; the last part of ANALYZE_TOPICS.

Facets are an extra on top of a finished topic. A failed call keeps what is there and leaves the rest to the next run.
"""

from __future__ import annotations

import logging
from collections import Counter
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass, field
from datetime import datetime, timedelta

from pymongo.database import Database

from trend_processor.config import LLMSettings
from trend_processor.processing.cluster_judge import NAMES_SHOWN
from trend_processor.processing.llm_cache import (
    FACET_PLAN_KIND,
    FACET_SORT_KIND,
    FACET_SUMMARY_KIND,
    AnalysisCache,
    decode_facet_plan,
    decode_facet_sorting,
    decode_facet_summaries,
    encode_facet_plan,
    encode_facet_sorting,
    encode_facet_summaries,
)
from trend_processor.processing.llm_common import OK, fatal_llm_error
from trend_processor.processing.parallel import ordered_map
from trend_processor.processing.post_picker import choose_candidates, rank_members
from trend_processor.processing.sampling import pick
from trend_processor.processing.timeline import DISPLAY_TZ
from trend_processor.processing.topic_facets import (
    OTHER,
    PLAN_POSTS,
    PLAN_ROUNDS,
    UNANSWERED,
    FacetAnalyst,
    FacetName,
    PlanInput,
    SortInput,
    SummaryInput,
    choose_facets,
    choose_more_facets,
    count_places,
    facet_id,
    outside_id,
    render_plan,
    render_sort,
    render_summaries,
    settle_kind,
)
from trend_processor.steps.base import StepContext, StepError
from trend_processor.steps.matter_check import add_usage, load_texts
from trend_processor.storage.facets import (
    restore_facets,
    save_facets,
    topic_posts,
    topic_sizes,
)
from trend_processor.storage.mongo import OBSERVATIONS
from trend_processor.storage.observations import latest_interactions
from trend_processor.storage.processing import TOPICS
from trend_processor.storage.topic_checks import merged_names
from trend_processor.worker.schemas import FacetParameters, ProcessingParameters

logger = logging.getLogger("trend_processor.steps.facets")

FACET_COUNTERS = ("facet_topics", "facet_topics_divided", "facets_created", "facet_posts_sorted", "facet_summaries_written", "facet_calls_failed")
# A topic found to have no parts, or whose remaining posts gave no new part, is asked again once those posts doubled.
ASK_AGAIN_GROWTH = 2
# What a summary reads of a facet: its newest posts and those with most interactions.
NEWEST_READ, POPULAR_READ = 5, 5
SHOWN_POSTS = 3
STEP = "ANALYZE_TOPICS"


@dataclass
class TopicWork:
    """One topic while its facets are brought up to date.

    Attributes:
        topic: Topic document.
        posts: Its posts, oldest first.
        texts: Text per document ID, for the posts a call reads.
        facets: Facets it has, the ones added in this run included.
        places: What each post carries, per document ID.
        moved: The part of `places` that changed in this run.
        state: Bookkeeping kept for the next run.
        plans: Complete proposals of the current question.
    """

    topic: dict
    posts: list[dict]
    texts: dict[str, str] = field(default_factory=dict)
    facets: list[dict] = field(default_factory=list)
    places: dict[str, str] = field(default_factory=dict)
    moved: dict[str, str] = field(default_factory=dict)
    state: dict = field(default_factory=dict)
    plans: list = field(default_factory=list)

    @property
    def id(self) -> str:
        """Return the topic ID."""

        return self.topic["_id"]

    @property
    def names(self) -> list[FacetName]:
        """Return the names and scopes of the facets, in order."""

        return [FacetName(facet["name"], facet["description"]) for facet in self.facets]

    def groups(self) -> tuple[dict[str, list[str]], list[str], list[str], list[str]]:
        """Return the posts per facet, in no facet, off the topic and still to sort."""

        return count_places(self.places, self.id, [facet["id"] for facet in self.facets])

    def place(self, document_id: str, place: str) -> None:
        """Move a post."""

        if self.places.get(document_id) != place:
            self.places[document_id] = self.moved[document_id] = place


class FacetUpdater:
    """Bring the facets of a run's large topics up to date: name them, sort posts, count and summarize.

    Every phase runs its calls for all topics side by side, because one topic can hold most of the posts of a run.
    """

    def __init__(self, db: Database, analyst: FacetAnalyst, llm: LLMSettings, cache: AnalysisCache, params: ProcessingParameters,
                 evaluated_at: datetime, context: StepContext, counts: Counter[str]) -> None:
        """Wire the run.

        Args:
            db: Processor database.
            analyst: Model layer.
            llm: Language model settings.
            cache: Answer cache.
            params: Run parameters.
            evaluated_at: Evaluation time T.
            context: Job context.
            counts: Step counters, updated in place.
        """

        self._db = db
        self._analyst = analyst
        self._llm = llm
        self._cache = cache
        self._params = params
        self._rules: FacetParameters = params.facets
        self._at = evaluated_at
        self._context = context
        self._counts = counts

    def run(self) -> None:
        """Update every topic that has facets, or got posts in this run and is large enough to have some.

        Raises:
            JobCancelled: The Backend cancelled the job; nothing half-done stays, because topics are stored at the end.
        """

        restore_facets(self._db, self._context.run_id)
        if self._rules.enabled != "on":
            return
        works = self._load()
        self._counts["facet_topics"] += len(works)
        if not works:
            return
        self._plan([work for work in works if not work.facets and grown(len(work.posts), work.state.get("planned_size"))], first=True)
        divided = [work for work in works if work.facets]
        self._sort([(work, work.groups()[3]) for work in divided])
        short = [work for work in divided if self._needs_more(work)]
        self._plan(short, first=False)
        self._sort([(work, work.groups()[1]) for work in short if len(work.facets) > work.state["facets_before_asking"]])
        for work in short:
            del work.state["facets_before_asking"]
        for work in works:
            self._count(work)
        self._summarize(divided)
        for work in works:
            _held, other, off, unsorted = work.groups()
            state = {**work.state, "off_topic_size": len(off), "unsorted_size": len(unsorted)}
            save_facets(self._db, work.topic, work.posts, work.moved, work.facets, len(other), state, self._context.run_id)
            self._counts["facet_topics_divided"] += bool(work.facets)
            self._counts["facet_posts_sorted"] += len(work.moved)

    def _load(self) -> list[TopicWork]:
        """Return the topics to work on with their posts."""

        run_id = self._context.run_id
        rows = {row["_id"]: row for row in self._db[TOPICS].find(
            {"namespace": self._params.topic_namespace, "removed": None, "matter": {"$nin": [None, ""]}, "hidden": {"$ne": True},
             "$or": [{"last_run_id": run_id}, {"facets.0": {"$exists": True}}]},
            projection={"subject": 1, "matter": 1, "facets": 1, "facets_other_size": 1, "facets_state": 1}).sort("_id", 1)}
        sizes = topic_sizes(self._db, list(rows))
        works = []
        for topic_id, topic in rows.items():
            if topic.get("facets") or sizes.get(topic_id, 0) >= self._rules.min_topic_posts:
                self._context.checkpoint()
                posts = topic_posts(self._db, topic_id)
                works.append(TopicWork(topic, posts, facets=[dict(facet) for facet in topic.get("facets") or []],
                                       places={post["document_id"]: post.get("facet_id") or "" for post in posts},
                                       state={key: value for key, value in (topic.get("facets_state") or {}).items() if key in ("planned_size", "extended_size", "kind")}))
        return works

    def _call(self, kind: str, identity_key: str, evidence: str, call: Callable, encode: Callable, decode: Callable, topic_id: str):
        """Run one cached call; a failure returns None, so the other calls still finish."""

        try:
            return self._cache.analyze(kind, identity_key, evidence, call, encode, decode)
        except StepError:
            raise
        except Exception as error:
            fatal = fatal_llm_error(error)
            if fatal is not None:
                raise StepError(fatal[0], fatal[1]) from error
            logger.warning("facet call failed", exc_info=error, extra={"run_id": self._context.run_id, "step": STEP, "topic_id": topic_id, "kind": kind})
            return None

    def _parallel(self, items: Sequence, call: Callable):
        """Run calls side by side, count what they spent, and yield each item with its answer or None."""

        for item, answer in ordered_map(items, call, concurrency=self._llm.concurrency, before_submit=self._context.checkpoint):
            if answer is None:
                self._counts["facet_calls_failed"] += 1
                yield item, None
                continue
            result, hit = answer
            add_usage(self._counts, result.usage, hit, expect_no_reasoning=self._analyst.plan_identity.reasoning_effort == "none")
            yield item, result

    def _read(self, work: TopicWork, document_ids: Sequence[str]) -> list[str]:
        """Return the texts of posts, loading those not read yet."""

        missing = [document_id for document_id in document_ids if document_id not in work.texts]
        if missing:
            work.texts.update(dict.fromkeys(missing, "") | load_texts(self._db, missing))
        return [work.texts[document_id] for document_id in document_ids]

    def _needs_more(self, work: TopicWork) -> bool:
        """Tell whether too many posts about the topic are in none of its facets."""

        held, other, _off, _unsorted = work.groups()
        about = len(other) + sum(map(len, held.values()))
        return (len(work.facets) < self._rules.max_facets and len(other) > self._rules.max_other_share * about
                and grown(len(other), work.state.get("extended_size")))

    def _plan(self, works: Sequence[TopicWork], *, first: bool) -> None:
        """Ask for the facets of topics without any, or for more facets from the posts that fit none.

        Args:
            works: Topics to ask about.
            first: Whether the topics have no facets yet.
        """

        if not works:
            return
        merged = merged_names(self._db, [work.id for work in works], self._at, NAMES_SHOWN)
        jobs = []
        for work in works:
            pool = [post["document_id"] for post in work.posts] if first else work.groups()[1]
            work.plans = []
            if not first:
                work.state["facets_before_asking"] = len(work.facets)
            for attempt in range(PLAN_ROUNDS):
                texts = [text for text in self._read(work, pick(pool, PLAN_POSTS, self._params.seed + attempt)) if text.strip()]
                item = PlanInput(work.topic["subject"], work.topic["matter"], texts, self._rules.max_facets - len(work.facets), work.names,
                                 merged.get(work.id, ()))
                jobs.append((work, item, attempt))

        def plan(job: tuple[TopicWork, PlanInput, int]):
            """Ask once. The attempt is part of the key, because a small pool gives every attempt the same posts."""

            work, item, attempt = job
            return self._call(FACET_PLAN_KIND, self._analyst.plan_identity.key, f"{render_plan(item)}\n\nAttempt {attempt}", lambda: self._analyst.plan(item),
                              encode_facet_plan, decode_facet_plan, work.id)

        for (work, _item, _attempt), result in self._parallel(jobs, plan):
            if result is not None and result.status == OK:
                work.plans.append(result)
        for work in works:
            if len(work.plans) * 2 <= PLAN_ROUNDS:
                # Too few answers to go by; the next run asks again and an earlier outcome still stands.
                if first:
                    work.state.setdefault("kind", UNANSWERED)
                logger.warning("facets not planned", extra={"run_id": self._context.run_id, "step": STEP, "topic_id": work.id, "answers": len(work.plans)})
                continue
            if first:
                chosen = choose_facets(work.plans, self._rules.max_facets)
                work.state["planned_size"] = len(work.posts)
                work.state["kind"] = settle_kind(work.plans, chosen)
            else:
                chosen = choose_more_facets(work.plans, work.names, self._rules.max_facets - len(work.facets))
                work.state["extended_size"] = len(work.groups()[1])
            start = len(work.facets)
            work.facets += [{"id": facet_id(self._context.run_id, work.id, start + n), "name": facet.name, "description": facet.description, "summary": None,
                             "summarized_size": 0, "created_by_run_id": self._context.run_id} for n, facet in enumerate(chosen)]
            self._counts["facets_created"] += len(chosen)
            logger.info("facets planned", extra={"run_id": self._context.run_id, "step": STEP, "topic_id": work.id, "first": first,
                                                 "facets": [facet.name for facet in chosen]})

    def _sort(self, entries: Sequence[tuple[TopicWork, Sequence[str]]]) -> None:
        """Sort posts into the facets of their topic, many posts per call; posts of a failed call stay where they are."""

        jobs = []
        for work, document_ids in entries:
            if not document_ids:
                continue
            texts = dict(zip(document_ids, self._read(work, document_ids), strict=True))
            readable = [document_id for document_id in document_ids if texts[document_id].strip()]
            for document_id in document_ids:
                if not texts[document_id].strip():
                    work.place(document_id, outside_id(work.id, OTHER))
            size = self._rules.posts_per_call
            for start in range(0, len(readable), size):
                batch = readable[start:start + size]
                jobs.append((work, batch, SortInput(work.topic["subject"], work.topic["matter"], work.names, [texts[document_id] for document_id in batch])))

        def sort(job: tuple[TopicWork, list[str], SortInput]):
            """Sort one batch."""

            work, _batch, item = job
            return self._call(FACET_SORT_KIND, self._analyst.sort_identity.key, render_sort(item), lambda: self._analyst.sort(item),
                              encode_facet_sorting, decode_facet_sorting, work.id)

        for (work, batch, _item), result in self._parallel(jobs, sort):
            if result is None:
                continue
            for document_id, place in zip(batch, result.places, strict=True):
                work.place(document_id, work.facets[place]["id"] if isinstance(place, int) else outside_id(work.id, place))

    def _count(self, work: TopicWork) -> None:
        """Fill in the numbers and representative posts of every facet; the language model gives none of them."""

        held, other, _off, _unsorted = work.groups()
        about = len(other) + sum(map(len, held.values()))
        by_id = {post["document_id"]: post for post in work.posts}
        interactions = latest_interactions(self._db[OBSERVATIONS], [by_id[document_id]["content_item_id"] for ids in held.values() for document_id in ids],
                                           self._at) if about else {}
        since = self._at - timedelta(days=1)
        for facet in work.facets:
            members = [by_id[document_id] for document_id in held[facet["id"]]]
            facet |= {"size": len(members), "share": round(len(members) / about, 4) if about else 0.0,
                      "new_24h": sum(post["published_at"] > since for post in members),
                      "representative_document_ids": self._representatives(work, members, interactions),
                      "last_seen_at": max((post["published_at"] for post in members), default=facet.get("last_seen_at"))}

    def _representatives(self, work: TopicWork, members: Sequence[Mapping], interactions: Mapping[str, float]) -> list[str]:
        """Return the posts readers see for a facet: the most popular one of each platform, most interactions first."""

        ranked = {source: ids[:SHOWN_POSTS] for source, ids in rank_members(members, interactions).items()}
        self._read(work, [document_id for ids in ranked.values() for document_id in ids])
        count = {post["document_id"]: interactions.get(post["content_item_id"], -1.0) for post in members}
        first = {candidate.source: candidate.document_id for candidate in reversed(choose_candidates(ranked, work.texts))}
        return sorted(first.values(), key=lambda document_id: (-count[document_id], document_id))[:SHOWN_POSTS]

    def _summarize(self, works: Sequence[TopicWork]) -> None:
        """Summarize the facets that got enough posts since their last summary, one call per topic."""

        jobs = []
        for work in works:
            due = [facet for facet in work.facets if facet["size"] - (facet.get("summarized_size") or 0) >= self._rules.min_facet_posts]
            if not due:
                continue
            held = work.groups()[0]
            days = {post["document_id"]: post["published_at"].astimezone(DISPLAY_TZ).date().isoformat() for post in work.posts}
            shown = []
            for facet in due:
                # Posts come oldest first.
                chosen = list(dict.fromkeys([*held[facet["id"]][:-NEWEST_READ - 1:-1], *self._popular(work, held[facet["id"]])]))
                shown.append((FacetName(facet["name"], facet["description"]), [(days[document_id], text) for document_id, text in zip(chosen, self._read(work, chosen), strict=True) if text.strip()]))
            jobs.append((work, due, SummaryInput(work.topic["subject"], work.topic["matter"], max(days.values()), shown)))

        def summarize(job: tuple[TopicWork, list[dict], SummaryInput]):
            """Summarize the due facets of one topic."""

            work, _due, item = job
            return self._call(FACET_SUMMARY_KIND, self._analyst.summary_identity.key, render_summaries(item), lambda: self._analyst.summarize(item),
                              encode_facet_summaries, decode_facet_summaries, work.id)

        for (work, due, _item), result in self._parallel(jobs, summarize):
            if result is None or result.status != OK:
                continue
            for position, summary in result.summaries.items():
                due[position] |= {"summary": summary, "summarized_size": due[position]["size"]}
                self._counts["facet_summaries_written"] += 1

    def _popular(self, work: TopicWork, document_ids: Sequence[str]) -> list[str]:
        """Return the posts of the last day with most interactions."""

        chosen, since = set(document_ids), self._at - timedelta(days=1)
        fresh = [post for post in work.posts if post["document_id"] in chosen and post["published_at"] > since]
        interactions = latest_interactions(self._db[OBSERVATIONS], [post["content_item_id"] for post in fresh], self._at) if fresh else {}
        fresh.sort(key=lambda post: (-interactions.get(post["content_item_id"], -1.0), post["document_id"]))
        return [post["document_id"] for post in fresh[:POPULAR_READ]]


def grown(size: int, asked_at: int | None) -> bool:
    """Tell whether a group of posts was never asked about, or doubled since it was."""

    return size > 0 and (not asked_at or size >= ASK_AGAIN_GROWTH * asked_at)
