"""Unit tests for the Processing stage: schemas, encoders, clustering, matching, signals and lifecycle."""

from __future__ import annotations

import io
import math
import unittest
from datetime import datetime, timedelta, timezone

import numpy as np
from pydantic import ValidationError
from trend_processor.config import EmbeddingSettings, Settings, embedding_for
from trend_processor.processing.baseline_bertrend import (
    classify_signals,
    popularity_series,
)
from trend_processor.processing.clustering import (
    TOP_N_WORDS,
    ClusteringResult,
    _clusters,
    cluster_documents,
)
from trend_processor.processing.embedding import (
    EmbedderIdentity,
    ModalEmbedder,
    from_binary,
    identity_of,
    to_binary,
)
from trend_processor.processing.keywords import (
    analyze_tokens,
    encode_tokens,
    keyword_models,
)
from trend_processor.processing.lifecycle import (
    evaluate_topic,
    inactive_streak_after,
    next_trend_status,
    topic_conditions,
)
from trend_processor.processing.matching import (
    CandidateTopic,
    match_by_shared_items,
    match_clusters,
    new_topic_id,
)
from trend_processor.processing.relevance import (
    gated_queries,
    off_query,
    query_relevance,
)
from trend_processor.processing.signals import (
    Member,
    compute_signals,
    direction_of,
    episode_signals,
    window_index,
)
from trend_processor.processing.topic_status import (
    ACTIVE,
    ARCHIVED,
    DORMANT,
    status_filters,
    topic_status,
)
from trend_processor.steps.base import StepContext
from trend_processor.steps.evaluate_trends import (
    TrendState,
    episode_evidence,
    general_streak,
    is_container,
)
from trend_processor.steps.seal_input import SealInputStep
from trend_processor.worker.schemas import (
    DetectionParameters,
    JobCommand,
    JobInput,
    ProcessingParameters,
)

T = datetime(2026, 11, 4, 12, tzinfo=timezone.utc)
RUN_ID = "11111111-1111-4111-8111-111111111111"
JOB_ID = "01a1a1dc-df19-7718-addf-358b7f815020"
SCORE = {"n_star": 10.0, "k_b": 2.0, "k_v": 2.0, "rho": 0.5, "w_b": 0.4, "w_v": 0.3, "w_s": 0.3}
LIFECYCLE = {"min_items_enough_data": 5, "min_channels_spread": 3, "change_ratio": 1.5, "stable_observations": 3,
             "falling_windows_to_end": 2}


def make_params(**changes: object) -> ProcessingParameters:
    """Return valid processing parameters with optional overrides."""

    base = {"max_item_age_hours": 720, "cluster_window_hours": 168, "trend_window_hours": 6, "baseline_windows": 4,
            "coverage_start": None, "min_cluster_size": 5, "min_samples": 2, "umap_neighbors": 5, "umap_components": 2,
            "seed": 42, "topic_match_threshold": 0.8, "score": SCORE, "lifecycle": LIFECYCLE}
    return ProcessingParameters.model_validate({**base, **changes})


def unit(vector: list[float]) -> np.ndarray:
    """Return a normalized float32 vector."""

    array = np.asarray(vector, dtype=np.float32)
    return array / np.linalg.norm(array)


class SchemaTests(unittest.TestCase):
    """Closed job input for EVALUATE runs and processing steps."""

    def command(self, step: str, **job_input: object) -> JobCommand:
        """Validate one command."""

        return JobCommand.model_validate({"job_id": JOB_ID, "run_id": RUN_ID, "step": step, "attempt_number": 1, "input": job_input})

    def test_processing_steps_require_time_and_parameters(self) -> None:
        """Processing steps take exactly evaluated_at and parameters for every run kind."""

        params = make_params().model_dump(mode="json")
        steps = ("SELECT_DOCUMENTS", "EMBED_DOCUMENTS", "FILTER_OFF_QUERY", "CLUSTER_DOCUMENTS", "MATCH_TOPICS", "ANALYZE_TOPICS",
                 "EVALUATE_TRENDS", "ANALYZE_TRENDS")
        for step in steps:
            for kind in ("INGEST", "REPROCESS", "EVALUATE"):
                command = self.command(step, kind=kind, evaluated_at=T.isoformat(), parameters=params)
                self.assertEqual(command.input.parameters.trend_window_hours, 6)
        with self.assertRaises(ValidationError):
            self.command("EMBED_DOCUMENTS", kind="EVALUATE", evaluated_at=T.isoformat())
        with self.assertRaises(ValidationError):
            self.command("DISCOVER_TOPICS", kind="EVALUATE", evaluated_at=T.isoformat(), parameters=params)

    def test_evaluate_runs_seal_only_the_time(self) -> None:
        """EVALUATE seals evaluated_at and never builds documents."""

        self.command("SEAL_INPUT", kind="EVALUATE", evaluated_at=T.isoformat())
        with self.assertRaises(ValidationError):
            self.command("BUILD_DOCUMENTS", kind="EVALUATE", evaluated_at=T.isoformat())
        with self.assertRaises(ValidationError):
            self.command("SEAL_INPUT", kind="EVALUATE", evaluated_at="2026-11-04T12:00:00")

    def test_parameter_constraints(self) -> None:
        """Windows must nest and score weights must sum to one."""

        with self.assertRaises(ValidationError):
            make_params(cluster_window_hours=800)
        with self.assertRaises(ValidationError):
            make_params(trend_window_hours=48, baseline_windows=4)
        with self.assertRaises(ValidationError):
            make_params(score={**SCORE, "w_b": 0.9})
        self.assertFalse(make_params(score={"n_star": 5.0}).score.complete)

    def test_query_relevance_gate_is_optional(self) -> None:
        """Snapshots without the gate stay valid; a set threshold must be a cosine."""

        self.assertIsNone(make_params().query_relevance_min)
        self.assertEqual(make_params(query_relevance_min=-0.2).query_relevance_min, -0.2)
        with self.assertRaises(ValidationError):
            make_params(query_relevance_min=1.5)

    def test_topic_matching_parameters(self) -> None:
        """Snapshots from before round 0b match by centroid; the overlap must lie in (0, 1]."""

        params = make_params()
        self.assertEqual((params.topic_match_mode, params.topic_match_min_overlap, params.topic_namespace), ("centroid", 0.2, None))
        self.assertEqual(make_params(topic_match_mode="shared_items", topic_namespace="series").topic_match_mode, "shared_items")
        for bad in ({"topic_match_min_overlap": 0}, {"topic_match_min_overlap": 1.2}, {"topic_match_mode": "nearest"},
                    {"topic_namespace": ""}):
            with self.assertRaises(ValidationError):
                make_params(**bad)


class SealEvaluatedAtTests(unittest.TestCase):
    """SEAL_INPUT records the evaluation time T for every kind."""

    def test_evaluate_echoes_requested_time(self) -> None:
        """EVALUATE seals the requested time in UTC."""

        step = SealInputStep(offsets=None, topics=(), clock=lambda: T)
        local = T.astimezone(timezone(timedelta(hours=7)))
        result = step(JobInput(kind="EVALUATE", evaluated_at=local), StepContext(job_id=JOB_ID, run_id=RUN_ID))
        self.assertEqual(result.output, {"evaluated_at": "2026-11-04T12:00:00Z"})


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
    """BERTopic on precomputed vectors keeps Vietnamese keywords."""

    def test_clusters_separate_groups(self) -> None:
        """Three tight groups become three clusters with accented keywords and seeded samples."""

        rng = np.random.default_rng(0)
        groups = {"giá vàng tăng": unit([1, 0, 0, 0]), "bão số năm": unit([0, 1, 0, 0]), "hiến tạng cứu người": unit([0, 0, 1, 0])}
        texts, vectors = [], []
        for text, center in groups.items():
            for index in range(20):
                texts.append(f"{text} tin {index}")
                vectors.append(unit(list(center + rng.normal(0, 0.02, 4))))
        params = make_params(min_cluster_size=10, umap_neighbors=10)
        result = cluster_documents(texts, np.stack(vectors), params)
        self.assertEqual(len(result.clusters), 3)
        self.assertGreater(result.validity["silhouette_milli"], 800)
        self.assertEqual(again_validity := cluster_documents(texts, np.stack(vectors), params).validity, result.validity)
        self.assertIn("dbcv_milli", again_validity)
        keywords = {term for cluster in result.clusters for term, _ in cluster.keywords}
        self.assertTrue({"vàng", "bão", "tạng"} & keywords)
        phases: list[tuple[str, float]] = []
        cluster_documents(texts, np.stack(vectors), params, on_phase=lambda name, seconds: phases.append((name, seconds)))
        self.assertEqual([name for name, _ in phases], ["umap", "hdbscan", "merge", "keywords", "validity"])
        self.assertTrue(all(seconds >= 0 for _, seconds in phases))
        again = cluster_documents(texts, np.stack(vectors), params)
        self.assertEqual([c.sample for c in again.clusters], [c.sample for c in result.clusters])

    def test_split_functions_match_single_fit(self) -> None:
        """reduce → cluster → merge → describe reproduces the former single BERTopic fit exactly."""

        rng = np.random.default_rng(1)
        groups = {"giá vàng tăng mạnh": (unit([1, 0, 0, 0, 0]), 35), "bão số năm đổ bộ": (unit([0, 1, 0, 0, 0]), 20),
                  "hiến tạng cứu người": (unit([0, 0, 1, 0, 0]), 28), "concert bigbang hà nội": (unit([0, 0, 0, 1, 0]), 12)}
        texts, vectors = [], []
        for text, (center, size) in groups.items():
            for index in range(size):
                texts.append(f"{text} tin {index} {['sáng', 'chiều', 'tối'][index % 3]}")
                vectors.append(unit(list(center + rng.normal(0, 0.05, 5))))
        for index in range(15):
            texts.append(f"chuyện linh tinh {index}")
            vectors.append(unit(list(rng.normal(0, 1, 5))))
        embeddings = np.stack(vectors).astype(np.float32)
        params = make_params(min_cluster_size=8, min_samples=3, umap_neighbors=10, umap_components=3)
        expected = _single_fit_reference(texts, embeddings, params)
        actual = cluster_documents(texts, embeddings, params)
        self.assertGreaterEqual(len(expected.clusters), 3)
        self.assertEqual(actual.labels, expected.labels)
        self.assertEqual(len(actual.clusters), len(expected.clusters))
        for got, want in zip(actual.clusters, expected.clusters, strict=True):
            self.assertEqual((got.label, got.members, got.representative, got.sample),
                             (want.label, want.members, want.representative, want.sample))
            self.assertEqual([term for term, _ in got.keywords], [term for term, _ in want.keywords])
            np.testing.assert_allclose([w for _, w in got.keywords], [w for _, w in want.keywords], rtol=1e-6)
            np.testing.assert_allclose(got.centroid, want.centroid, rtol=1e-6)

    def test_leaf_selection_is_configurable(self) -> None:
        """`cluster_selection_method` accepts eom or leaf (None keeps eom) and rejects anything else."""

        rng = np.random.default_rng(3)
        texts, vectors = [], []
        for text, center in {"giá vàng": unit([1, 0, 0, 0]), "bão lũ": unit([0, 1, 0, 0])}.items():
            for index in range(15):
                texts.append(f"{text} {index}")
                vectors.append(unit(list(center + rng.normal(0, 0.02, 4))))
        leaf = cluster_documents(texts, np.stack(vectors), make_params(min_cluster_size=8, umap_neighbors=8, cluster_selection_method="leaf"))
        self.assertEqual(len(leaf.clusters), 2)
        self.assertIsNone(make_params().cluster_selection_method)
        with self.assertRaises(ValidationError):
            make_params(cluster_selection_method="dbscan")

    def test_too_few_documents_skip(self) -> None:
        """Clustering is skipped instead of failing on tiny inputs."""

        result = cluster_documents(["a", "b"], np.eye(2, dtype=np.float32), make_params())
        self.assertEqual((result.clusters, result.labels, result.skipped_reason), ([], [-1, -1], "TOO_FEW_DOCUMENTS"))


def _single_fit_reference(texts: list[str], embeddings: np.ndarray, params: ProcessingParameters) -> ClusteringResult:
    """Run the former single BERTopic fit (UMAP + HDBSCAN inside BERTopic) as the parity reference.

    The reference uses the same keyword models and per-document tokens as `describe` (plan v0.7 section
    3.12), so keywords are compared too.
    """

    from bertopic import BERTopic
    from hdbscan import HDBSCAN
    from umap import UMAP

    vectorizer, ctfidf = keyword_models(analyze_tokens)
    model = BERTopic(
        embedding_model=None,
        umap_model=UMAP(n_neighbors=params.umap_neighbors, n_components=params.umap_components, min_dist=0.0,
                        metric="cosine", random_state=params.seed, n_jobs=1),
        hdbscan_model=HDBSCAN(min_cluster_size=params.min_cluster_size, min_samples=params.min_samples,
                              metric="euclidean", cluster_selection_method="eom", prediction_data=True),
        vectorizer_model=vectorizer, ctfidf_model=ctfidf, language="multilingual", top_n_words=TOP_N_WORDS, calculate_probabilities=False, verbose=False,
    )
    labels = [int(label) for label in model.fit_transform([encode_tokens(text) for text in texts], embeddings=embeddings)[0]]
    return _clusters(model, labels, embeddings, params)


class MatchingTests(unittest.TestCase):
    """One-to-one greedy matching keeps topic IDs stable."""

    def test_greedy_one_to_one(self) -> None:
        """The best pair wins; a topic is never reused; weak pairs create new topics."""

        topics = [CandidateTopic("a", unit([1, 0])), CandidateTopic("b", unit([0, 1]))]
        centroids = {0: unit([1, 0.1]), 1: unit([1, 0.05]), 2: unit([-1, 0])}
        matches = match_clusters(centroids, topics, threshold=0.8, run_id=RUN_ID)
        self.assertEqual(matches[1].topic_id, "a")
        self.assertTrue(matches[0].is_new and matches[2].is_new)
        self.assertEqual(matches[0].topic_id, new_topic_id(RUN_ID, 0))
        self.assertEqual(match_clusters(centroids, topics, threshold=0.8, run_id=RUN_ID), matches)


def items(prefix: str, count: int, start: int = 0) -> set[str]:
    """Return `count` content item IDs `prefix<n>`."""

    return {f"{prefix}{n}" for n in range(start, start + count)}


class SharedItemMatchingTests(unittest.TestCase):
    """Matching by shared content items (v0.4 round 0b)."""

    def test_continues_topics_by_their_items(self) -> None:
        """Each cluster takes the topic its old items came from; the score is the overlap."""

        topics = {"concert": items("c", 300), "tickets": items("t", 60)}
        clusters = {0: items("c", 290) | items("new", 25), 1: items("t", 55) | {"c10"} | items("x", 3)}
        matches = match_by_shared_items(clusters, topics, min_overlap=0.3, run_id=RUN_ID)
        self.assertEqual([match.topic_id for match in matches], ["concert", "tickets"])
        self.assertAlmostEqual(matches[0].similarity, 290 / 315)
        self.assertFalse(matches[1].is_new)

    def test_new_event_creates_a_topic(self) -> None:
        """A cluster of new items shares nothing and becomes a new topic."""

        matches = match_by_shared_items({0: items("fresh", 40)}, {"old": items("o", 50)}, min_overlap=0.3, run_id=RUN_ID)
        self.assertTrue(matches[0].is_new)
        self.assertEqual(matches[0].topic_id, new_topic_id(RUN_ID, 0))

    def test_split_keeps_the_id_on_the_larger_part(self) -> None:
        """When a topic splits, the cluster holding most of its old items keeps the ID."""

        topics = {"bigbang": items("b", 400)}
        clusters = {0: items("b", 120), 1: items("b", 280, start=120)}
        matches = match_by_shared_items(clusters, topics, min_overlap=0.3, run_id=RUN_ID)
        self.assertEqual(matches[1].topic_id, "bigbang")
        self.assertTrue(matches[0].is_new)

    def test_merge_takes_the_largest_contributor(self) -> None:
        """Two topics merged into one cluster: the larger contributor's ID wins, the other ends."""

        topics = {"a": items("a", 100), "b": items("b", 60)}
        matches = match_by_shared_items({0: items("a", 100) | items("b", 60)}, topics, min_overlap=0.3, run_id=RUN_ID)
        self.assertEqual(matches[0].topic_id, "a")

    def test_large_cluster_with_few_old_items_does_not_take_the_topic(self) -> None:
        """A few old items in a large new cluster stay below the minimum overlap."""

        topics = {"old": items("o", 100)}
        matches = match_by_shared_items({0: items("o", 20) | items("new", 180)}, topics, min_overlap=0.3, run_id=RUN_ID)
        self.assertTrue(matches[0].is_new)

    def test_deterministic_and_empty_inputs(self) -> None:
        """Ties break on label then topic ID; no candidates or empty clusters create new topics."""

        topics = {"x": items("s", 10), "y": items("s", 10, start=10)}
        clusters = {0: items("s", 10), 1: items("s", 10, start=10)}
        first = match_by_shared_items(clusters, topics, min_overlap=0.3, run_id=RUN_ID)
        self.assertEqual(first, match_by_shared_items(clusters, topics, min_overlap=0.3, run_id=RUN_ID))
        self.assertEqual([match.topic_id for match in first], ["x", "y"])
        self.assertTrue(all(match.is_new for match in match_by_shared_items({0: set(), 1: items("s", 3)}, {}, min_overlap=0.3,
                                                                              run_id=RUN_ID)))


class SplitJoinTests(unittest.TestCase):
    """A split part joins the topic it came from when it looks like the kept part (v0.7 round 3)."""

    TOPICS = {"bigbang": items("b", 400), "film": items("f", 100)}
    CLUSTERS = {0: items("b", 120), 1: items("b", 280, start=120), 2: items("f", 100)}
    CENTROIDS = {0: unit([1, 0.1, 0]), 1: unit([1, 0, 0]), 2: unit([0, 0, 1])}

    def test_off_by_default(self) -> None:
        """Without a join overlap the smaller part still becomes a new topic."""

        matches = match_by_shared_items(self.CLUSTERS, self.TOPICS, min_overlap=0.3, run_id=RUN_ID)
        self.assertTrue(matches[0].is_new)

    def test_split_part_joins_when_alike(self) -> None:
        """Both parts continue the topic; only the smaller one is marked joined."""

        matches = match_by_shared_items(self.CLUSTERS, self.TOPICS, min_overlap=0.3, run_id=RUN_ID, join_min_overlap=0.5,
                                        join_min_cos=0.5, centroids=self.CENTROIDS)
        self.assertEqual([match.topic_id for match in matches], ["bigbang", "bigbang", "film"])
        self.assertEqual([match.joined for match in matches], [True, False, False])
        self.assertAlmostEqual(matches[0].similarity, 1.0)

    def test_cosine_guard_rejects_an_unlike_part(self) -> None:
        """A part pointing elsewhere than the kept part stays a new topic; without the guard it joins."""

        centroids = {**self.CENTROIDS, 0: unit([0, 1, 0])}
        guarded = match_by_shared_items(self.CLUSTERS, self.TOPICS, min_overlap=0.3, run_id=RUN_ID, join_min_overlap=0.5,
                                        join_min_cos=0.5, centroids=centroids)
        self.assertTrue(guarded[0].is_new)
        open_join = match_by_shared_items(self.CLUSTERS, self.TOPICS, min_overlap=0.3, run_id=RUN_ID, join_min_overlap=0.5,
                                          join_min_cos=None)
        self.assertEqual(open_join[0].topic_id, "bigbang")

    def test_join_needs_the_overlap_and_centroids(self) -> None:
        """A part with too few of the topic's items does not join; the guard needs centroids."""

        clusters = {0: items("b", 30) | items("n", 40), 1: items("b", 300, start=100)}
        matches = match_by_shared_items(clusters, self.TOPICS, min_overlap=0.3, run_id=RUN_ID, join_min_overlap=0.5,
                                        join_min_cos=None)
        self.assertTrue(matches[0].is_new)
        with self.assertRaises(ValueError):
            match_by_shared_items(self.CLUSTERS, self.TOPICS, min_overlap=0.3, run_id=RUN_ID, join_min_overlap=0.5, join_min_cos=0.5)

    def test_run_without_clusters_matches_nothing_with_the_join_on(self) -> None:
        """A REPROCESS run has no clusters and no centroids; the join must not fail on it."""

        self.assertEqual(match_by_shared_items({}, self.TOPICS, min_overlap=0.3, run_id=RUN_ID, join_min_overlap=0.5,
                                               join_min_cos=0.5, centroids={}), [])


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


class GeneralStreakTests(unittest.TestCase):
    """Consecutive GENERAL analyses decide when a trend ends under `general_end_analyses`."""

    def test_counts_leading_general_scopes(self) -> None:
        """Only the newest run of GENERAL counts; an EVENT breaks it."""

        self.assertEqual(general_streak(["GENERAL", "GENERAL", "EVENT", "GENERAL"]), 2)
        self.assertEqual(general_streak(["EVENT", "GENERAL"]), 0)
        self.assertEqual(general_streak([]), 0)

    def test_parameter_defaults_to_one(self) -> None:
        """Runs without the parameter end trends at the first GENERAL, as before."""

        self.assertEqual(DetectionParameters().general_end_analyses, 1)
        with self.assertRaises(ValidationError):
            DetectionParameters(general_end_analyses=0)


class ContainerRuleTests(unittest.TestCase):
    """Whether a topic counts as a container before its trend opens (ADR-0027, plan v0.8 V8)."""

    @staticmethod
    def analysis(scope: str, general: float | None = None) -> dict:
        """Build an analysis record with an optional GENERAL probability."""

        return {"scope": scope, "scope_probabilities": {"GENERAL": general} if general is not None else {}}

    def test_latest_trusts_the_newest_analysis(self) -> None:
        """The default rule is the one before V8: the newest analysis decides, whatever its probability."""

        self.assertTrue(is_container([self.analysis("GENERAL", 0.55)], rule="latest", min_probability=0.7, min_streak=2))
        self.assertFalse(is_container([self.analysis("EVENT"), self.analysis("GENERAL")], rule="latest", min_probability=0.7, min_streak=2))
        self.assertFalse(is_container([], rule="latest", min_probability=0.7, min_streak=2))

    def test_confident_needs_probability_or_streak(self) -> None:
        """A GENERAL near the threshold right after an EVENT is no container; a sure GENERAL or two in a row are."""

        def confident(analyses: list[dict]) -> bool:
            """Apply the confident rule with the plan's thresholds."""

            return is_container(analyses, rule="confident", min_probability=0.7, min_streak=2)

        self.assertFalse(confident([self.analysis("GENERAL", 0.55), self.analysis("EVENT")]))
        self.assertFalse(confident([self.analysis("GENERAL", 0.55)]))
        self.assertFalse(confident([self.analysis("GENERAL")]))
        self.assertTrue(confident([self.analysis("GENERAL", 0.7)]))
        self.assertTrue(confident([self.analysis("GENERAL", 0.55), self.analysis("GENERAL", 0.6)]))
        self.assertFalse(confident([self.analysis("EVENT", 0.1), self.analysis("GENERAL", 0.9)]))

    def test_old_trends_fall_back_to_the_scope_before_opening(self) -> None:
        """Trends written before `container_at_open` keep the old behaviour; the stored decision wins otherwise."""

        self.assertTrue(TrendState("t", "topic", "RISING", 0, scope_before_open="GENERAL").container)
        self.assertFalse(TrendState("t", "topic", "RISING", 0, scope_before_open=None).container)
        self.assertFalse(TrendState("t", "topic", "RISING", 0, scope_before_open="GENERAL", container_at_open=False).container)

    def test_parameters_default_to_the_old_rule(self) -> None:
        """Runs without the parameters keep the rule before V8; out-of-range thresholds are rejected."""

        self.assertEqual(DetectionParameters().container_rule, "latest")
        with self.assertRaises(ValidationError):
            DetectionParameters(container_rule="maybe")
        with self.assertRaises(ValidationError):
            DetectionParameters(container_min_probability=1.5)
        with self.assertRaises(ValidationError):
            DetectionParameters(container_min_streak=0)

class SignalTests(unittest.TestCase):
    """Window counting and the provisional TrendScore."""

    def test_window_boundaries(self) -> None:
        """Window 0 is (T - W, T]; later times are excluded."""

        window = timedelta(hours=6)
        self.assertEqual(window_index(T, T, window), 0)
        self.assertEqual(window_index(T - window, T, window), 0)
        self.assertEqual(window_index(T - window - timedelta(seconds=1), T, window), 1)
        self.assertIsNone(window_index(T + timedelta(seconds=1), T, window))

    def test_direction(self) -> None:
        """Ratios around change_ratio classify direction; no history is unknown."""

        self.assertEqual(direction_of(5, None, 1.5), "UNKNOWN")
        self.assertEqual(direction_of(8, 4, 1.5), "INCREASING")
        self.assertEqual(direction_of(2, 5, 1.5), "FALLING")
        self.assertEqual(direction_of(4, 4, 1.5), "STABLE")
        self.assertEqual(direction_of(0, 0, 1.5), "FALLING")

    def test_score_formula(self) -> None:
        """B, V, D, S and the score follow docs/trend.md section 12."""

        hour = timedelta(hours=1)
        members = [Member(T - hour, "news", f"news:c{i % 4}") for i in range(8)]
        members += [Member(T - 7 * hour, "tiktok", "tiktok:x") for _ in range(2)]
        members += [Member(T - 13 * hour, "news", "news:c0")]
        signals = compute_signals(members, evaluated_at=T, params=make_params(), coverage_start=T - 1000 * hour,
                                  seed_channels={"news:c0", "news:c1"})
        self.assertEqual((signals.items, signals.previous_items, signals.channels, signals.outside_channels), (8, 2, 4, 2))
        self.assertEqual(signals.baseline, (2 + 1 + 0 + 0) / 4)
        self.assertEqual(signals.window_counts, [8, 2, 1, 0, 0])
        scale = 0.8
        self.assertAlmostEqual(signals.burst, scale * min(1, math.log(9 / 1.75) / 2))
        self.assertAlmostEqual(signals.velocity, scale * min(1, math.log(9 / 3) / 2))
        self.assertAlmostEqual(signals.concentration, 0.75)
        self.assertAlmostEqual(signals.spread, 0.75 * (0.5 + 0.5 * 0.5))
        self.assertAlmostEqual(signals.score, 100 * (0.4 * signals.burst + 0.3 * signals.velocity + 0.3 * signals.spread))
        self.assertEqual(signals.direction, "INCREASING")

    def test_extended_score_with_coverage_and_engagement(self) -> None:
        """Coverage and engagement join the weighted sum; an unobservable engagement is left out (plan v0.8 3.5)."""

        hour = timedelta(hours=1)
        score = {"n_star": 10, "k_b": 2, "k_v": 2, "rho": 0.5, "w_b": 0.3, "w_v": 0.2, "w_s": 0.15, "k_e": 1, "w_c": 0.15, "w_e": 0.2}
        members = [Member(T - hour, "tiktok", f"tiktok:c{i}", interactions=400.0) for i in range(5)]
        members += [Member(T - hour, "news", f"news:c{i}") for i in range(5)]
        members += [Member(T - 7 * hour, "tiktok", "tiktok:x", interactions=100.0)]
        signals = compute_signals(members, evaluated_at=T, params=make_params(score=score), coverage_start=T - 1000 * hour,
                                  seed_channels=(), active_sources=4, engagement_medians={"tiktok": 100.0})
        self.assertEqual(signals.coverage, 0.5)
        self.assertAlmostEqual(signals.engagement, 1.0 * min(1, math.log1p(4.0)))
        base = 0.3 * signals.burst + 0.2 * signals.velocity + 0.15 * signals.spread
        self.assertAlmostEqual(signals.score, 100 * (base + 0.15 * 0.5 + 0.2 * signals.engagement))

        news = [Member(T - hour, "news", f"news:c{i}") for i in range(10)]
        only_news = compute_signals(news, evaluated_at=T, params=make_params(score=score), coverage_start=T - 1000 * hour,
                                    seed_channels=(), active_sources=4, engagement_medians={"tiktok": 100.0})
        self.assertIsNone(only_news.engagement)
        expected = (0.3 * only_news.burst + 0.2 * only_news.velocity + 0.15 * only_news.spread + 0.15 * 0.25) / 0.8
        self.assertAlmostEqual(only_news.score, 100 * expected)
        with self.assertRaises(ValueError):
            make_params(score={**score, "w_e": 0.3})

    def test_missing_history_and_parameters_are_null(self) -> None:
        """Unobservable windows and unset parameters give None with reasons, never zero."""

        members = [Member(T, "news", "news:a")]
        late = compute_signals(members, evaluated_at=T, params=make_params(), coverage_start=T - timedelta(hours=1), seed_channels=())
        self.assertEqual((late.previous_items, late.baseline, late.score, late.direction), (None, None, None, "UNKNOWN"))
        self.assertIn("BASELINE_UNAVAILABLE", late.reasons)
        unset = compute_signals(members, evaluated_at=T, params=make_params(score={}), coverage_start=T - timedelta(days=30), seed_channels=())
        self.assertIsNone(unset.score)
        self.assertEqual(unset.reasons, ["SCORE_PARAMETERS_UNSET"])
        anonymous = compute_signals([Member(T, "threads", None)], evaluated_at=T, params=make_params(),
                                    coverage_start=T - timedelta(days=30), seed_channels=())
        self.assertIsNone(anonymous.spread)
        self.assertIn("CHANNELS_UNKNOWN", anonymous.reasons)


class EpisodeScoreTests(unittest.TestCase):
    """TrendScore over a whole trend episode (docs/trend.md section 12.6)."""

    hour = timedelta(hours=1)

    def members(self) -> list[Member]:
        """A topic quiet for days, a surge 13-18 hours before T, then an empty latest window."""

        quiet = [Member(T - (19 + 6 * i) * self.hour, "news", "news:base") for i in range(4)]
        surge = [Member(T - 14 * self.hour, "news", f"news:c{i % 5}") for i in range(20)]
        tail = [Member(T - 8 * self.hour, "tiktok", "tiktok:t") for _ in range(4)]
        return quiet + surge + tail

    def test_one_window_episode_equals_window_score(self) -> None:
        """A trend that just opened scores exactly as the latest window."""

        params = make_params()
        members = [Member(T - self.hour, "news", f"news:c{i % 4}") for i in range(8)] + [Member(T - 7 * self.hour, "news", "news:c0")]
        window = compute_signals(members, evaluated_at=T, params=params, coverage_start=T - 1000 * self.hour, seed_channels=())
        episode = episode_signals(members, episode_start=T - 6 * self.hour, evaluated_at=T, params=params,
                                  coverage_start=T - 1000 * self.hour, seed_channels=())
        self.assertAlmostEqual(episode.score, window.score)
        self.assertEqual((episode.items, episode.baseline), (window.items, window.baseline))

    def test_episode_keeps_score_after_a_quiet_window(self) -> None:
        """An empty latest window zeroes the window score but not the episode score."""

        params = make_params()
        members = self.members()
        window = compute_signals(members, evaluated_at=T, params=params, coverage_start=T - 1000 * self.hour, seed_channels=())
        self.assertEqual(window.items, 0)
        self.assertEqual(window.score, 0)
        # Opened at T - 12h: its opening window (T - 18h, T - 12h] holds the surge.
        episode = episode_signals(members, episode_start=T - 18 * self.hour, evaluated_at=T, params=params,
                                  coverage_start=T - 1000 * self.hour, seed_channels=())
        self.assertEqual((episode.items, episode.window_counts, episode.previous_items), (24, [0, 4, 20], 1))
        self.assertEqual(episode.baseline, 3 * (1 + 1 + 1 + 1) / 4)
        self.assertEqual(episode.sources, {"news": 20, "tiktok": 4})
        self.assertAlmostEqual(episode.burst, min(1, math.log(25 / 4) / 2))
        self.assertAlmostEqual(episode.velocity, min(1, math.log(21 / 2) / 2))
        self.assertGreater(episode.score, 50)

    def test_long_episode_is_clipped_to_fit_its_baseline(self) -> None:
        """An episode older than the cluster window minus the baseline keeps its newest windows."""

        episode = episode_signals(self.members(), episode_start=T - 30 * 24 * self.hour, evaluated_at=T, params=make_params(),
                                  coverage_start=T - 1000 * self.hour, seed_channels=())
        self.assertEqual(len(episode.window_counts), 28 - 4)
        self.assertIn("EPISODE_CLIPPED", episode.reasons)
        self.assertIsNotNone(episode.score)


class EpisodeEvidenceTests(unittest.TestCase):
    """Trend evidence comes from the episode, with topic representatives as background."""

    hour = timedelta(hours=1)

    def test_episode_posts_come_first(self) -> None:
        """Central episode posts lead, then high-interaction ones; old representatives fill the last slots."""

        start = T - 6 * self.hour
        old = [Member(T - 50 * self.hour, "news", f"news:o{i}", document_id=f"old{i}") for i in range(5)]
        surge = [Member(T - self.hour, "tiktok", f"tiktok:c{i}", interactions=float(i), document_id=f"new{i}") for i in range(12)]
        central = ["old0", "old1", "new3", "old2"]
        evidence = episode_evidence(old + surge, episode_start=start, central=central, medians={"tiktok": 2.0})
        self.assertEqual(evidence[0], "new3")
        self.assertEqual(evidence[1:8], [f"new{i}" for i in (11, 10, 9, 8, 7, 6, 5)])
        self.assertEqual(evidence[8:], ["old0", "old1"])

    def test_channel_cap_and_short_episode(self) -> None:
        """One channel gives at most two posts while others remain; a short episode leaves room for background."""

        start = T - 6 * self.hour
        busy = [Member(T - self.hour, "news", "news:busy", document_id=f"b{i}") for i in range(5)]
        other = [Member(T - self.hour, "news", "news:other", document_id="o")]
        evidence = episode_evidence(busy + other, episode_start=start, central=["r1", "r2", "r3"], medians={}, limit=6, context=2)
        self.assertEqual(evidence, ["b0", "b1", "o", "b2", "r1", "r2"])
        sparse = episode_evidence(other, episode_start=start, central=["r1", "r2", "r3"], medians={}, limit=4)
        self.assertEqual(sparse, ["o", "r1", "r2", "r3"])


class LifecycleTests(unittest.TestCase):
    """Topic status and trend transitions of docs/trend.md."""

    def signals(self, current: int, previous: int | None, channels: int = 4, outside: int = 2):
        """Build signals with chosen counts."""

        hour = timedelta(hours=1)
        members = [Member(T - hour, "news", f"news:c{i % channels}") for i in range(current)]
        members += [Member(T - 7 * hour, "news", "news:c0") for _ in range(previous or 0)]
        coverage = T - timedelta(hours=3) if previous is None else T - timedelta(days=30)
        seed = {f"news:c{i}" for i in range(channels - outside)}
        return compute_signals(members, evaluated_at=T, params=make_params(), coverage_start=coverage, seed_channels=seed)

    def test_topic_status(self) -> None:
        """Insufficient data, low potential, potential and stable topics."""

        params = make_params().lifecycle
        self.assertEqual(evaluate_topic(self.signals(3, None), params, []).status, "INSUFFICIENT_DATA")
        self.assertEqual(evaluate_topic(self.signals(10, 2, outside=0), params, []).status, "LOW_POTENTIAL")
        self.assertEqual(evaluate_topic(self.signals(10, 2), params, []).status, "POTENTIAL_TOPIC")
        stable = self.signals(6, 6)
        self.assertEqual(evaluate_topic(stable, params, ["STABLE"]).status, "POTENTIAL_TOPIC")
        self.assertEqual(evaluate_topic(stable, params, ["STABLE", "STABLE"]).status, "STABLE_TOPIC")
        conditions = topic_conditions(self.signals(10, 2), params)
        self.assertEqual((conditions["activity_increasing"], conditions["independent_spread"]), ("TRUE", "TRUE"))

    def test_trend_transitions(self) -> None:
        """Candidate creation and detection, peaks, falls and the end of an episode."""

        params = make_params().lifecycle
        rising = evaluate_topic(self.signals(10, 2), params, [])
        self.assertEqual(next_trend_status(None, rising, inactive_streak=0, params=params), ("RISING", ["TREND_CREATED", "TREND_DETECTED"]))
        flat = evaluate_topic(self.signals(6, 6), params, [])
        self.assertEqual(next_trend_status("RISING", flat, inactive_streak=0, params=params)[0], "STABLE")
        self.assertEqual(next_trend_status("CANDIDATE", flat, inactive_streak=0, params=params)[0], "CANDIDATE")
        falling = evaluate_topic(self.signals(1, 6), params, [])
        self.assertEqual(next_trend_status("STABLE", falling, inactive_streak=1, params=params)[0], "FALLING")
        self.assertEqual(next_trend_status("FALLING", falling, inactive_streak=1, params=params)[0], "FALLING")
        self.assertEqual(next_trend_status("FALLING", falling, inactive_streak=2, params=params)[0], "ENDED")
        unknown = evaluate_topic(self.signals(10, None), params, [])
        self.assertEqual(next_trend_status("FALLING", unknown, inactive_streak=5, params=params)[0], "FALLING")
        self.assertEqual(next_trend_status(None, flat, inactive_streak=0, params=params), ("CANDIDATE", ["TREND_CREATED", "STILL_SPREADING"]))
        seed_only = evaluate_topic(self.signals(10, 2, outside=0), params, [])
        self.assertEqual(next_trend_status(None, seed_only, inactive_streak=0, params=params), (None, []))
        lonely = evaluate_topic(self.signals(4, 4, channels=1, outside=1), params, [])
        self.assertEqual(next_trend_status("CANDIDATE", lonely, inactive_streak=0, params=params)[0], "DISMISSED")
        # v0.3: trend detection decides alone whether an episode opens; later transitions are unchanged.
        self.assertEqual(next_trend_status(None, seed_only, inactive_streak=0, params=params, opens=True),
                         ("RISING", ["TREND_CREATED", "TREND_DETECTED"]))
        self.assertEqual(next_trend_status(None, rising, inactive_streak=0, params=params, opens=False), (None, []))
        self.assertEqual(next_trend_status("STABLE", falling, inactive_streak=1, params=params, opens=False)[0], "FALLING")
        self.assertEqual(inactive_streak_after(1, self.signals(1, 6)), 2)
        self.assertEqual(inactive_streak_after(2, self.signals(10, 2)), 0)


class BertrendBaselineTests(unittest.TestCase):
    """BERTrend-style popularity and signal labels."""

    def test_popularity_decays_while_idle(self) -> None:
        """Counts accumulate; idle windows decay exponentially."""

        series = popularity_series([0, 3, 2, 0, 0])
        self.assertEqual(series[:3], [0.0, 3.0, 5.0])
        self.assertAlmostEqual(series[3], 5 * math.exp(-0.01))
        self.assertAlmostEqual(series[4], 5 * math.exp(-0.04))

    def test_labels(self) -> None:
        """High popularity is strong, rising mid popularity is weak, the rest is noise."""

        labels = classify_signals({"big": [5, 9, 12, 15], "rising": [0, 1, 1, 2], "flat": [1, 0, 0, 0]})
        self.assertEqual({k: v["signal"] for k, v in labels.items()}, {"big": "strong", "rising": "weak", "flat": "noise"})
        self.assertEqual(classify_signals({}), {})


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
