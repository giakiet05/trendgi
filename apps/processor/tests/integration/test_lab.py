"""The experiment lab against a real MongoDB: snapshot into `lab`, replay runs with seeds, never touch the source."""

from __future__ import annotations

import json
import os
import tempfile
import unittest
from dataclasses import replace
from datetime import timedelta
from pathlib import Path

from test_trend_processing import CENTERS, PARAMETERS, T1, FakeEmbedder
from trend_processor.config import EmbeddingSettings, MongoTarget, Settings
from trend_processor.lab import (
    LAB_DATABASE,
    RUNS,
    CachingReducer,
    LabRunOptions,
    build_documents,
    import_transcripts,
    lab_settings,
    run_experiment,
    snapshot,
)
from trend_processor.preprocessing.compose import PREPROCESSING_VERSION
from trend_processor.preprocessing.identity import content_item_id
from trend_processor.steps.base import StepError
from trend_processor.storage.mongo import (
    DOCUMENTS,
    ITEMS,
    OBSERVATIONS,
    connect,
    ensure_indexes,
)
from trend_processor.storage.processing import ASSIGNMENTS, EMBEDDINGS, RUN_CLUSTERS

# A version other than the fixture documents' (PREPROCESSING_VERSION) that still keeps cleaned transcripts.
OTHER_VERSION = "v3-noocr"

@unittest.skipUnless(os.environ.get("PROCESSOR_INTEGRATION") == "1", "needs MongoDB from docker-compose.test.yml")
class LabIntegrationTests(unittest.TestCase):
    """Snapshot copies the processing input; runs are replayed only in the lab database."""

    @classmethod
    def setUpClass(cls) -> None:
        """Seed a source database with three keyword groups and a base pipeline run."""

        settings = Settings.from_env()
        cls.source = replace(settings.mongo, database="processor_lab_source")
        # Same server in tests, so the lab URI differs only by an option; the guard compares URIs.
        cls.target = MongoTarget(uri=settings.mongo.uri.rstrip("/") + "/?appName=lab", database=LAB_DATABASE,
                                 batch_size=settings.mongo.batch_size)
        cls.settings = replace(settings, mongo=cls.source,
                               embedding=EmbeddingSettings("local", "fake-model", "rev1", "Query: ", 512, 8, 16), llm=None)
        cls.client = connect(cls.source)
        for name in (cls.source.database, LAB_DATABASE):
            cls.client.drop_database(name)
        db = cls.client[cls.source.database]
        ensure_indexes(db)
        documents, observations, items = [], [], []
        for word in CENTERS:
            for index in range(15):
                item_id, published = content_item_id("news", f"ext-{word}-{index}"), T1 - timedelta(hours=1 + index)
                documents.append({"_id": f"doc-{word}-{index}", "content_item_id": item_id, "preprocessing_version": PREPROCESSING_VERSION,
                                  "source": "news", "published_at": published, "collected_at": published,
                                  "analysis_text": f"tin {word} số {index}", "flags": {}})
                observations.append({"_id": f"obs-{word}-{index}", "content_item_id": item_id, "source": "news",
                                     "collected_at": published.isoformat(), "published_at": published.isoformat(),
                                     "content": {"title": f"Tin {word}", "text": f"tin {word} số {index}", "tags": []},
                                     "author": {"external_id": f"{word}-{index % 3}"},
                                     "discovery": {"scope": "seed"}, "kafka": {"topic": "raw-news", "partition": 0, "offset": len(observations)}})
                items.append({"_id": item_id, "source": "news", "external_id": item_id})
        db[DOCUMENTS].insert_many(documents)
        db[OBSERVATIONS].insert_many(observations)
        db[ITEMS].insert_many(items)
        db[RUNS].insert_one({"_id": "base-run", "command_id": "base-command", "kind": "EVALUATE", "evaluated_at": T1.replace(tzinfo=None),
                             "parameters": {**PARAMETERS, "coverage_start": None}, "preprocessing_version": PREPROCESSING_VERSION})

    @classmethod
    def tearDownClass(cls) -> None:
        """Drop both databases."""

        for name in (cls.source.database, LAB_DATABASE):
            cls.client.drop_database(name)
        cls.client.close()

    def test_snapshot_and_seeded_runs(self) -> None:
        """Runs per seed are scorable, UMAP is cached per seed, the encoder is refused unless allowed."""

        copied = snapshot(self.source, self.target)
        self.assertEqual((copied[DOCUMENTS], copied[OBSERVATIONS], copied[ITEMS], copied[RUNS]), (45, 45, 45, 1))
        settings = lab_settings(self.settings, self.target)
        with tempfile.TemporaryDirectory() as folder:
            reducer = CachingReducer(Path(folder))
            with self.assertRaises(StepError) as refused:
                run_experiment(settings, LabRunOptions(base_run="base-run", name="no-vectors"), reducer)
            self.assertEqual(refused.exception.code, "EMBEDDING_DISABLED_IN_LAB")
            records = run_experiment(settings, LabRunOptions(base_run="base-run", name="seeded", seeds=(42, 43), allow_embed=True),
                                     reducer, embedder_factory=FakeEmbedder)
            self.assertEqual([record["seed"] for record in records], [42, 43])
            self.assertEqual(records[0]["counts"]["SELECT_DOCUMENTS"]["documents_selected"], 45)
            self.assertEqual(reducer.misses, 2)
            again = run_experiment(settings, LabRunOptions(base_run="base-run", name="cached", seeds=(42,),
                                                           overrides={"min_samples": 3}), reducer)
            self.assertEqual((reducer.hits, again[0]["counts"]["EMBED_DOCUMENTS"]["embeddings_created"]), (1, 0))
        lab_db = self.client[LAB_DATABASE]
        for record in records:
            run = lab_db[RUNS].find_one({"_id": record["run_id"]})
            self.assertEqual((run["lab"]["name"], run["parameters"]["seed"]), ("seeded", record["seed"]))
            self.assertGreater(lab_db[ASSIGNMENTS].count_documents({"run_id": record["run_id"]}), 0)
            self.assertEqual(lab_db[RUN_CLUSTERS].count_documents({"run_id": record["run_id"]}), 3)
        source_db = self.client[self.source.database]
        # The source database is never written: no vectors, runs or assignments appear there.
        self.assertEqual((source_db[EMBEDDINGS].count_documents({}), source_db[RUNS].count_documents({}),
                          source_db[ASSIGNMENTS].count_documents({})), (0, 1, 0))


    def test_build_another_version_in_the_lab(self) -> None:
        """`lab build` writes documents of a new version for the base window, only in the lab."""

        snapshot(self.source, self.target)
        counts = build_documents(lab_settings(self.settings, self.target), "base-run", OTHER_VERSION)
        self.assertEqual((counts["items"], counts["documents_written"]), (45, 45))
        lab_db = self.client[LAB_DATABASE]
        document = lab_db[DOCUMENTS].find_one({"preprocessing_version": OTHER_VERSION})
        parts = document["text_parts"]
        self.assertEqual(sum(part["chars"] for part in parts) + len(parts) - 1, len(document["analysis_text"]))
        self.assertEqual(self.client[self.source.database][DOCUMENTS].count_documents({"preprocessing_version": OTHER_VERSION}), 0)
        with self.assertRaises(ValueError):
            build_documents(lab_settings(self.settings, self.target), "base-run", "v9")


    def test_import_transcripts_into_the_pipeline_database(self) -> None:
        """The pipeline-database import counts in a dry run, inserts once, and stays removable by topic."""

        from trend_processor.transcript_backfill import TRANSCRIPT_TOPIC
        from trend_processor.transcript_backfill import import_transcripts as backfill

        observations = self.client[self.source.database][OBSERVATIONS]
        self.addCleanup(observations.delete_many, {"kafka.topic": TRANSCRIPT_TOPIC})
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / "raw-posts.jsonl"
            rows = [{"event_id": f"evt-b-{index}", "source": "news", "external_id": f"ext-bão-{index}",
                     "content": {"transcript": {"status": "SUCCESS", "text": f"lời bão {index}"}}} for index in range(2)]
            path.write_text("\n".join(json.dumps(row, ensure_ascii=False) for row in rows) + "\n", encoding="utf-8")
            dry = backfill(self.source, path, ingest_run_id="import-transcripts", dry_run=True)
            self.assertEqual((dry["would_insert"], dry["inserted"]), (2, 0))
            self.assertEqual(observations.count_documents({"kafka.topic": TRANSCRIPT_TOPIC}), 0)
            counts = backfill(self.source, path, ingest_run_id="import-transcripts")
            self.assertEqual(counts["inserted"], 2)
            self.assertEqual(backfill(self.source, path, ingest_run_id="import-transcripts")["already_imported"], 2)
        stored = observations.find_one({"kafka.topic": TRANSCRIPT_TOPIC})
        self.assertEqual((stored["ingest_run_id"], stored["metrics"]), ("import-transcripts", None))

    def test_import_transcripts_then_build(self) -> None:
        """Backfilled transcripts appear in rebuilt documents; a second import inserts nothing."""

        snapshot(self.source, self.target)
        settings = lab_settings(self.settings, self.target)
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / "raw-posts.jsonl"
            rows = [{"event_id": f"evt-{index}", "source": "news", "external_id": f"ext-vàng-{index}",
                     "content": {"transcript": {"status": "SUCCESS", "text": f"[âm nhạc]\nlời thoại vàng {index}"}}} for index in range(3)]
            rows.append({"event_id": "evt-missing", "source": "news", "external_id": "unknown",
                         "content": {"transcript": {"status": "SUCCESS", "text": "x"}}})
            rows.append({"event_id": "evt-failed", "source": "news", "external_id": "ext-bão-0",
                         "content": {"transcript": {"status": "FAILED", "error_code": "X"}}})
            path.write_text("\n".join(json.dumps(row, ensure_ascii=False) for row in rows) + "\n", encoding="utf-8")
            counts = import_transcripts(settings, path)
            self.assertEqual((counts["rows"], counts["transcripts"], counts["inserted"], counts["items_missing"]), (5, 4, 3, 1))
            self.assertEqual(import_transcripts(settings, path)["already_imported"], 3)
        build_documents(settings, "base-run", OTHER_VERSION)
        document = self.client[LAB_DATABASE][DOCUMENTS].find_one(
            {"preprocessing_version": OTHER_VERSION, "content_item_id": content_item_id("news", "ext-vàng-0")})
        self.assertIn("transcript", [part["part"] for part in document["text_parts"]])
        self.assertIn("lời thoại vàng 0", document["analysis_text"])
        self.assertNotIn("[âm nhạc]", document["analysis_text"])
        self.assertEqual(self.client[self.source.database][OBSERVATIONS].count_documents({"kafka.topic": "backfill-transcripts"}), 0)


if __name__ == "__main__":
    unittest.main()


@unittest.skipUnless(os.environ.get("PROCESSOR_INTEGRATION") == "1", "needs MongoDB from docker-compose.test.yml")
class ImportEmbeddingsIntegrationTests(unittest.TestCase):
    """`lab import-embeddings` adds lab vectors of the same encoder and text, never replacing pipeline vectors."""

    def test_imports_vectors_of_the_same_text(self) -> None:
        """Copy by text across document IDs; skip other encoders, unknown texts and documents that have a vector."""

        from trend_processor.lab import import_embeddings
        from trend_processor.storage.processing import embedding_id, text_hash

        settings = Settings.from_env()
        pipeline = replace(settings.mongo, database="processor_import_pipeline")
        lab = MongoTarget(uri=settings.mongo.uri.rstrip("/") + "/?appName=lab", database="processor_import_lab", batch_size=settings.mongo.batch_size)
        client = connect(pipeline)
        self.addCleanup(client.close)
        for name in (pipeline.database, lab.database):
            client.drop_database(name)
            self.addCleanup(client.drop_database, name)
        key = "k1"
        texts = {"same": "bão số 13", "twin": "bão số 13", "renamed": "lũ miền Trung", "unknown": "no vector", "other": "other encoder",
                 "present": "kept"}
        client[pipeline.database][DOCUMENTS].insert_many([{"_id": d, "analysis_text": t} for d, t in texts.items()])

        def vector(document_id: str, text: str, value: float, identity_key: str = key) -> dict:
            return {"_id": embedding_id(document_id, identity_key), "document_id": document_id, "identity_key": identity_key,
                    "text_sha256": text_hash(text), "vector": [value, value], "dimension": 2}

        client[pipeline.database][EMBEDDINGS].insert_one(vector("present", "kept", 1.0))
        client[lab.database][EMBEDDINGS].insert_many([
            vector("same", "bão số 13", 2.0), vector("lab-v3-doc", "lũ miền Trung", 3.0),
            vector("present", "kept", 9.0), vector("other", "other encoder", 4.0, identity_key="other-encoder"),
        ])

        counts = import_embeddings(lab, pipeline, key)

        self.assertEqual(counts, {"documents": 6, "already_present": 1, "imported": 3, "no_lab_vector": 2, "missing_after": 2})
        rows = {row["document_id"]: row for row in client[pipeline.database][EMBEDDINGS].find()}
        self.assertEqual({d: row["vector"] for d, row in rows.items()}, {"present": [1.0, 1.0], "same": [2.0, 2.0], "twin": [2.0, 2.0], "renamed": [3.0, 3.0]})
        self.assertEqual(rows["renamed"]["_id"], embedding_id("renamed", key))
        self.assertEqual(rows["renamed"]["imported_from"], "lab")
        with self.assertRaises(ValueError):
            import_embeddings(pipeline, pipeline, key)
