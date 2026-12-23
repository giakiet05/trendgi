"""Embedding profiles: catalogue validation, run parameters, per-profile encoders and maintenance commands."""

from __future__ import annotations

import unittest
from datetime import datetime, timezone

import numpy as np
from pydantic import ValidationError
from trend_contracts.embedding_profiles import load_profiles, parse_profiles
from trend_processor.config import EmbeddingSettings, with_profile
from trend_processor.embedding_admin import (
    backfill_embedding_model,
    embed_corpus,
    rekey_topics,
)
from trend_processor.processing.embedding import (
    EmbedderIdentity,
    from_binary,
    identity_of,
)
from trend_processor.worker.schemas import ProcessingParameters

VALID = {"default": "a", "profiles": {"a": {"label": "A", "model": "m", "revision": "r", "prompt": "", "max_seq_length": 8}}}


class FakeCollection:
    """Minimal in-memory stand-in for the pymongo calls the maintenance commands make."""

    def __init__(self, rows: list[dict] | None = None) -> None:
        self.rows = {row["_id"]: dict(row) for row in rows or []}

    @staticmethod
    def _matches(row: dict, query: dict) -> bool:
        for key, condition in query.items():
            value = row.get(key)
            if isinstance(condition, dict):
                if "$in" in condition and value not in condition["$in"]:
                    return False
                if "$exists" in condition and (key in row) != condition["$exists"]:
                    return False
            elif value != condition:
                return False
        return True

    def find(self, query: dict, projection: dict | None = None):
        return [dict(row) for row in self.rows.values() if self._matches(row, query)]

    def find_one(self, query: dict, projection: dict | None = None):
        found = self.find(query)
        return found[0] if found else None

    def distinct(self, field: str, query: dict) -> list:
        return sorted({row[field] for row in self.find(query) if field in row})

    def count_documents(self, query: dict) -> int:
        return len(self.find(query))

    def update_many(self, query: dict, update: dict) -> None:
        for row in self.rows.values():
            if self._matches(row, query):
                row.update(update["$set"])

    def bulk_write(self, operations, ordered: bool = False) -> None:
        for operation in operations:
            document = operation._doc
            if "_id" in operation._filter and len(operation._filter) == 1 and "$set" not in document:
                self.rows[operation._filter["_id"]] = {"_id": operation._filter["_id"], **document}
                continue
            for row in self.rows.values():
                if self._matches(row, operation._filter):
                    row.update(document.get("$set", {}))
                    for key, value in document.get("$push", {}).items():
                        row.setdefault(key, []).append(value)


class ProfileCatalogueTests(unittest.TestCase):
    """The shipped catalogue and its validation."""

    def test_shipped_catalogue_is_valid(self) -> None:
        """The default profile exists and pins a revision."""

        profiles = load_profiles()
        self.assertIn(profiles.default, profiles.profiles)
        self.assertTrue(profiles.get(None).revision)

    def test_invalid_documents_are_rejected(self) -> None:
        """Missing fields, bad limits and an undefined default fail loudly."""

        self.assertEqual(parse_profiles(VALID).get("a").model, "m")
        for broken in ({**VALID, "default": "b"},
                       {"default": "a", "profiles": {"a": {**VALID["profiles"]["a"], "revision": ""}}},
                       {"default": "a", "profiles": {"a": {**VALID["profiles"]["a"], "max_seq_length": 0}}},
                       {"default": "a", "profiles": {}}):
            with self.assertRaises(ValueError):
                parse_profiles(broken)

    def test_run_parameters_reject_unknown_profile(self) -> None:
        """A snapshot naming an undefined profile never reaches a step."""

        self.assertIsNone(ProcessingParameters().embedding_profile)
        self.assertEqual(ProcessingParameters(embedding_profile="e5-large").embedding_profile, "e5-large")
        with self.assertRaises(ValidationError):
            ProcessingParameters(embedding_profile="missing")


class MaintenanceTests(unittest.TestCase):
    """backfill-embedding-model, embed-corpus and rekey-topics on fake collections."""

    def setUp(self) -> None:
        self.base = EmbeddingSettings("local", "old-model", "rev-old", "", 8, 4, 2)
        self.new = with_profile(self.base, "e5-large")
        self.old_key, self.new_key = identity_of(self.base).key, identity_of(self.new).key

    def test_backfill_labels_topics_and_clusters(self) -> None:
        """Topics get a readable model; clusters take the key of a topic their run assigned."""

        identity = {"model": "old-model", "revision": "rev-old0000", "prompt": "", "max_seq_length": 8, "normalize": True, "dtype": "float32"}
        db = {"document_embeddings": FakeCollection([{"_id": "d1:k", "identity_key": "k", "identity": identity}]),
              "topics": FakeCollection([{"_id": "t1", "identity_key": "k"}]),
              "run_clusters": FakeCollection([{"_id": "r1:0", "run_id": "r1"}, {"_id": "r2:0", "run_id": "r2"}]),
              "topic_assignments": FakeCollection([{"_id": "r1:d1", "run_id": "r1", "topic_id": "t1"}])}
        counts = backfill_embedding_model(db)
        self.assertEqual(counts, {"topics_updated": 1, "clusters_updated": 1, "clusters_unresolved": 1, "identities_unknown": 0})
        self.assertEqual(db["topics"].rows["t1"]["embedding_model"], "old-model@rev-old")
        self.assertEqual(db["run_clusters"].rows["r1:0"]["identity_key"], "k")
        self.assertNotIn("identity_key", db["run_clusters"].rows["r2:0"])

    def test_rekey_moves_active_topics_only_when_vectors_exist(self) -> None:
        """Centroids come from the new vectors of the last members; the old key is kept in history."""

        from bson import Binary
        from trend_processor.processing.embedding import to_binary

        vectors = {"d1": np.asarray([1.0, 0.0], np.float32), "d2": np.asarray([0.0, 1.0], np.float32)}
        db = {"topics": FakeCollection([
                  {"_id": "t1", "identity_key": self.old_key, "lifecycle_status": "ACTIVE", "last_run_id": "r", "namespace": None},
                  {"_id": "t2", "identity_key": self.old_key, "lifecycle_status": "DORMANT", "last_run_id": "r", "namespace": None},
                  {"_id": "t3", "identity_key": self.old_key, "lifecycle_status": "ARCHIVED", "last_run_id": "r", "namespace": None}]),
              "topic_assignments": FakeCollection([
                  {"_id": "r:d1", "cluster_run_id": "r", "cluster_topic_id": "t1", "document_id": "d1"},
                  {"_id": "r:d2", "cluster_run_id": "r", "cluster_topic_id": "t1", "document_id": "d2"},
                  {"_id": "r:d3", "cluster_run_id": "r", "cluster_topic_id": "t2", "document_id": "d3"}]),
              "document_embeddings": FakeCollection([
                  {"_id": f"{doc}:{self.new_key}", "document_id": doc, "identity_key": self.new_key, "vector": Binary(to_binary(vector))}
                  for doc, vector in vectors.items()])}
        result = rekey_topics(db, self.new, namespace=None)
        self.assertEqual((result.rekeyed, result.without_vectors, result.already), (1, 1, 0))
        moved = db["topics"].rows["t1"]
        self.assertEqual(moved["identity_key"], self.new_key)
        np.testing.assert_allclose(from_binary(bytes(moved["centroid"])), [2 ** -0.5, 2 ** -0.5], rtol=1e-6)
        self.assertEqual(moved["identity_history"][0]["identity_key"], self.old_key)
        self.assertEqual(db["topics"].rows["t3"]["identity_key"], self.old_key)

    def test_embed_corpus_encodes_only_missing_documents(self) -> None:
        """A dry run counts; a real run encodes missing texts once with the profile's encoder."""

        import trend_processor.embedding_admin as admin
        from trend_processor.storage.processing import EligibleDocument

        documents = [EligibleDocument(f"d{i}", f"c{i}", "news", datetime(2026, 11, 1, tzinfo=timezone.utc), f"text {i}") for i in range(3)]
        written: list[str] = []
        calls: list[list[str]] = []

        class Encoder:
            def encode(self, texts):
                calls.append(list(texts))
                return np.ones((len(texts), 2), np.float32)

        original = (admin.eligible_documents, admin.embedded_document_ids, admin.write_embeddings)
        admin.eligible_documents = lambda db, **_: documents
        admin.embedded_document_ids = lambda collection, texts, key: {"d0"}
        admin.write_embeddings = lambda collection, rows, **_: len([written.append(row[0]) for row in rows])
        try:
            window = {"start": datetime(2026, 10, 1, tzinfo=timezone.utc), "end": datetime(2026, 11, 5, tzinfo=timezone.utc)}
            self.assertEqual(embed_corpus({"document_embeddings": None}, self.new, dry_run=True, **window)["embeddings_created"], 0)
            counts = embed_corpus({"document_embeddings": None}, self.new, embedder_factory=lambda _: Encoder(), **window)
        finally:
            admin.eligible_documents, admin.embedded_document_ids, admin.write_embeddings = original
        self.assertEqual(counts, {"documents": 3, "embeddings_reused": 1, "embeddings_created": 2})
        self.assertEqual(written, ["d1", "d2"])
        self.assertEqual(calls, [["text 1", "text 2"]])

    def test_identity_label(self) -> None:
        """The readable name keeps the model and a short revision."""

        self.assertEqual(EmbedderIdentity("m", "1234567890", "", 8).label, "m@1234567")


if __name__ == "__main__":
    unittest.main()
