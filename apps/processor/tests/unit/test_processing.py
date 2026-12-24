"""Unit tests of the Processing stage: run parameters, encoders, clustering, relevance gate and topic status."""

from __future__ import annotations

import io
import math
import unittest
from datetime import datetime, timedelta, timezone

import numpy as np
from pydantic import ValidationError
from trend_processor.config import EmbeddingSettings, Settings, embedding_for
from trend_processor.processing.centering import center, unit_rows
from trend_processor.processing.clustering import (
    cluster_documents,
    describe,
    renumber_by_size,
)
from trend_processor.processing.embedding import (
    EmbedderIdentity,
    ModalEmbedder,
    from_binary,
    identity_of,
    to_binary,
)
from trend_processor.processing.relevance import (
    gated_queries,
    off_query,
    query_relevance,
)
from trend_processor.processing.topic_status import (
    ACTIVE,
    ARCHIVED,
    DORMANT,
    status_filters,
    topic_status,
)
from trend_processor.steps.base import StepContext
from trend_processor.steps.seal_input import SealInputStep
from trend_processor.worker.schemas import (
    JobCommand,
    JobInput,
    MatchingParameters,
    ProcessingParameters,
    ReviewParameters,
    TrendParameters,
)

T = datetime(2026, 11, 4, 12, tzinfo=timezone.utc)
RUN_ID = "11111111-1111-4111-8111-111111111111"
JOB_ID = "01a1a1dc-df19-7718-addf-358b7f815020"


def make_params(**changes: object) -> ProcessingParameters:
    """Return parameters small enough for toy clusters, with optional overrides."""

    return ProcessingParameters.model_validate({"min_cluster_size": 5, "min_samples": 2, "umap_neighbors": 5, "umap_components": 2, **changes})


def unit(vector: list[float]) -> np.ndarray:
    """Return a normalized float32 vector."""

    array = np.asarray(vector, dtype=np.float32)
    return array / np.linalg.norm(array)


class SchemaTests(unittest.TestCase):
    """Closed job input per step and the approved default rules."""

    def command(self, step: str, **job_input: object) -> JobCommand:
        """Validate one command."""

        return JobCommand.model_validate({"job_id": JOB_ID, "run_id": RUN_ID, "step": step, "attempt_number": 1, "input": job_input})

    def test_processing_steps_require_time_and_parameters(self) -> None:
        """The nine processing steps take exactly evaluated_at and parameters for every run kind."""

        for step in ("SELECT_DOCUMENTS", "EMBED_DOCUMENTS", "FILTER_OFF_QUERY", "CLUSTER_DOCUMENTS", "MATCH_TOPICS", "REVIEW_TOPICS", "ANALYZE_TOPICS",
                     "DETECT_TRENDS", "UPDATE_TRENDS"):
            for kind in ("INGEST", "REPROCESS", "EVALUATE"):
                self.command(step, kind=kind, evaluated_at=T.isoformat(), parameters={})
            with self.assertRaises(ValidationError):
                self.command(step, kind="EVALUATE", evaluated_at=T.isoformat())

    def test_removed_steps_and_parameters_are_rejected(self) -> None:
        """A server that still sends the old contract fails loudly instead of running half of it."""

        for step in ("EVALUATE_TRENDS", "ANALYZE_TRENDS", "DISCOVER_TOPICS"):
            with self.subTest(step=step), self.assertRaises(ValidationError):
                self.command(step, kind="EVALUATE", evaluated_at=T.isoformat(), parameters={})
        for old in ({"clustering_method": "valley_carve"}, {"topic_match_threshold": 0.8}, {"score": {}}, {"lifecycle": {}}):
            with self.subTest(old=old), self.assertRaises(ValidationError):
                ProcessingParameters.model_validate(old)

    def test_source_health_belongs_to_three_steps(self) -> None:
        """Only the seal and the two trend steps take crawl times, which need a timezone."""

        health = {"source_last_success": {"news": T.isoformat()}}
        self.command("SEAL_INPUT", kind="INGEST", previous_offsets=[], **health)
        for step in ("DETECT_TRENDS", "UPDATE_TRENDS"):
            self.assertEqual(self.command(step, kind="INGEST", evaluated_at=T.isoformat(), parameters={}, **health).input.source_last_success,
                             {"news": T})
        with self.assertRaises(ValidationError):
            self.command("MATCH_TOPICS", kind="INGEST", evaluated_at=T.isoformat(), parameters={}, **health)
        for bad in ({"news": "2026-11-04T12:00:00"}, {"myspace": T.isoformat()}):
            with self.assertRaises(ValidationError):
                self.command("DETECT_TRENDS", kind="INGEST", evaluated_at=T.isoformat(), parameters={}, source_last_success=bad)

    def test_evaluate_runs_seal_only_the_time(self) -> None:
        """EVALUATE seals evaluated_at and never builds documents."""

        self.command("SEAL_INPUT", kind="EVALUATE", evaluated_at=T.isoformat())
        with self.assertRaises(ValidationError):
            self.command("BUILD_DOCUMENTS", kind="EVALUATE", evaluated_at=T.isoformat())
        with self.assertRaises(ValidationError):
            self.command("SEAL_INPUT", kind="EVALUATE", evaluated_at="2026-11-04T12:00:00")

    def test_defaults_are_the_approved_rules(self) -> None:
        """An empty snapshot gives exactly the numbers of the approved design."""

        params, match, trend = ProcessingParameters(), MatchingParameters(), TrendParameters()
        self.assertEqual((params.cluster_window_hours, params.query_relevance_min, params.min_cluster_size, params.min_samples,
                          params.umap_neighbors, params.umap_components, params.seed, params.burst_mode, params.analysis_mode),
                         (168, 0.21, 100, 5, 10, 5, 42, "off", "full"))
        self.assertEqual((match.vietnamese_min_share, match.candidate_topics, match.llm_sample_posts, match.llm_min_probability,
                          match.min_cluster_share, match.min_topic_share, match.loose_min_similarity, match.loose_min_margin),
                         (0.30, 3, 30, 0.70, 0.70, 0.25, 0.70, 0.05))
        self.assertEqual((trend.open_min_posts, trend.open_min_channels, trend.open_min_sources, trend.unconfirmed_min_growth,
                          trend.close_below_posts, trend.close_after_runs, trend.direction_min_change, trend.outage_after_hours,
                          trend.outage_max_volume_ratio, trend.outage_ignore_after_days, trend.outage_posts_discount,
                          trend.outage_min_open_posts), (40, 10, 3, 1.5, 20, 8, 0.10, 12, 0.30, 7, 5, 30))

        review = ReviewParameters()
        self.assertEqual((review.check_matter, review.merge_duplicates, review.new_topic_runs, review.dropped_runs, review.recheck_runs,
                          review.llm_sample_posts, review.llm_min_probability, trend.emerging_runs), ("on", "on", 4, 4, 8, 30, 0.70, 4))

    def test_invalid_parameters(self) -> None:
        """Windows must cover the baselines, closing must stay below opening, subsets must be distinct."""

        for bad in ({"cluster_window_hours": 120}, {"query_relevance_min": 1.5}, {"cluster_selection_method": "dbscan"},
                    {"data_sources": []}, {"data_sources": ["news", "news"]}, {"data_sources": ["myspace"]},
                    {"analysis_mode": "topics_only"}, {"topic_namespace": ""}, {"trend": {"close_below_posts": 30}},
                    {"trend": {"outage_min_open_posts": 41}}, {"matching": {"llm_min_probability": 0.5}}, {"embedding_profile": "missing"}):
            with self.subTest(bad=bad), self.assertRaises(ValidationError):
                ProcessingParameters.model_validate(bad)
        self.assertIsNone(ProcessingParameters(query_relevance_min=None).query_relevance_min)

    def test_snapshot_round_trip(self) -> None:
        """A stored run input parses back to the same parameters."""

        original = JobInput(kind="EVALUATE", evaluated_at=T, parameters=make_params(data_sources=["news", "facebook"], topic_namespace="s1"))
        self.assertEqual(JobInput.model_validate_json(original.model_dump_json()), original)


class SealEvaluatedAtTests(unittest.TestCase):
    """SEAL_INPUT records the evaluation time T for every kind."""

    def test_evaluate_echoes_requested_time(self) -> None:
        """EVALUATE seals the requested time in UTC."""

        step = SealInputStep(offsets=None, topics=(), clock=lambda: T)
        local = T.astimezone(timezone(timedelta(hours=7)))
        result = step(JobInput(kind="EVALUATE", evaluated_at=local), StepContext(job_id=JOB_ID, run_id=RUN_ID))
        self.assertEqual(result.output, {"evaluated_at": "2026-11-04T12:00:00Z"})

    def test_ingest_records_the_crawl_times_it_was_given(self) -> None:
        """The sealed output carries the crawl times, so a retry judges outages by the same ones."""

        step = SealInputStep(offsets=type("Marks", (), {"watermarks": lambda self, topics: {}})(), topics=(), clock=lambda: T)
        context = StepContext(job_id=JOB_ID, run_id=RUN_ID)
        sealed = step(JobInput(kind="INGEST", previous_offsets=[], source_last_success={"tiktok": T, "news": T - timedelta(hours=2)}), context)
        self.assertEqual(sealed.output["source_last_success"], {"news": "2026-11-04T10:00:00Z", "tiktok": "2026-11-04T12:00:00Z"})
        self.assertNotIn("source_last_success", step(JobInput(kind="INGEST", previous_offsets=[]), context).output)


class EmbeddingTests(unittest.TestCase):
    """Settings, identity and the Modal client."""

    def test_settings_from_env(self) -> None:
        """No provider disables Processing; the model comes from the default profile, not the environment."""

        base = {"PROCESSOR_MONGODB_URI": "mongodb://m", "KAFKA_BOOTSTRAP_SERVERS": "kafka:9092"}
        self.assertIsNone(Settings.from_env(base).embedding)
        settings = Settings.from_env({**base, "EMBEDDING_PROVIDER": "modal"}).embedding
        self.assertEqual(settings.profile, "e5-large")
        self.assertEqual(settings.model, "intfloat/multilingual-e5-large-instruct")
        self.assertTrue(settings.prompt.endswith("\nQuery: "))
        self.assertEqual((settings.max_seq_length, settings.chunk_size, settings.modal_app), (512, 1024, "trend-embed"))
        with self.assertRaises(ValueError):
            Settings.from_env({**base, "EMBEDDING_PROVIDER": "openai"})
        with self.assertRaisesRegex(ValueError, "EMBEDDING_MODEL"):
            Settings.from_env({**base, "EMBEDDING_PROVIDER": "modal", "EMBEDDING_MODEL": "m"})

    def test_default_profile_keeps_the_stored_identity(self) -> None:
        """Profile e5-large must reproduce the key of the 67k vectors encoded before v0.8."""

        settings = Settings.from_env({"PROCESSOR_MONGODB_URI": "mongodb://m", "KAFKA_BOOTSTRAP_SERVERS": "kafka:9092",
                                      "EMBEDDING_PROVIDER": "modal"}).embedding
        self.assertEqual(identity_of(settings).key, "597763011bd251f5")
        self.assertEqual(identity_of(settings).label, "intfloat/multilingual-e5-large-instruct@274baa4")

    def test_run_profile_selection(self) -> None:
        """None keeps the worker settings; a name swaps model fields; an unknown name fails."""

        base = EmbeddingSettings("local", "fake-model", "rev1", "Query: ", 512, 8, 16)
        self.assertIs(embedding_for(base, None), base)
        chosen = embedding_for(base, "e5-large")
        self.assertEqual((chosen.model, chosen.provider, chosen.chunk_size), ("intfloat/multilingual-e5-large-instruct", "local", 16))
        with self.assertRaises(KeyError):
            embedding_for(base, "missing")

    def test_identity_key_tracks_vector_inputs(self) -> None:
        """Changing the prompt changes the embedding space key."""

        first = EmbedderIdentity("m", "abc", "p", 512)
        self.assertEqual(first.key, EmbedderIdentity("m", "abc", "p", 512).key)
        self.assertNotEqual(first.key, EmbedderIdentity("m", "abc", "q", 512).key)

    def test_binary_round_trip(self) -> None:
        """Vectors survive MongoDB binary storage."""

        vector = np.asarray([0.25, -1.5, 3.0], dtype=np.float32)
        np.testing.assert_array_equal(from_binary(to_binary(vector)), vector)

    def test_modal_embedder_checks_revision_and_shape(self) -> None:
        """The client verifies the pinned revision and returns float32 rows in order."""

        settings = EmbeddingSettings("modal", "m", "abc", "", 512, 8, 2)

        class Method:
            def __init__(self, function):
                self.remote = function

        class Remote:
            def __init__(self, revision: str) -> None:
                self.describe = Method(lambda: {"resolved_revision": revision, "dimension": 2})
                self.encode = Method(self._encode)

            @staticmethod
            def _encode(docs, prompt, normalize, batch_size) -> bytes:
                buffer = io.BytesIO()
                np.save(buffer, np.asarray([[len(doc), 1.0] for doc in docs], dtype=np.float32))
                return buffer.getvalue()

        def lookup(revision: str):
            return lambda app, name: (lambda **kwargs: Remote(revision))

        vectors = ModalEmbedder(settings, lookup("abc")).encode(["a", "bbb"])
        self.assertEqual(vectors.dtype, np.float32)
        np.testing.assert_array_equal(vectors[:, 0], [1, 3])
        with self.assertRaises(RuntimeError):
            ModalEmbedder(settings, lookup("other")).encode(["a"])
        self.assertEqual(identity_of(settings).revision, "abc")

    def test_modal_embedder_rehydrates_once_on_auth_error(self) -> None:
        """An expired Modal input-plane JWT drops the cached handle and retries once."""

        settings = EmbeddingSettings("modal", "m", "abc", "", 512, 8, 2)
        lookups = 0

        class AuthError(Exception):
            pass

        class Method:
            def __init__(self, function):
                self.remote = function

        class Remote:
            def __init__(self, fail_auth: bool) -> None:
                self.describe = Method(lambda: {"resolved_revision": "abc", "dimension": 2})
                self.encode = Method(self._fail if fail_auth else self._encode)

            @staticmethod
            def _fail(docs, prompt, normalize, batch_size) -> bytes:
                raise AuthError("Jwt is expired")

            @staticmethod
            def _encode(docs, prompt, normalize, batch_size) -> bytes:
                buffer = io.BytesIO()
                np.save(buffer, np.asarray([[len(doc), 1.0] for doc in docs], dtype=np.float32))
                return buffer.getvalue()

        def lookup(app, name):
            def factory(**kwargs):
                nonlocal lookups
                lookups += 1
                return Remote(fail_auth=lookups == 1)
            return factory

        embedder = ModalEmbedder(settings, lookup)
        vectors = embedder.encode(["a", "bbb"])
        self.assertEqual(lookups, 2)
        np.testing.assert_array_equal(vectors[:, 0], [1, 3])

        # Persistent AuthError on both attempts must propagate rather than looping.
        always_fail = ModalEmbedder(settings, lambda app, name: (lambda **kwargs: Remote(fail_auth=True)))
        with self.assertRaises(AuthError):
            always_fail.encode(["a"])


class ClusteringTests(unittest.TestCase):
    """Centering, UMAP and HDBSCAN on precomputed vectors."""

    @staticmethod
    def groups(sizes: list[int], shared: float = 0.0) -> np.ndarray:
        """Return tight groups of the given sizes, all sharing one common direction of the given strength."""

        rng = np.random.default_rng(0)
        rows = []
        for index, size in enumerate(sizes):
            base = np.eye(len(sizes) + 1)[index] + shared * np.eye(len(sizes) + 1)[-1]
            rows += [unit(list(base + rng.normal(0, 0.02, len(base)))) for _ in range(size)]
        return np.stack(rows)

    def test_separates_groups_and_numbers_them_by_size(self) -> None:
        """Three groups become three clusters, label 0 the largest; the same input gives the same result."""

        vectors = self.groups([15, 40, 25])
        params = make_params(min_cluster_size=10, umap_neighbors=10)
        phases: list[str] = []
        result = cluster_documents(vectors, params, on_phase=lambda name, _seconds: phases.append(name))
        self.assertEqual([len(cluster.members) for cluster in result.clusters], [40, 25, 15])
        self.assertEqual(result.clusters[0].members, list(range(15, 55)))
        self.assertEqual(phases, ["center", "umap", "hdbscan", "merge", "describe", "validity"])
        again = cluster_documents(vectors, params)
        self.assertEqual((again.labels, [c.sample for c in again.clusters]), (result.labels, [c.sample for c in result.clusters]))

    def test_clusters_centered_vectors_but_keeps_original_centroids(self) -> None:
        """UMAP sees centered vectors; the stored centroid is the mean of the original ones."""

        vectors = self.groups([20, 20], shared=5.0)
        seen: list[np.ndarray] = []

        def reducer(matrix: np.ndarray, _params: ProcessingParameters) -> np.ndarray:
            seen.append(matrix)
            return matrix

        result = cluster_documents(vectors, make_params(min_cluster_size=10), reducer)
        self.assertGreater(float(vectors[0] @ vectors[-1]), 0.9)
        self.assertLess(float(seen[0][0] @ seen[0][-1]), -0.9)
        expected = vectors[result.clusters[0].members].mean(axis=0)
        np.testing.assert_allclose(result.clusters[0].centroid, expected / np.linalg.norm(expected), rtol=1e-5)

    def test_too_few_documents_skip(self) -> None:
        """Clustering is skipped instead of failing on tiny or empty inputs."""

        for count in (0, 2):
            result = cluster_documents(np.eye(max(count, 1), dtype=np.float32)[:count], make_params())
            self.assertEqual((result.clusters, result.labels, result.skipped_reason), ([], [-1] * count, "TOO_FEW_DOCUMENTS"))

    def test_renumber_breaks_ties_by_first_document(self) -> None:
        """Outliers keep -1; equal sizes keep document order."""

        self.assertEqual(renumber_by_size(np.array([7, -1, 3, 3, 7, 5, 5, 5])), [1, -1, 2, 2, 1, 0, 0, 0])

    def test_describe_ignores_outliers(self) -> None:
        """Representatives are the members nearest the centroid; outliers belong to no cluster."""

        vectors = np.stack([unit([1, 0]), unit([1, 0.1]), unit([1, 1]), unit([0, 1])])
        clusters = describe(vectors, [0, 0, 0, -1], seed=1)
        self.assertEqual((len(clusters), clusters[0].members, clusters[0].representative[0]), (1, [0, 1, 2], 1))

    def test_center_reuses_a_given_mean(self) -> None:
        """Other vectors can be moved into the space of a window; zero rows never become NaN."""

        vectors = np.stack([unit([1, 0]), unit([0, 1])])
        centered, mean = center(vectors)
        np.testing.assert_allclose(center(vectors[:1], mean)[0], centered[:1])
        self.assertTrue(np.isfinite(center(vectors[:1])[0]).all())
        np.testing.assert_array_equal(unit_rows(np.zeros((1, 2))), np.zeros((1, 2)))


class TopicStatusTests(unittest.TestCase):
    """ACTIVE, DORMANT and ARCHIVED from the last run that continued a topic (plan v0.7 section 3.1)."""

    def test_status_by_idle_time(self) -> None:
        """Under a day idle is ACTIVE, under eight days DORMANT, older ARCHIVED; filters exclude later topics."""

        now = datetime(2026, 11, 4, 12, tzinfo=timezone.utc)
        self.assertEqual(topic_status(now - timedelta(hours=18), now), ACTIVE)
        self.assertEqual(topic_status(now - timedelta(hours=24), now), DORMANT)
        self.assertEqual(topic_status(now - timedelta(days=8) + timedelta(hours=1), now), DORMANT)
        self.assertEqual(topic_status(now - timedelta(days=8), now), ARCHIVED)
        filters = status_filters(now)
        self.assertEqual(filters[ACTIVE]["$lte"], now)
        self.assertEqual(filters[DORMANT], {"$gt": now - timedelta(days=8), "$lte": now - timedelta(hours=24)})


class QueryRelevanceTests(unittest.TestCase):
    """Centered cosine between keyword-search results and their queries."""

    def setUp(self) -> None:
        """Three documents about A, B and C, plus a query vector for A and for B."""

        self.documents = np.stack([unit([1, 0.1, 0]), unit([0.1, 1, 0]), unit([0, 0.1, 1])])
        self.queries = {"query a": unit([1, 0, 0]), "query b": unit([0, 1, 0])}

    def test_gated_queries(self) -> None:
        """Seed documents are never gated; queries are deduplicated and sorted."""

        self.assertEqual(gated_queries(True, ["x"]), ())
        self.assertEqual(gated_queries(False, ["y", "x", "y"]), ("x", "y"))

    def test_scores_on_and_off_query(self) -> None:
        """A document scores high against its own subject and low against another one."""

        scores = query_relevance(self.documents, [("query a",), ("query a",), ()], self.queries)
        self.assertGreater(scores[0], 0.5)
        self.assertLess(scores[1], 0.0)
        self.assertTrue(math.isnan(scores[2]))
        self.assertEqual(off_query(scores, 0.2).tolist(), [False, True, False])
        self.assertEqual(off_query(scores, None).tolist(), [False, False, False])

    def test_best_query_counts(self) -> None:
        """A document found by several queries keeps its best score."""

        both = query_relevance(self.documents, [(), ("query a", "query b"), ()], self.queries)
        only_b = query_relevance(self.documents, [(), ("query b",), ()], self.queries)
        self.assertAlmostEqual(both[1], only_b[1])

    def test_centering_widens_the_band(self) -> None:
        """Raw cosines of near-parallel vectors are all high; centered ones spread out."""

        base = np.ones(4, dtype=np.float32)
        documents = np.stack([unit(base + np.eye(4)[index] * 0.1) for index in range(4)])
        query = {"q": unit(base + np.eye(4)[0] * 0.1)}
        self.assertGreater(float((documents @ query["q"]).min()), 0.99)
        scores = query_relevance(documents, [("q",)] * 4, query)
        self.assertAlmostEqual(scores[0], 1.0, places=5)
        self.assertLess(scores[1:].max(), 0.0)

    def test_invalid_input(self) -> None:
        """Length mismatches and missing query vectors fail loudly."""

        with self.assertRaises(ValueError):
            query_relevance(self.documents, [()], self.queries)
        with self.assertRaises(ValueError):
            query_relevance(self.documents, [("unknown",), (), ()], self.queries)


if __name__ == "__main__":
    unittest.main()
