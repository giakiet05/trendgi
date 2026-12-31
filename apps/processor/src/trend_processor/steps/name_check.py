"""Keep names and topics one to one; the part of ANALYZE_TOPICS that runs once new topics have names.

REVIEW_TOPICS compares topics before the new ones are named, so two topics could carry one name until the next run.
"""

from __future__ import annotations

import logging
from collections import Counter
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass, replace
from datetime import datetime
from typing import TypeVar

from pymongo.database import Database

from trend_processor.config import LLMSettings
from trend_processor.processing.llm_cache import (
    NAME_PAIR_KIND,
    NAME_SEARCH_KIND,
    SCOPE_KIND,
    WIDEN_KIND,
    AnalysisCache,
    decode_groups,
    decode_inspection,
    decode_matter,
    encode_groups,
    encode_inspection,
    encode_matter,
)
from trend_processor.processing.llm_common import OK, fatal_llm_error
from trend_processor.processing.manual import edited_by_user
from trend_processor.processing.parallel import ordered_map
from trend_processor.processing.review_rules import (
    DUPLICATE,
    FAILED,
    HELD,
    IDENTICAL_NAME,
    MERGED,
    NAME,
    judge_pair,
    seen_from_other_side,
)
from trend_processor.processing.sampling import pick
from trend_processor.processing.timeline import years_in
from trend_processor.processing.topic_inspector import (
    ANCHORS_SHOWN,
    PAIR_POSTS,
    Inspection,
)
from trend_processor.processing.topic_names import (
    COVERS,
    COVERS_FROM,
    NameChecker,
    NamedTopic,
    pairs_to_compare,
    plan_merges,
    render_names,
    render_same,
    render_scope,
    render_topic,
    same_name,
)
from trend_processor.steps.base import StepContext, StepError
from trend_processor.steps.matter_check import add_usage, load_texts, posts_of
from trend_processor.steps.topic_pairs import named_topics
from trend_processor.storage.processing import TOPICS
from trend_processor.storage.topic_checks import (
    check_id,
    different_pairs,
    merge_topics,
    record_pair,
    record_widening,
)
from trend_processor.worker.schemas import ProcessingParameters

logger = logging.getLogger("trend_processor.steps.name_check")

STEP = "ANALYZE_TOPICS"
NAME_COUNTERS = ("names_searched", "name_searches_failed", "name_pairs_compared", "name_pairs_merged", "name_pairs_held", "name_pairs_failed",
                 "matters_widened", "matters_still_narrow", "matter_fits_failed")
# Name checks come after every other check of a run, and taking a run back undoes the highest order first.
FIRST_ORDER = 100_000
ResultT = TypeVar("ResultT")


def shown_name(topic: Mapping) -> str:
    """Return the name readers see."""

    return topic.get("name_override") or topic["name"]


def read_topics(db: Database, topics: Sequence[Mapping], run_id: str, seed: int) -> dict[str, NamedTopic]:
    """Load what the model reads about topics: their identity, the posts that defined them and a sample of this run's posts.

    Args:
        db: Processor database.
        topics: Topics with an identity.
        run_id: Current run; a topic without posts in it shows its latest sample.
        seed: Seed of the sample.

    Returns:
        Evidence per topic ID.
    """

    held = posts_of(db, [topic["_id"] for topic in topics], run_id)
    shown = {topic["_id"]: ((topic.get("anchor_document_ids") or topic.get("representative_document_ids") or [])[:ANCHORS_SHOWN],
                            pick(held[topic["_id"]], PAIR_POSTS, seed) if held.get(topic["_id"]) else (topic.get("sample_document_ids") or [])[:PAIR_POSTS])
             for topic in topics}
    texts = load_texts(db, [document_id for anchors, posts in shown.values() for document_id in (*anchors, *posts)])
    return {topic["_id"]: NamedTopic(shown_name(topic), topic["subject"], topic["matter"], *(
        [texts[document_id] for document_id in ids if document_id in texts] for ids in shown[topic["_id"]])) for topic in topics}


@dataclass(frozen=True)
class Fitted:
    """A matter after it was compared with the name.

    Attributes:
        matter: The matter to keep.
        calls: Usage and cache hit of every call.
        widened: Whether the matter was written again.
        narrow: Whether it still is narrower than the name.
        failed: Whether a call failed, which leaves the matter as it was.
    """

    matter: str
    calls: tuple[tuple[Mapping[str, int], bool], ...] = ()
    widened: bool = False
    narrow: bool = False
    failed: bool = False

    def count(self, counts: Counter[str], *, expect_no_reasoning: bool = False) -> None:
        """Add the outcome to the step counters.

        Args:
            counts: Step counters updated in place.
            expect_no_reasoning: When True, count live calls returning `reasoning_tokens > 0`.
        """

        for usage, hit in self.calls:
            add_usage(counts, usage, hit, expect_no_reasoning=expect_no_reasoning)
        counts["matters_widened"] += self.widened
        counts["matters_still_narrow"] += self.narrow
        counts["matter_fits_failed"] += self.failed


def fit_matter(checker: NameChecker, cache: AnalysisCache, topic: NamedTopic, *, run_id: str, topic_id: str) -> Fitted:
    """Make the matter of a topic as wide as its name; clusters are matched against the matter, not the name.

    Args:
        checker: Answers the questions.
        cache: Answer cache.
        topic: Topic as it would be stored.
        run_id: Current run, for logs.
        topic_id: Topic, for logs.

    Returns:
        The matter to keep. A failed call never raises, because the topic is usable without this check.
    """

    calls: list[tuple[Mapping[str, int], bool]] = []

    def covers(view: NamedTopic) -> bool:
        """Ask whether the matter is as wide as the name; no answer counts as wide enough."""

        answer, hit = cache.analyze(SCOPE_KIND, checker.covers_identity.key, render_scope(view), lambda: checker.covers(view),
                                    encode_inspection, decode_inspection)
        calls.append((answer.usage, hit))
        return answer.probabilities.get(COVERS, 1.0) >= COVERS_FROM

    extra = {"run_id": run_id, "step": STEP, "topic_id": topic_id}
    try:
        if covers(topic):
            return Fitted(topic.matter, tuple(calls))
        wider, hit = cache.analyze(WIDEN_KIND, checker.widen_identity.key, render_topic(topic), lambda: checker.widen(topic), encode_matter, decode_matter)
        calls.append((wider.usage, hit))
        # A year nobody mentioned would keep the topic from ever matching again.
        if wider.status != OK or years_in(wider.matter) - years_in(f"{topic.name} {topic.subject} {topic.matter}"):
            logger.warning("matter stays narrower than the name", extra={**extra, "status": wider.status})
            return Fitted(topic.matter, tuple(calls), narrow=True)
        narrow = not covers(replace(topic, matter=wider.matter))
    except StepError:
        raise
    except Exception as error:
        fatal = fatal_llm_error(error)
        if fatal is not None:
            raise StepError(fatal[0], fatal[1]) from error
        logger.warning("matter not compared with the name", exc_info=error, extra=extra)
        return Fitted(topic.matter, tuple(calls), failed=True)
    logger.log(logging.WARNING if narrow else logging.INFO, "matter widened", extra={**extra, "still_narrow": narrow})
    return Fitted(wider.matter, tuple(calls), widened=True, narrow=narrow)


class SameNameMerger:
    """Find topics whose names tell of one story and merge them, all in the run that named them."""

    def __init__(self, db: Database, checker: NameChecker, llm: LLMSettings, cache: AnalysisCache, params: ProcessingParameters, encoder_key: str,
                 evaluated_at: datetime, context: StepContext, counts: Counter[str]) -> None:
        """Wire one run.

        Args:
            db: Processor database.
            checker: Answers the questions.
            llm: Language model settings.
            cache: Answer cache.
            params: Run parameters.
            encoder_key: Identity key of the encoder in use; vectors of two encoders cannot be averaged.
            evaluated_at: Evaluation time T.
            context: Job context.
            counts: Step counters, updated in place.
        """

        self._db, self._checker, self._llm, self._cache, self._params = db, checker, llm, cache, params
        self._encoder_key, self._evaluated_at, self._context, self._counts = encoder_key, evaluated_at, context, counts

    def run(self) -> set[str]:
        """Compare the names of topics that were not compared before with all others.

        A failed call changes nothing; the topics it was about are compared again by the next run.

        Returns:
            Topics that were merged into another one.
        """

        run_id, rules = self._context.run_id, self._params.review
        topics = [topic for topic in named_topics(self._db, self._evaluated_at, self._params) if topic["identity_key"] == self._encoder_key]
        # A topic compared in this very run is compared again: this is a repeated attempt.
        names = [(shown_name(topic), topic.get("names_compared_run_id") in (None, run_id)) for topic in topics]
        if len(topics) < 2 or not any(new for _name, new in names):
            return set()
        self._counts["names_searched"] = len(names)
        found = self._call(NAME_SEARCH_KIND, self._checker.search_identity.key, render_names(names), lambda: self._checker.search(names),
                           encode_groups, decode_groups)
        searched = found is not None and found.status == OK
        self._counts["name_searches_failed"] += not searched
        answers = self._compare(topics, names, found.groups if searched else ())
        by_id, order = {topic["_id"]: topic for topic in topics}, [topic["_id"] for topic in topics]
        plan = plan_merges({pair: answer for pair, (outcome, answer) in answers.items() if outcome == MERGED}, order, rules.name_min_probability)
        gone, planned = {drop for _keep, drop in plan}, {frozenset(pair) for pair in plan}
        rows: dict[str, list[str]] = {}
        joined: dict[str, list[str]] = {}
        for number, (keep, drop) in enumerate(plan, start=FIRST_ORDER):
            answer = answers[(keep, drop)][1] if (keep, drop) in answers else seen_from_other_side(answers[(drop, keep)][1])
            row = self._row(number, keep, drop, MERGED, answer)
            merge_topics(self._db, by_id[keep], by_id[drop], row)
            rows.setdefault(keep, []).append(row["_id"])
            joined.setdefault(keep, []).append(shown_name(by_id[drop]))
            by_id[keep] = self._db[TOPICS].find_one({"_id": keep}, projection={"before": 0, "analysis": 0})
        waiting = set()
        for number, (pair, (outcome, answer)) in enumerate(answers.items(), start=FIRST_ORDER + len(plan)):
            if outcome == FAILED or (outcome == MERGED and frozenset(pair) not in planned):
                waiting |= set(pair)
            if outcome != MERGED:
                record_pair(self._db, self._row(number, *pair, outcome, answer))
        self._widen({keep: by_id[keep] for keep in rows}, rows, joined)
        if searched:
            self._db[TOPICS].update_many({"_id": {"$in": [topic_id for topic_id in order if topic_id not in waiting | gone]}, "names_compared_run_id": None},
                                         {"$set": {"names_compared_run_id": run_id}})
        self._counts["name_pairs_compared"] += len(answers)
        self._counts["name_pairs_merged"] += len(plan)
        for outcome, counter in ((HELD, "name_pairs_held"), (FAILED, "name_pairs_failed")):
            self._counts[counter] += sum(entry[0] == outcome for entry in answers.values())
        logger.info("topic names compared", extra={"run_id": run_id, "step": STEP, "topics": len(topics), "pairs": len(answers), "merged": len(plan)})
        return gone

    def _compare(self, topics: Sequence[dict], names: Sequence[tuple[str, bool]], groups: Sequence[Sequence[int]]
                 ) -> dict[tuple[str, str], tuple[str, dict[str, float] | None]]:
        """Decide every pair the names bring up.

        Returns:
            Outcome and answer per pair of topic IDs, the older one first; the answer is None for one and the same name.
        """

        rules = self._params.review
        known = different_pairs(self._db, self._params.topic_namespace, self._evaluated_at, self._checker.same_identity.prompt_version, kind=NAME)
        pairs = [(topics[older], topics[younger], same_name(names[older][0], names[younger][0])) for older, younger in pairs_to_compare(names, groups)]
        pairs = [entry for entry in pairs if entry[2] or frozenset((entry[0]["_id"], entry[1]["_id"])) not in known]
        asked = {topic["_id"]: topic for first, second, identical in pairs if not identical for topic in (first, second)}
        views = read_topics(self._db, list(asked.values()), self._context.run_id, self._params.seed)

        def ask(pair: tuple[dict, dict, bool]) -> tuple[Inspection, bool] | None:
            """Ask about one pair; None for one name, which needs no question."""

            if pair[2]:
                return None
            first, second = views[pair[0]["_id"]], views[pair[1]["_id"]]
            try:
                return self._cache.analyze(NAME_PAIR_KIND, self._checker.same_identity.key, render_same(first, second),
                                           lambda: self._checker.same_story(first, second), encode_inspection, decode_inspection)
            except StepError:
                raise
            except Exception as error:
                fatal = fatal_llm_error(error)
                if fatal is not None:
                    raise StepError(fatal[0], fatal[1]) from error
                self._log_failure(error, NAME_PAIR_KIND)
                return Inspection(), False

        decided = {}
        for (first, second, identical), result in ordered_map(pairs, ask, concurrency=self._llm.concurrency, before_submit=self._context.checkpoint):
            answer = result[0].probabilities if result else None
            if result and result[0].usage:
                add_usage(self._counts, result[0].usage, result[1])
            outcome = MERGED if identical else judge_pair(answer, rules.name_min_probability) if answer else FAILED
            if outcome == MERGED and (edited_by_user(first) or edited_by_user(second)):
                outcome = HELD
            decided[(first["_id"], second["_id"])] = outcome, answer
        return decided

    def _widen(self, kept: Mapping[str, dict], rows: Mapping[str, Sequence[str]], joined: Mapping[str, Sequence[str]]) -> None:
        """Compare the matter of every topic that took others in with its name and theirs.

        Args:
            kept: Surviving topics after their merges.
            rows: Check rows of the merges, which remember the matter from before.
            joined: Names of the topics each one took in.
        """

        views = {topic_id: replace(view, name="; ".join([view.name, *(name for name in dict.fromkeys(joined[topic_id]) if not same_name(name, view.name))]))
                 for topic_id, view in read_topics(self._db, list(kept.values()), self._context.run_id, self._params.seed).items()}
        run_id = self._context.run_id
        for topic_id, fitted in ordered_map(list(kept), lambda topic_id: fit_matter(self._checker, self._cache, views[topic_id], run_id=run_id, topic_id=topic_id),
                                            concurrency=self._llm.concurrency, before_submit=self._context.checkpoint):
            fitted.count(self._counts)
            if fitted.widened:
                record_widening(self._db, topic_id, rows[topic_id], before=kept[topic_id]["matter"], after=fitted.matter)

    def _row(self, order: int, keep: str, other: str, outcome: str, answer: dict[str, float] | None) -> dict:
        """Return the row of `topic_checks` for one pair."""

        return {"_id": check_id(self._context.run_id, NAME, keep, other), "kind": NAME, "run_id": self._context.run_id, "order": order,
                "namespace": self._params.topic_namespace, "evaluated_at": self._evaluated_at, "topic_id": keep, "other_topic_id": other,
                "signals": [IDENTICAL_NAME] if answer is None else [], "outcome": outcome,
                "reason": DUPLICATE if outcome == MERGED else None, "probabilities": answer or {}, "sampled": None, "posts": None,
                "similarity": None, "shared": None, "model": self._checker.same_identity.model,
                "prompt_version": self._checker.same_identity.prompt_version, "undone_at": None}

    def _call(self, kind: str, key: str, evidence: str, call: Callable[[], ResultT], encode: Callable, decode: Callable) -> ResultT | None:
        """Ask one question through the cache and count its tokens; None when the call failed."""

        try:
            result, hit = self._cache.analyze(kind, key, evidence, call, encode, decode)
        except StepError:
            raise
        except Exception as error:
            fatal = fatal_llm_error(error)
            if fatal is not None:
                raise StepError(fatal[0], fatal[1]) from error
            self._log_failure(error, kind)
            return None
        add_usage(self._counts, result.usage, hit, expect_no_reasoning=self._checker.search_identity.reasoning_effort == "none")
        return result

    def _log_failure(self, error: Exception, kind: str) -> None:
        """Log a failed call; the run goes on without its answer."""

        logger.warning("topic name call failed", exc_info=error, extra={"run_id": self._context.run_id, "step": STEP, "kind": kind})
