"""Processing steps against a real MongoDB with a deterministic fake encoder (no Modal, no network)."""

from __future__ import annotations

import hashlib
import os
import unittest
import uuid
from dataclasses import replace
from datetime import datetime, timedelta, timezone

import numpy as np
from trend_processor.config import EmbeddingSettings, LLMSettings, Settings
from trend_processor.preprocessing.compose import PREPROCESSING_VERSION
from trend_processor.processing.embedding import identity_of
from trend_processor.processing.keyword_review import ReviewResult
from trend_processor.processing.topic_analysis import (
    AnalyzerIdentity,
    AnalyzerResult,
    Judgement,
    TopicInput,
)
from trend_processor.processing.trend_analysis import (
    PROMPT_VERSION as TREND_PROMPT_VERSION,
)
from trend_processor.processing.trend_analysis import (
    TrendAnalyzerResult,
    TrendInput,
)
from trend_processor.steps.analyze_topics import AnalyzeTopicsStep
from trend_processor.steps.analyze_trends import AnalyzeTrendsStep
from trend_processor.steps.base import StepContext
from trend_processor.steps.cluster_documents import ClusterDocumentsStep
from trend_processor.steps.embed_documents import EmbedDocumentsStep
from trend_processor.steps.evaluate_trends import EvaluateTrendsStep
from trend_processor.steps.filter_off_query import FilterOffQueryStep
from trend_processor.steps.match_topics import MatchTopicsStep
from trend_processor.steps.select_documents import SelectDocumentsStep
from trend_processor.storage.mongo import (
    DOCUMENTS,
    ITEMS,
    OBSERVATIONS,
    connect,
    ensure_indexes,
)
from trend_processor.storage.processing import (
    ASSIGNMENTS,
    EMBEDDINGS,
    KEYWORD_PROPOSALS,
    LLM_ANALYSIS_CACHE,
    RUN_CLUSTERS,
    RUN_DOCUMENTS,
    SCRAPER_KEYWORDS,
    TOPIC_ANALYSES,
    TOPIC_OBSERVATIONS,
    TOPICS,
    TREND_ANALYSES,
    TREND_OBSERVATIONS,
    TRENDS,
    ensure_processing_indexes,
    proposal_id,
)
from trend_processor.worker.schemas import JobInput

T1 = datetime(2026, 11, 4, 12, tzinfo=timezone.utc)
CENTERS = {"vàng": 0, "bão": 1, "tạng": 2}
# umap_neighbors stays at UMAP's default: with 5, the 50-document "bão" group fragmented into sub-clusters on
# some CPUs (numba compiles UMAP for the host), so cluster counts and topic IDs depended on the machine.
PARAMETERS = {
    "max_item_age_hours": 720, "cluster_window_hours": 48, "trend_window_hours": 6, "baseline_windows": 4,
    "coverage_start": (T1 - timedelta(days=10)).isoformat(), "min_cluster_size": 8, "min_samples": 2,
    "umap_neighbors": 15, "umap_components": 2, "seed": 42, "topic_match_threshold": 0.8,
    "score": {"n_star": 10.0, "k_b": 2.0, "k_v": 2.0, "rho": 0.5, "w_b": 0.4, "w_v": 0.3, "w_s": 0.3},
    "lifecycle": {"min_items_enough_data": 5, "min_channels_spread": 3, "change_ratio": 1.5, "stable_observations": 3,
                  "falling_windows_to_end": 2},
    # The 48-hour cluster window holds one seasonal day; the tiny synthetic fixture has 22 docs per baseline slot.
    "detection": {"baseline_days": 1, "min_baseline_total": 10},
}


class FakeEmbedder:
    """Group-aware vectors: documents of one keyword share a direction plus small text-seeded noise."""

    provider = "fake"

    def __init__(self, settings: EmbeddingSettings) -> None:
        """Remember identity and count calls."""

        self.identity = identity_of(settings)
        self.calls = 0

    def encode(self, texts: list[str]) -> np.ndarray:
        """Return normalized float32 vectors."""

        self.calls += 1
        rows = []
        for text in texts:
            center = np.zeros(8, dtype=np.float32)
            center[next(index for word, index in CENTERS.items() if word in text)] = 1
            seed = int(hashlib.sha256(text.encode()).hexdigest()[:8], 16)
            vector = center + np.random.default_rng(seed).normal(0, 0.01, 8).astype(np.float32)
            rows.append(vector / np.linalg.norm(vector))
        return np.stack(rows)


SHARED_QUERY = "tin nóng hôm nay"
CRAWLED_QUERY = "đã có trong scraper"


class FakeReviewer:
    """Keyword reviewer that approves every proposal with score 75 and records its inputs."""

    def __init__(self) -> None:
        self.calls: list = []

    def review(self, item):
        """Record the input and return a fixed OK review."""

        self.calls.append(item)
        return ReviewResult("OK", "APPROVE", 75, "Cụ thể.", {"specific": True, "novel": True, "searchable": True, "safe": True},
                            {"input_tokens": 300, "cached_tokens": 0, "output_tokens": 40, "reasoning_tokens": 0})


class FakeAnalyzer:
    """Names a topic after its first keyword, proposes one shared, one crawled and one own query, and counts calls."""

    identity = AnalyzerIdentity("openai", "fake-llm", "low")

    def __init__(self) -> None:
        """Start with no calls."""

        self.calls: list[str] = []
        self.inputs: list[TopicInput] = []

    def analyze(self, topic: TopicInput) -> AnalyzerResult:
        """Return a coherent analysis without contacting any provider."""

        self.calls.append(topic.topic_id)
        self.inputs.append(topic)
        coherence = Judgement("OK", "COHERENT", 0.9, {"COHERENT": 0.9, "MIXED": 0.08, "INCOHERENT": 0.02})
        return AnalyzerResult("OK", f"Chủ đề {topic.keywords[0][0]}", "Tóm tắt.", None, coherence,
                              Judgement("OK", "EVENT", 0.8, {"EVENT": 0.8}), {"input_tokens": 10, "cached_tokens": 0,
                                                                                 "output_tokens": 5, "reasoning_tokens": 0},
                              (SHARED_QUERY, CRAWLED_QUERY, f"chủ đề {topic.topic_id}"),
                              domain=Judgement("OK", "NEWS", 0.9, {"NEWS": 0.9, "OTHER": 0.1}))


class FakeTrendAnalyzer:
    """Writes a deterministic Vietnamese briefing, sentiment and risk for open trends and counts calls."""

    identity = AnalyzerIdentity("openai", "fake-llm", "low", prompt_version=TREND_PROMPT_VERSION, schema_version=1)

    def __init__(self) -> None:
        """Start with no calls."""

        self.calls: list[str] = []
        self.stories: list[object] = []

    def analyze(self, trend: TrendInput) -> TrendAnalyzerResult:
        """Return a synthetic briefing whose development line changes with every call, without contacting any provider."""

        self.calls.append(trend.trend_id)
        self.stories.append(trend.identity)
        sentiment = Judgement("OK", "POSITIVE", 0.6, {"POSITIVE": 0.6, "NEUTRAL": 0.3, "NEGATIVE": 0.1})
        risk = Judgement("OK", "MEDIUM", 0.7, {"LOW": 0.2, "MEDIUM": 0.7, "HIGH": 0.1})
        return TrendAnalyzerResult(
            description_status="OK",
            development=f"Diễn biến mới #{len(self.calls)}",
            summary="Tóm tắt diễn biến trend.",
            key_events=("Diễn biến đầu tiên.",),
            entities=("Việt Nam",),
            recommendations=("Tiếp tục theo dõi.",),
            incomplete_reason=None,
            sentiment=sentiment,
            risk=risk,
            usage={"input_tokens": 20, "cached_tokens": 0, "output_tokens": 10, "reasoning_tokens": 0},
        )


@unittest.skipUnless(os.environ.get("PROCESSOR_INTEGRATION") == "1", "needs MongoDB from docker-compose.test.yml")
class ProcessingIntegrationTests(unittest.TestCase):
    """EMBED -> DISCOVER -> EVALUATE -> ANALYZE_TRENDS across two evaluation times, including retries."""

    @classmethod
    def setUpClass(cls) -> None:
        """Use an isolated database with seeded documents and observations."""

        settings = Settings.from_env()
        cls.settings = replace(settings, mongo=replace(settings.mongo, database="processor_processing_it"),
                               embedding=EmbeddingSettings("local", "fake-model", "rev1", "Query: ", 512, 8, 16),
                               llm=LLMSettings("openai", "fake-llm", "low", 4000, 120, 0.7, 0.5))
        cls.analyzer = FakeAnalyzer()
        cls.trend_analyzer = FakeTrendAnalyzer()
        cls.client = connect(cls.settings.mongo)
        cls.db = cls.client[cls.settings.mongo.database]
        cls.client.drop_database(cls.settings.mongo.database)
        ensure_indexes(cls.db)
        ensure_processing_indexes(cls.db)
        # A keyword the server already crawls (any source) is never proposed.
        cls.db[SCRAPER_KEYWORDS].insert_one({"_id": "kw-1", "source": "threads", "query": CRAWLED_QUERY, "is_active": True})
        cls.embedders: list[FakeEmbedder] = []
        cls.counter = 0
        hour = timedelta(hours=1)
        # "vàng" bursts in the newest window across many channels, half outside the seeds.
        cls.seed_docs("vàng", [T1 - 2 * hour] * 20, channels=10, seed_channels=5)
        cls.seed_docs("vàng", [T1 - 8 * hour] * 4, channels=2, seed_channels=2)
        # "bão" is steady and only posted by seed channels.
        for window in range(5):
            cls.seed_docs("bão", [T1 - (6 * window + 3) * hour] * 10, channels=3, seed_channels=3)
        # "tạng" only appeared a day ago.
        cls.seed_docs("tạng", [T1 - 26 * hour] * 12, channels=4, seed_channels=4)

    @classmethod
    def tearDownClass(cls) -> None:
        """Drop the test database."""

        cls.client.drop_database(cls.settings.mongo.database)
        cls.client.close()

    @classmethod
    def seed_docs(cls, word: str, times: list[datetime], *, channels: int, seed_channels: int) -> None:
        """Insert documents, items and observations for one keyword group."""

        documents, observations, items = [], [], []
        for published_at in times:
            cls.counter += 1
            item_id = str(uuid.UUID(int=cls.counter))
            channel = cls.counter % channels
            # "được cập nhật" carries Vietnamese-distinctive characters: "tin vàng số N" alone has none, so the
            # non-Vietnamese cluster gate (plan v0.9 3.18) skipped the whole "vàng" topic.
            documents.append({"_id": f"doc-{cls.counter:04d}", "content_item_id": item_id, "preprocessing_version": PREPROCESSING_VERSION,
                              "source": "news", "published_at": published_at, "collected_at": published_at,
                              "analysis_text": f"tin {word} số {cls.counter} được cập nhật", "flags": {"empty_text": False, "short_text": False}})
            observations.append({"_id": f"obs-{cls.counter:04d}", "content_item_id": item_id, "source": "news",
                                 "collected_at": (T1 - timedelta(days=5)).isoformat().replace("+00:00", "Z"),
                                 "author": {"external_id": f"{word}-{channel}", "username": None},
                                 "discovery": {"scope": "seed" if channel < seed_channels else "expanded"},
                                 "kafka": {"topic": "raw-news", "partition": 0, "offset": cls.counter}})
            items.append({"_id": item_id, "source": "news", "external_id": item_id, "topic_membership": None})
        cls.db[DOCUMENTS].insert_many(documents)
        cls.db[OBSERVATIONS].insert_many(observations)
        cls.db[ITEMS].insert_many(items)

    def factory(self, settings: EmbeddingSettings) -> FakeEmbedder:
        """Create and remember a fake encoder."""

        embedder = FakeEmbedder(settings)
        self.embedders.append(embedder)
        return embedder

    def run_processing(self, run_id: str, evaluated_at: datetime) -> dict:
        """Run the processing steps in order and return their counts (filter, cluster and match merged as `topics`)."""

        job_input = JobInput.model_validate({"kind": "EVALUATE", "evaluated_at": evaluated_at.isoformat(), "parameters": PARAMETERS})
        context = StepContext(job_id=str(uuid.uuid4()), run_id=run_id)
        select = SelectDocumentsStep(self.settings)(job_input, context).counts
        embed = EmbedDocumentsStep(self.settings, self.factory)(job_input, context).counts
        topics = {**FilterOffQueryStep(self.settings)(job_input, context).counts,
                  **ClusterDocumentsStep(self.settings)(job_input, context).counts,
                  **MatchTopicsStep(self.settings)(job_input, context).counts}
        analyze = AnalyzeTopicsStep(self.settings, lambda _: self.analyzer)(job_input, context).counts
        evaluate = EvaluateTrendsStep(self.settings)(job_input, context).counts
        trend_analyze = AnalyzeTrendsStep(self.settings, lambda _: self.trend_analyzer)(job_input, context).counts
        return {"select": select, "embed": embed, "topics": topics, "analyze": analyze,
                "evaluate": evaluate, "trend_analyze": trend_analyze}

    def topic_of(self, run_id: str, word: str) -> str:
        """Return the topic ID a run assigned to a keyword group."""

        document = self.db[DOCUMENTS].find_one({"analysis_text": {"$regex": word}})
        return self.db[ASSIGNMENTS].find_one({"run_id": run_id, "document_id": document["_id"]})["topic_id"]

    def test_processing_over_two_evaluations(self) -> None:
        """Topics are discovered once, kept stable, and the bursting topic's trend rises then falls."""

        first = "00000000-0000-4000-8000-000000000001"
        counts = self.run_processing(first, T1)
        eligible = counts["embed"]["documents_eligible"]
        self.assertEqual(counts["select"]["documents_selected"], eligible)
        self.assertEqual(self.db[RUN_DOCUMENTS].count_documents({"run_id": first}), eligible)
        self.assertEqual(self.db[RUN_CLUSTERS].count_documents({"run_id": first}), 3)
        self.assertEqual((counts["analyze"]["topics_analyzed"], counts["analyze"]["topics_coherent"]), (3, 3))
        # The evidence carries the channel concentration and the per-day spread of each topic's members.
        for topic_input in self.analyzer.inputs:
            self.assertGreater(topic_input.channels or 0, 0)
            self.assertEqual(sum(topic_input.top_channel_counts), topic_input.size)
            self.assertEqual(sum(count for _day, count in topic_input.posts_per_day), topic_input.size)
        self.assertEqual((counts["embed"]["embeddings_created"], counts["embed"]["embeddings_reused"]), (eligible, 0))
        self.assertEqual((counts["topics"]["clusters"], counts["topics"]["topics_created"]), (3, 3))
        gold, storm = self.topic_of(first, "vàng"), self.topic_of(first, "bão")
        gold_trend = self.db[TRENDS].find_one({"topic_id": gold})
        self.assertEqual(gold_trend["status"], "RISING")
        self.assertGreaterEqual(gold_trend["z"], 6.0)
        # The TrendScore and its components are stored on the trend and each observation (plan v0.8 3.5).
        self.assertTrue(0 < gold_trend["latest_score"]["score"] <= 100)
        self.assertEqual(set(gold_trend["latest_score"]),
                         {"score", "burst", "velocity", "spread", "coverage", "engagement", "weights"})
        self.assertEqual(gold_trend["latest_score"]["weights"],
                         {"burst": 0.4, "velocity": 0.3, "spread": 0.3, "coverage": None, "engagement": None})
        gold_trend_obs = self.db[TREND_OBSERVATIONS].find_one({"trend_id": gold_trend["_id"], "run_id": first})
        self.assertEqual(gold_trend_obs["detection"]["decision"], "TRUE")
        self.assertEqual(gold_trend_obs["score"], gold_trend["latest_score"]["score"])
        self.assertNotIn("score", gold_trend_obs["detection"])
        # A trend that just opened is one window long, so its episode score equals the window score.
        self.assertEqual(gold_trend_obs["window_score"], gold_trend_obs["score"])
        self.assertEqual((gold_trend["episode"]["items"], gold_trend["episode"]["sources"]),
                         (gold_trend_obs["items"], gold_trend_obs["sources"]))
        # Evidence is the opening window's posts first, all members of the gold topic.
        episode_docs = {row["document_id"] for row in self.db[ASSIGNMENTS].find(
            {"run_id": first, "topic_id": gold, "published_at": {"$gt": T1 - timedelta(hours=6)}})}
        self.assertTrue(episode_docs)
        self.assertIn(gold_trend["evidence_document_ids"][0], episode_docs)
        self.assertEqual((counts["trend_analyze"]["trends_analyzed"], counts["trend_analyze"]["trends_reused"]), (1, 0))
        self.assertEqual(gold_trend["analysis"]["risk"], "MEDIUM")
        self.assertEqual(gold_trend["analysis"]["sentiment"], {"positive": 0.6, "neutral": 0.3, "negative": 0.1})
        self.assertEqual(gold_trend["analysis"]["entities"], ["Việt Nam"])
        # The first complete analysis locks the trend's story for good (ADR-0027), named by its topic (plan v0.9.1 3.17).
        story = gold_trend["identity"]
        self.assertEqual((story["title"], story["run_id"], counts["trend_analyze"]["trends_identity_locked"]),
                         (gold_trend["topic_at_open"]["name"], first, 1))
        self.assertEqual((gold_trend["analysis"]["title"], gold_trend["analysis"]["development"]), (story["title"], "Diễn biến mới #1"))
        self.assertEqual(gold_trend["name_locked_run_id"], first)
        self.assertEqual(gold_trend["title"], story["title"])
        self.assertEqual(self.trend_analyzer.stories, [None])
        trend_history = self.db[TREND_ANALYSES].find_one({"trend_id": gold_trend["_id"]})
        self.assertEqual((trend_history["run_id"], trend_history["title"], trend_history["identity_locked_run_id"]),
                         (first, story["title"], first))
        # The trend remembers its topic at opening, and every topic analysis is kept in the history (plan v0.7).
        self.assertEqual((gold_trend["topic_at_open"]["summary"], gold_trend["topic_at_open"]["scope"]), ("Tóm tắt.", "EVENT"))
        self.assertTrue(gold_trend["topic_at_open"]["name"].startswith("Chủ đề "))
        history = list(self.db[TOPIC_ANALYSES].find({"run_id": first}))
        self.assertEqual(len(history), 3)
        self.assertEqual({(row["reason"], row["scope"]) for row in history}, {("new", "EVENT")})
        self.assertEqual(self.db[TOPIC_ANALYSES].find_one({"topic_id": gold})["member_count"],
                         self.db[ASSIGNMENTS].count_documents({"run_id": first, "topic_id": gold}))
        storm_observation = self.db[TOPIC_OBSERVATIONS].find_one({"topic_id": storm, "run_id": first})
        self.assertEqual(storm_observation["status"], "LOW_POTENTIAL")
        self.assertIsNone(self.db[TRENDS].find_one({"topic_id": storm}))
        self.assertIn(storm_observation["evaluation"]["bertrend"]["signal"], {"noise", "weak", "strong"})
        # Detection opens the gold trend (no gold yesterday at this hour) and not the steady storm topic.
        gold_observation = self.db[TOPIC_OBSERVATIONS].find_one({"topic_id": gold, "run_id": first})
        self.assertEqual(gold_observation["detection"]["decision"], "TRUE")
        self.assertEqual(gold_observation["detection"]["baseline_windows"], [0])
        self.assertEqual(storm_observation["detection"]["decision"], "FALSE")
        self.assertEqual(storm_observation["detection"]["reasons"], ["BELOW_THRESHOLD"])
        self.assertEqual(counts["evaluate"]["detections_true"], 1)
        item = self.db[ITEMS].find_one({"_id": self.db[DOCUMENTS].find_one({"analysis_text": {"$regex": "vàng"}})["content_item_id"]})
        self.assertEqual(item["topic_membership"]["topic_id"], gold)
        # One shared query plus one own query per topic; the crawled query is skipped.
        self.assertEqual(counts["analyze"]["keyword_proposals_created"], 4)
        self.assertEqual(self.db[KEYWORD_PROPOSALS].count_documents({}), 4)
        self.assertIsNone(self.db[KEYWORD_PROPOSALS].find_one({"query": CRAWLED_QUERY}))
        own = self.db[KEYWORD_PROPOSALS].find_one({"query": f"chủ đề {gold}"})
        self.assertEqual({key: own[key] for key in ("_id", "topic_id", "status", "coherence", "created_by_run_id", "namespace", "revision")},
                         {"_id": proposal_id(f"chủ đề {gold}"), "topic_id": gold, "status": "PENDING", "coherence": "COHERENT",
                          "created_by_run_id": first, "namespace": None, "revision": 0})
        self.assertTrue(own["topic_name"].startswith("Chủ đề "))
        self.assertTrue(self.db[KEYWORD_PROPOSALS].index_information()["query_unique"]["unique"])
        self.assertEqual((counts["analyze"]["llm_cache_hits"], counts["trend_analyze"]["llm_cache_hits"]), (0, 0))
        self.assertEqual(self.db[LLM_ANALYSIS_CACHE].count_documents({}), 4)

        # MANUAL mode never reviews; LLM_ASSISTED scores each PENDING proposal once, writing only `review` (ADR-0034).
        self.assertEqual(self.db[KEYWORD_PROPOSALS].count_documents({"review": {"$exists": True}}), 0)
        reviewer = FakeReviewer()
        assisted = JobInput.model_validate({"kind": "EVALUATE", "evaluated_at": T1.isoformat(),
                                            "parameters": {**PARAMETERS, "keyword_review_mode": "LLM_ASSISTED"}})
        review_context = StepContext(job_id=str(uuid.uuid4()), run_id=first)
        reviewed = AnalyzeTopicsStep(self.settings, lambda _: self.analyzer, lambda _: reviewer)(assisted, review_context).counts
        self.assertEqual((reviewed["keyword_proposals_reviewed"], reviewed["keyword_reviews_failed"], len(reviewer.calls)), (4, 0, 4))
        review = self.db[KEYWORD_PROPOSALS].find_one({"query": f"chủ đề {gold}"})
        self.assertEqual((review["status"], review["revision"], review["review"]["decision"], review["review"]["score"]), ("PENDING", 0, "APPROVE", 75))
        self.assertIn(f"chủ đề {gold}", reviewer.calls[0].query + "".join(call.query for call in reviewer.calls))
        again_reviewed = AnalyzeTopicsStep(self.settings, lambda _: self.analyzer, lambda _: reviewer)(assisted, review_context).counts
        self.assertEqual((again_reviewed["keyword_proposals_reviewed"], len(reviewer.calls)), (0, 4))
        self.db[LLM_ANALYSIS_CACHE].delete_many({"kind": "keyword_review"})

        # Forgetting the stored analyses (what a new backtest series with fresh topic IDs looks like) rebuilds the
        # same evidence, so every answer comes from the cache: no analyzer call and no tokens (plan v0.7, S2).
        calls_before = (len(self.analyzer.calls), len(self.trend_analyzer.calls))
        self.db[TOPICS].update_many({"last_run_id": first}, {"$unset": {"analysis": ""}})
        self.db[TRENDS].update_many({"last_run_id": first}, {"$unset": {"analysis": ""}})
        job_input = JobInput.model_validate({"kind": "EVALUATE", "evaluated_at": T1.isoformat(), "parameters": PARAMETERS})
        context = StepContext(job_id=str(uuid.uuid4()), run_id=first)
        cached = AnalyzeTopicsStep(self.settings, lambda _: self.analyzer)(job_input, context).counts
        cached_trends = AnalyzeTrendsStep(self.settings, lambda _: self.trend_analyzer)(job_input, context).counts
        self.assertEqual((cached["topics_analyzed"], cached["llm_cache_hits"], cached["llm_input_tokens"], cached["llm_output_tokens"]), (3, 3, 0, 0))
        self.assertEqual((cached_trends["trends_analyzed"], cached_trends["llm_cache_hits"], cached_trends["llm_input_tokens"]), (1, 1, 0))
        self.assertEqual((len(self.analyzer.calls), len(self.trend_analyzer.calls)), calls_before)
        self.assertEqual(self.db[TOPICS].find_one({"_id": gold})["analysis"]["scope"], "EVENT")
        self.assertEqual(self.db[TOPICS].find_one({"_id": gold})["analysis"]["domain"], "NEWS", "the domain answer is stored (ADR-0047)")
        self.assertEqual(self.db[TRENDS].find_one({"_id": gold_trend["_id"]})["analysis"]["risk"], "MEDIUM")

        # Retrying the same run reuses vectors and reproduces topics, assignments and observations. A junk-flagged
        # document never becomes eligible, and a document rebuilt with new text is embedded again.
        snapshot = {name: self.db[name].count_documents({}) for name in (TOPICS, ASSIGNMENTS, TOPIC_OBSERVATIONS, TRENDS, TREND_OBSERVATIONS)}
        self.db[DOCUMENTS].insert_one({"_id": "doc-junk", "content_item_id": str(uuid.uuid4()), "preprocessing_version": PREPROCESSING_VERSION,
                                       "source": "threads", "published_at": T1 - timedelta(hours=1), "collected_at": T1,
                                       "analysis_text": "@ai\ntin vàng", "flags": {"empty_text": False, "reply": True}})
        rebuilt = self.db[DOCUMENTS].find_one({"analysis_text": {"$regex": "vàng"}})
        self.db[DOCUMENTS].update_one({"_id": rebuilt["_id"]}, {"$set": {"analysis_text": rebuilt["analysis_text"] + " cập nhật"}})
        again = self.run_processing(first, T1)
        self.assertEqual(again["embed"]["documents_eligible"], eligible)
        self.assertEqual(again["select"]["documents_excluded_reply"], 1)
        self.assertEqual((again["analyze"]["topics_analyzed"], again["analyze"]["topics_reused"]), (0, 3))
        self.assertEqual((again["trend_analyze"]["trends_analyzed"], again["trend_analyze"]["trends_reused"]), (0, 1))
        self.assertEqual(again["analyze"]["keyword_proposals_created"], 0)
        self.assertEqual(self.db[RUN_DOCUMENTS].count_documents({"run_id": first}), eligible)
        self.assertEqual((again["embed"]["embeddings_created"], again["embed"]["embeddings_reused"]), (1, eligible - 1))
        self.assertEqual(self.topic_of(first, "vàng"), gold)
        self.assertEqual({name: self.db[name].count_documents({}) for name in snapshot}, snapshot)
        self.assertEqual(self.db[TRENDS].find_one({"_id": gold_trend["_id"]})["status"], "RISING")

        # A user asks for a fresh analysis (v0.5 round 4): the next run calls the LLM for exactly that topic and
        # trend, skipping the reuse check, and clears the request it read.
        requested_at = datetime.now(timezone.utc)
        self.db[TOPICS].update_one({"_id": gold}, {"$set": {"reanalyze_requested_at": requested_at}})
        self.db[TRENDS].update_one({"_id": gold_trend["_id"]}, {"$set": {"reanalyze_requested_at": requested_at}})
        third = self.run_processing(first, T1)
        self.assertEqual((third["analyze"]["topics_analyzed"], third["analyze"]["topics_reused"], third["analyze"]["topics_reanalysis_requested"]), (1, 2, 1))
        # Re-analyzing within the same run replaces that run's history record instead of adding one.
        self.assertEqual(self.db[TOPIC_ANALYSES].count_documents({"topic_id": gold}), 1)
        self.assertEqual(self.db[TOPIC_ANALYSES].find_one({"topic_id": gold})["reason"], "requested")
        self.assertEqual((third["trend_analyze"]["trends_analyzed"], third["trend_analyze"]["trends_reanalysis_requested"]), (1, 1))
        self.assertNotIn("reanalyze_requested_at", self.db[TOPICS].find_one({"_id": gold}))
        self.assertNotIn("reanalyze_requested_at", self.db[TRENDS].find_one({"_id": gold_trend["_id"]}))
        # Retrying the run that named the trend sends no locked story and keeps the name it gave.
        self.assertEqual(self.trend_analyzer.stories[-1], None)
        self.assertEqual(self.db[TRENDS].find_one({"_id": gold_trend["_id"]})["identity"], story)
        self.assertEqual(self.db[TREND_ANALYSES].count_documents({"trend_id": gold_trend["_id"]}), 1)
        # Restore the original text; fake vectors are text-seeded, so the next run re-embeds the same vector.
        self.db[DOCUMENTS].update_one({"_id": rebuilt["_id"]}, {"$set": {"analysis_text": rebuilt["analysis_text"]}})

        # Six hours later only two new gold posts arrive: same topic IDs, the gold trend falls.
        # A rejected query keeps its status and is never proposed again.
        self.db[KEYWORD_PROPOSALS].update_one({"query": SHARED_QUERY}, {"$set": {"status": "REJECTED", "revision": 1}})
        second = "00000000-0000-4000-8000-000000000002"
        self.seed_docs("vàng", [T1 + timedelta(hours=3)] * 2, channels=2, seed_channels=1)
        # The topic is renamed and the trend analyzed again: the trend keeps its story (ADR-0027).
        self.db[TRENDS].update_one({"_id": gold_trend["_id"]}, {"$set": {"reanalyze_requested_at": datetime.now(timezone.utc)}})
        self.db[TOPICS].update_one({"_id": gold}, {"$set": {"name": "Tên chủ đề mới"}})
        counts = self.run_processing(second, T1 + timedelta(hours=6))
        self.assertEqual(counts["embed"]["embeddings_created"], 3)
        self.assertEqual(counts["topics"]["topics_matched"], 3)
        self.assertEqual(counts["analyze"]["topics_analyzed"] + counts["analyze"]["topics_reused"], 3)
        # 3 first-run calls, 1 requested reanalysis, then this run's analyses.
        self.assertEqual(len(self.analyzer.calls), 4 + counts["analyze"]["topics_analyzed"])
        analysis = self.db[TOPICS].find_one({"_id": gold})["analysis"]
        self.assertEqual((analysis["coherence"], analysis["flagged"], analysis["model"]), ("COHERENT", False, "fake-llm"))
        self.assertEqual(analysis["search_queries"], [SHARED_QUERY, CRAWLED_QUERY, f"chủ đề {gold}"])
        self.assertEqual(counts["analyze"]["keyword_proposals_created"], 0)
        self.assertEqual(self.db[KEYWORD_PROPOSALS].count_documents({}), 4)
        self.assertEqual(self.db[KEYWORD_PROPOSALS].find_one({"query": SHARED_QUERY})["status"], "REJECTED")
        self.assertEqual((self.topic_of(second, "vàng"), self.topic_of(second, "bão")), (gold, storm))
        trend = self.db[TRENDS].find_one({"_id": gold_trend["_id"]})
        self.assertEqual((trend["status"], trend["status_before"]), ("FALLING", "RISING"))
        self.assertEqual(self.trend_analyzer.stories[-1], {"title": story["title"], "summary": story["summary"]})
        self.assertEqual((trend["title"], trend["analysis"]["title"], trend["identity"]), (story["title"], story["title"], story))
        latest = self.db[TREND_ANALYSES].find_one({"trend_id": trend["_id"], "run_id": second})
        self.assertEqual((latest["title"], latest["identity_locked_run_id"]), (story["title"], first))
        self.assertEqual(latest["development"], trend["analysis"]["development"])
        self.assertEqual(self.db[TREND_OBSERVATIONS].count_documents({"trend_id": trend["_id"]}), 2)
        stored = self.db[EMBEDDINGS].find_one()
        self.assertEqual((stored["identity"]["model"], stored["dimension"]), ("fake-model", 8))

        # Detection reads the LLM scope from MongoDB: with GENERAL blocked, re-evaluating the first run no
        # longer detects gold once its stored scope says GENERAL. Last, because it rewrites the first run's observations.
        self.db[TOPICS].update_one({"_id": gold}, {"$set": {"analysis.scope": "GENERAL"}})
        blocked = {**PARAMETERS, "detection": {**PARAMETERS["detection"], "general_scope": "block"}}
        job_input = JobInput.model_validate({"kind": "EVALUATE", "evaluated_at": T1.isoformat(), "parameters": blocked})
        EvaluateTrendsStep(self.settings)(job_input, StepContext(job_id=str(uuid.uuid4()), run_id=first))
        detection = self.db[TOPIC_OBSERVATIONS].find_one({"topic_id": gold, "run_id": first})["detection"]
        self.assertEqual((detection["decision"], detection["reasons"], detection["gates"]["scope"]), ("FALSE", ["GENERAL_SCOPE"], "FALSE"))


if __name__ == "__main__":
    unittest.main()
