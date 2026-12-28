"""A small news world on a real MongoDB: seed posts of named stories, run the processing steps with fake models."""

from __future__ import annotations

import hashlib
from collections import Counter
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass, field, replace
from datetime import datetime, timedelta, timezone
from uuid import uuid7

import numpy as np
from trend_processor.config import EmbeddingSettings, LLMSettings, Settings
from trend_processor.preprocessing.compose import PREPROCESSING_VERSION
from trend_processor.processing.cluster_judge import ClusterInput, JudgeResult
from trend_processor.processing.embedding import identity_of
from trend_processor.processing.event_filter import EventVerdict, EventVerdicts
from trend_processor.processing.llm_cache import MATTER_KIND
from trend_processor.processing.llm_common import CallIdentity
from trend_processor.processing.matching import ClusterVerdict
from trend_processor.processing.post_picker import Candidate, PostPicks
from trend_processor.processing.topic_facets import (
    FacetName,
    FacetPlan,
    FacetSorting,
    FacetSummaries,
    PlanInput,
    SortInput,
    SummaryInput,
)
from trend_processor.processing.topic_inspector import (
    ON_MATTER,
    Inspection,
    TopicView,
)
from trend_processor.processing.topic_names import (
    COVERS,
    NamedTopic,
    NameGroups,
    WiderMatter,
)
from trend_processor.processing.topic_review import (
    KeywordVerdict,
    ReviewInput,
    ReviewResult,
)
from trend_processor.processing.topic_writer import Identity, TopicEvidence, Writing
from trend_processor.steps.analyze_topics import AnalyzeTopicsStep
from trend_processor.steps.base import StepContext, StepResult
from trend_processor.steps.cluster_documents import ClusterDocumentsStep
from trend_processor.steps.detect_trends import DetectTrendsStep
from trend_processor.steps.embed_documents import EmbedDocumentsStep
from trend_processor.steps.filter_off_query import FilterOffQueryStep
from trend_processor.steps.match_topics import MatchTopicsStep
from trend_processor.steps.review_topics import ReviewTopicsStep
from trend_processor.steps.select_documents import SelectDocumentsStep
from trend_processor.steps.update_trends import UpdateTrendsStep
from trend_processor.storage.mongo import (
    DOCUMENTS,
    ITEMS,
    OBSERVATIONS,
    connect,
    ensure_indexes,
)
from trend_processor.storage.processing import ensure_processing_indexes
from trend_processor.worker.schemas import JobInput

T = datetime(2026, 12, 1, 5, tzinfo=timezone.utc)
DAY = timedelta(days=1)
SOURCES = ("news", "tiktok", "youtube", "threads")
USAGE = {"input_tokens": 10, "cached_tokens": 0, "output_tokens": 5, "reasoning_tokens": 0}
LLM_ENV = {"LLM_PROVIDER": "openai", "LLM_MODEL": "fake", "LLM_REASONING_EFFORT": "low", "LLM_MAX_OUTPUT_TOKENS": "1000",
           "LLM_TIMEOUT_SECONDS": "10", "LLM_REANALYZE_JACCARD": "0.7"}
# Each story has a direction; stories sharing the first word are neighbours, like two scandals of one celebrity.
DIRECTIONS = {"vang": 0, "bao": 1, "hauhoang": 2, "vleague": 3, "u17": 4, "qc": 5, "english": 6}
VOLATILE = {"updated_at", "analyzed_at", "created_at"}


def story_of(text: str) -> str:
    """Return the story a post was seeded for."""

    return text.split(" ", 1)[0]


def direction(story: str) -> np.ndarray:
    """Return the vector direction of a story; `hauhoang-lyhon` and `hauhoang-phim` differ only a little."""

    family = story.split("-", 1)[0]
    vector = np.zeros(12, dtype=np.float32)
    vector[DIRECTIONS[family]] = 1
    if "-" in story:
        vector[8 + int(hashlib.sha256(story.encode()).hexdigest(), 16) % 4] = 0.15
    return vector


class FakeEmbedder:
    """Posts of one story share a direction plus a little noise seeded by their text."""

    provider = "fake"

    def __init__(self, settings: EmbeddingSettings) -> None:
        """Remember the encoder identity."""

        self.identity = identity_of(settings)

    def encode(self, texts: list[str]) -> np.ndarray:
        """Return normalized float32 vectors."""

        rows = []
        for text in texts:
            seed = int(hashlib.sha256(text.encode()).hexdigest()[:8], 16)
            vector = direction(story_of(text)) + np.random.default_rng(seed).normal(0, 0.01, 12).astype(np.float32)
            rows.append(vector / np.linalg.norm(vector))
        return np.stack(rows)


@dataclass
class FakeModel:
    """Judge, writer and reviewer that read the seeded story names, so every answer is what a perfect model would say.

    Attributes:
        fail_judge: Raise on every cluster judgement.
        one_story: Stories the cluster judge takes for one and the same.
        fail_writer: Raise on every writing call.
        fail_inspector: Raise on every REVIEW_TOPICS question.
        fail_filter: Raise on every check of new events.
        fail_picker: Raise on every pick of representative posts.
        repeats: Texts of new events the check calls already told.
        flawed_writings: How many next writings miss their main event, by the check.
        few_actions: How many next writings give four suggestions.
        parts: The wider story of every story that is only a part of one, for the pair question.
        doubt: Probability the cluster judge gives two different stories of being the same.
        recognise: Whether the cluster judge is sure about a story it knows; otherwise it gives `doubt`.
        merged_read: Names of merged topics the judge read in the last matching, per topic.
        same_field: Whether the planner finds no parts because the topic is one incident.
        fail_facets: Kinds of facet calls that raise: `plan`, `sort` or `summary`.
        matter_share: Share of posts about the matter, per story, that the matter question sees; others follow their matter.
        titles: Name the writer gives a story instead of its usual one.
        one_name: Sets of stories the name search puts together.
        bad_numbers: Whether the name search also returns numbers that do not exist.
        narrow: Stories whose matter is narrower than the name until it is written again.
        never_wide: Whether the matter stays narrow after that.
        fail_names: Kinds of name calls that raise: `search`, `same`, `covers` or `widen`.
        compared_names: Names the last matter question read.
        written_from: Recorded developments the last writing read.
        checked_against: Recorded developments the last event check read.
        calls: Calls made per kind.
    """

    fail_judge: bool = False
    one_story: set[str] = field(default_factory=set)
    fail_writer: bool = False
    fail_inspector: bool = False
    fail_filter: bool = False
    fail_picker: bool = False
    repeats: set[str] = field(default_factory=set)
    flawed_writings: int = 0
    few_actions: int = 0
    parts: dict[str, str] = field(default_factory=dict)
    doubt: float = 0.05
    recognise: bool = True
    merged_read: dict[str, list[str]] = field(default_factory=dict)
    same_field: bool = False
    fail_facets: set[str] = field(default_factory=set)
    matter_share: dict[str, float] = field(default_factory=dict)
    titles: dict[str, str] = field(default_factory=dict)
    one_name: list[set[str]] = field(default_factory=list)
    bad_numbers: bool = False
    narrow: set[str] = field(default_factory=set)
    never_wide: bool = False
    fail_names: set[str] = field(default_factory=set)
    compared_names: list[str] = field(default_factory=list)
    written_from: list[str] = field(default_factory=list)
    checked_against: list[str] = field(default_factory=list)
    calls: Counter[str] = field(default_factory=Counter)
    identity: CallIdentity = CallIdentity("fake", "fake", "", "v1")

    def judge(self, cluster: ClusterInput) -> JudgeResult:
        """Judge a cluster by the story most of its posts carry."""

        self.calls["judge"] += 1
        if self.fail_judge:
            raise RuntimeError("provider down")
        self.merged_read |= {topic.topic_id: list(topic.merged) for topic in cluster.topics if topic.merged}
        story, count = Counter(story_of(post) for post in cluster.posts).most_common(1)[0]
        same = {topic.topic_id: 0.95 if self.recognise and topic.anchors and self.alike(story_of(topic.anchors[0]), story) else self.doubt for topic in cluster.topics}
        return JudgeResult(ClusterVerdict(0.95 if count >= 0.8 * len(cluster.posts) else 0.1, 0.95 if story == "qc" else 0.05, same), USAGE)

    def alike(self, first: str, second: str) -> bool:
        """Tell whether the cluster judge takes two stories for one."""

        return first == second or {first, second} <= self.one_story

    def matter(self, topic: TopicView) -> Inspection:
        """Answer how much of a topic is about its matter."""

        self.calls["matter"] += 1
        if self.fail_inspector:
            raise RuntimeError("provider down")
        return Inspection({ON_MATTER: self.matter_share.get(topic.subject, 1.0)}, USAGE)

    def pair(self, first: TopicView, second: TopicView) -> Inspection:
        """`vang` and `vang-ban2` are one story told twice; other neighbours are different stories unless `parts` says otherwise."""

        self.calls["pair"] += 1
        if self.fail_inspector:
            raise RuntimeError("provider down")
        for inside, name in ((first, "FIRST_IN_SECOND"), (second, "SECOND_IN_FIRST")):
            if self.parts.get(inside.subject) == (second if inside is first else first).subject:
                return Inspection({"SAME": 0.02, "FIRST_IN_SECOND": 0.0, "SECOND_IN_FIRST": 0.0, "DIFFERENT": 0.03, name: 0.95}, USAGE)
        same = 0.95 if {first.subject, second.subject} == {"vang", "vang-ban2"} else 0.05
        return Inspection({"SAME": same, "FIRST_IN_SECOND": 0.0, "SECOND_IN_FIRST": 0.0, "DIFFERENT": 1 - same}, USAGE)

    def check(self, subject: str, matter: str, recorded: Sequence[Mapping], new: Sequence[Mapping], summary: str) -> EventVerdicts:
        """Call the listed events repeats, every other one a new happening, and trust what the newest summary says of itself."""

        self.calls["check"] += 1
        self.checked_against = [event["text"] for event in recorded]
        if self.fail_filter:
            raise RuntimeError("provider down")
        return EventVerdicts(tuple(EventVerdict(0.95 if event["text"] in self.repeats else 0.05, 0.05) for event in new),
                             0.95 if summary.endswith("thiếu việc") else 0.05, USAGE)

    def write(self, evidence: TopicEvidence) -> Writing:
        """Name a topic after its story, once."""

        self.calls["write"] += 1
        self.written_from = [event["text"] for event in evidence.events]
        if self.fail_writer:
            raise RuntimeError("provider down")
        story = story_of(evidence.posts[0].text)
        flawed, few = self.flawed_writings > 0, self.few_actions > 0
        self.flawed_writings, self.few_actions = self.flawed_writings - flawed, self.few_actions - few
        advice = {"rationale": "Lý do", "actions": [f"Việc {n}" for n in range(1, 5 if few else 6)]}
        content = {"summary": f"Tóm tắt {story}, {evidence.size} bài{', thiếu việc' if flawed else ''}", "search_queries": [f"tìm {story}"],
                   "new_events": [{"date": "2026-12-01", "text": f"Diễn biến {evidence.size}", "major": True}], "entities": [story],
                   "marketing": {"stance": "RIDE", **advice},
                   "social_management": {"stance": "MONITOR", **advice}, "risk_reason": "Ít tranh cãi."}
        identity = None if evidence.identity else Identity(story, f"Chuyện {story}", self.titles.get(story, f"Tên {story} ({evidence.size})"), "NEWS")
        return Writing("OK", identity=identity, content=content, usage=USAGE)

    def choose(self, topic: Identity, candidates: Sequence[Candidate]) -> PostPicks:
        """Take the first three posts of every platform."""

        self.calls["pick"] += 1
        if self.fail_picker:
            raise RuntimeError("provider down")
        places: dict[str, list[int]] = {}
        for position, candidate in enumerate(candidates):
            places.setdefault(candidate.source, []).append(position)
        return PostPicks("OK", tuple((position, f"Tiêu đề {source}") for source, held in places.items() for position in held[:3]), USAGE)

    @property
    def plan_identity(self) -> CallIdentity:
        """Return the identity of the planning call; the facet model has one per call."""

        return self.identity

    sort_identity = summary_identity = search_identity = same_identity = covers_identity = widen_identity = plan_identity

    def name_call(self, kind: str) -> None:
        """Count a call about names and raise when it should fail."""

        self.calls[kind] += 1
        if kind in self.fail_names:
            raise RuntimeError("provider down")

    def search(self, names: Sequence[tuple[str, bool]]) -> NameGroups:
        """Put the names together that tell of the stories of one set."""

        self.name_call("search")
        stories = [next((story for story, title in self.titles.items() if title == name), name.split(" ")[1] if " " in name else name) for name, _new in names]
        groups = [tuple(position for position, story in enumerate(stories) if story in group) for group in self.one_name]
        return NameGroups("OK", tuple((*group, 998, -1) if self.bad_numbers else group for group in groups if len(group) > 1), USAGE)

    def same_story(self, first: NamedTopic, second: NamedTopic) -> Inspection:
        """Answer from `one_name` and `parts`: a part is inside its whole, other stories of one set are the same."""

        self.name_call("same")
        answer = dict.fromkeys(("SAME", "FIRST_IN_SECOND", "SECOND_IN_FIRST", "DIFFERENT"), 0.02)
        if self.parts.get(first.subject) == second.subject:
            answer["FIRST_IN_SECOND"] = 0.94
        elif self.parts.get(second.subject) == first.subject:
            answer["SECOND_IN_FIRST"] = 0.94
        else:
            answer["DIFFERENT" if self.doubt == 0.0 else "SAME"] = 0.94
        return Inspection(answer, USAGE)

    def covers(self, topic: NamedTopic) -> Inspection:
        """Find the matter of `narrow` stories too narrow until it was written again."""

        self.name_call("covers")
        self.compared_names.append(topic.name)
        wide = topic.subject not in self.narrow or (topic.matter.startswith("Rộng") and not self.never_wide)
        return Inspection({COVERS: 0.9 if wide else 0.1}, USAGE)

    def widen(self, topic: NamedTopic) -> WiderMatter:
        """Write a wider matter."""

        self.name_call("widen")
        return WiderMatter("OK", f"Rộng {topic.subject}", USAGE)

    def plan(self, item: PlanInput) -> FacetPlan:
        """Divide a topic into two parts; when asked for more, name a third."""

        self.calls["plan"] += 1
        if "plan" in self.fail_facets:
            raise RuntimeError("provider down")
        if self.same_field:
            return FacetPlan("OK", "INCIDENT", (), USAGE)
        names = ("Phần ba",) if item.existing else ("Phần một", "Phần hai")
        return FacetPlan("OK", "EVENT", tuple(FacetName(name, f"Bài về {name}") for name in names), USAGE)

    def sort(self, item: SortInput) -> FacetSorting:
        """Sort by the number of a post: half goes to the first part, a quarter each to the second and third; every 20th is off the topic."""

        self.calls["sort"] += 1
        if "sort" in self.fail_facets:
            raise RuntimeError("provider down")
        places: list[int | str] = []
        for post in item.posts:
            number = int(post.split("số ", 1)[1].split(" ", 1)[0])
            place = (0, 0, 1, 2)[number % 4]
            places.append("OFF_TOPIC" if number % 20 == 0 else place if place < len(item.facets) else "OTHER")
        return FacetSorting(tuple(places), USAGE)

    def summarize(self, item: SummaryInput) -> FacetSummaries:
        """Name the part every summary is about."""

        self.calls["summary"] += 1
        if "summary" in self.fail_facets:
            raise RuntimeError("provider down")
        return FacetSummaries("OK", {position: f"Chuyện của {facet.name}" for position, (facet, _posts) in enumerate(item.facets)}, USAGE)

    def review(self, item: ReviewInput) -> ReviewResult:
        """Approve every keyword."""

        self.calls["review"] += 1
        keywords = tuple(KeywordVerdict(query, "APPROVE", 90) for query in item.queries)
        return ReviewResult("NEUTRAL", "LOW", keywords, USAGE)


@dataclass
class RunOutcome:
    """One finished run: its ID and the result of every step."""

    run_id: str
    steps: dict[str, StepResult]

    def counts(self, step: str) -> dict[str, int]:
        """Return the counters of a step."""

        return self.steps[step].counts


class Scenario:
    """Seed posts and run SELECT_DOCUMENTS to UPDATE_TRENDS on an isolated database."""

    # `reduction: none` keeps the toy vectors as they are, so every run is exact and fast.
    PARAMETERS = {"min_cluster_size": 20, "min_samples": 2, "reduction": "none", "query_relevance_min": None}

    def __init__(self, database: str) -> None:
        """Start from an empty database."""

        settings = Settings.from_env()
        self.model = FakeModel()
        self.settings = replace(settings, mongo=replace(settings.mongo, database=database), llm=LLMSettings.from_env(LLM_ENV),
                                embedding=EmbeddingSettings("local", "fake-model", "rev1", "", 512, 8, 16))
        self.client = connect(self.settings.mongo)
        self.client.drop_database(database)
        self.db = self.client[database]
        ensure_indexes(self.db)
        ensure_processing_indexes(self.db)
        self.seeded = 0
        self.crawled: set[datetime] = set()

    def close(self) -> None:
        """Drop the database."""

        self.client.drop_database(self.settings.mongo.database)
        self.client.close()

    def posts(self, story: str, count: int, *, at: datetime = T, spread_hours: float = 20, channels: int = 12,
              sources: tuple[str, ...] = SOURCES) -> list[str]:
        """Seed posts of one story published in the hours before `at`; return their document IDs."""

        documents, items, observations = [], [], []
        for index in range(count):
            self.seeded += 1
            key, source = f"{self.seeded:05d}", sources[index % len(sources)]
            published = at - timedelta(hours=0.5 + spread_hours * index / count)
            text = f"{story} here is the post number {key}" if story == "english" else f"{story} đây là bài đăng số {key} kể về diễn biến mới nhất"
            channel = f"{source}:kenh-{index % channels}"
            documents.append({"_id": f"doc-{key}", "content_item_id": f"item-{key}", "preprocessing_version": PREPROCESSING_VERSION, "source": source,
                              "channel": channel, "published_at": published, "collected_at": published, "analysis_text": text,
                              "parts": {"title": None, "text": text}})
            items.append({"_id": f"item-{key}", "source": source, "external_id": key})
            observations.append({"_id": f"obs-{key}", "content_item_id": f"item-{key}", "source": source,
                                 "collected_at": published.isoformat().replace("+00:00", "Z"),
                                 "author": {"external_id": f"kenh-{index % channels}", "username": None}, "metrics": {"likes": index, "views": 100},
                                 "discovery": {"scope": "seed", "query": None}, "kafka": {"topic": f"raw-{source}", "partition": 0, "offset": self.seeded}})
        self.db[DOCUMENTS].insert_many(documents)
        self.db[ITEMS].insert_many(items)
        self.db[OBSERVATIONS].insert_many(observations)
        return [document["_id"] for document in documents]

    def job(self, at: datetime = T, *, last_success: dict[str, datetime] | None = None, **parameters: object) -> JobInput:
        """Return the input of one run."""

        return JobInput.model_validate({"kind": "INGEST", "evaluated_at": at, "parameters": {**self.PARAMETERS, **parameters},
                                        "source_last_success": last_success})

    @staticmethod
    def context(run_id: str, is_cancelled: Callable[[], bool] = lambda: False) -> StepContext:
        """Return a job context."""

        return StepContext(job_id=str(uuid7()), run_id=run_id, is_cancelled=is_cancelled)

    def handlers(self) -> dict[str, Callable[[JobInput, StepContext], StepResult]]:
        """Return the nine processing steps wired with fakes, in order."""

        return {
            "SELECT_DOCUMENTS": SelectDocumentsStep(self.settings, embedder_factory=FakeEmbedder),
            "EMBED_DOCUMENTS": EmbedDocumentsStep(self.settings, FakeEmbedder),
            "FILTER_OFF_QUERY": FilterOffQueryStep(self.settings),
            "CLUSTER_DOCUMENTS": ClusterDocumentsStep(self.settings),
            "MATCH_TOPICS": MatchTopicsStep(self.settings, lambda _settings: self.model),
            "REVIEW_TOPICS": ReviewTopicsStep(self.settings, lambda _settings: self.model),
            "ANALYZE_TOPICS": AnalyzeTopicsStep(self.settings, *[lambda _settings: self.model] * 7),
            "DETECT_TRENDS": DetectTrendsStep(self.settings),
            "UPDATE_TRENDS": UpdateTrendsStep(self.settings),
        }

    def run(self, at: datetime = T, *, run_id: str | None = None, until: str = "UPDATE_TRENDS", last_success: dict[str, datetime] | None = None,
            **parameters: object) -> RunOutcome:
        """Run the processing steps in order, up to and including `until`.

        Every evaluation time gets a foreign cluster once: HDBSCAN never returns a single cluster, and foreign posts
        join no topic.
        """

        if at not in self.crawled:
            self.crawled.add(at)
            self.posts("english", 25, at=at, spread_hours=5)
        self.model.merged_read = {}
        outcome = RunOutcome(run_id or str(uuid7()), {})
        job = self.job(at, last_success=last_success, **parameters)
        for name, step in self.handlers().items():
            outcome.steps[name] = step(job, self.context(outcome.run_id))
            if name == until:
                break
        return outcome

    def on_matter(self, **shares: float) -> None:
        """Change how much of each story is about its matter, and forget the answers given before the change."""

        self.model.matter_share = {story.replace("_", "-"): share for story, share in shares.items()}
        self.db["llm_analysis_cache"].delete_many({"kind": MATTER_KIND})

    def topic(self, story: str) -> dict:
        """Return the only topic whose latest central post belongs to a story."""

        found = [row for row in self.db["topics"].find({"namespace": None})
                 if story_of(self.db[DOCUMENTS].find_one({"_id": row["representative_document_ids"][0]})["analysis_text"]) == story]
        if len(found) != 1:
            raise AssertionError(f"{len(found)} topics for {story}")
        return found[0]

    def trends(self, topic_id: str) -> list[dict]:
        """Return the trends of a topic, oldest first."""

        return list(self.db["trends"].find({"topic_id": topic_id}).sort("started_at", 1))

    def snapshot(self) -> dict[str, dict]:
        """Return everything the pipeline derived, without wall-clock fields, to compare two attempts."""

        def strip(value: object) -> object:
            if isinstance(value, dict):
                return {key: strip(entry) for key, entry in value.items() if key not in VOLATILE}
            return [strip(entry) for entry in value] if isinstance(value, list) else value

        names = ("topics", "topic_assignments", "topic_observations", "topic_analyses", "topic_checks", "trends", "run_documents", "run_clusters", "keyword_proposals")
        return {name: {row["_id"]: strip(row) for row in self.db[name].find()} for name in names}
