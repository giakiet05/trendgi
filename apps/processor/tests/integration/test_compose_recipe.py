"""SELECT_DOCUMENTS and EMBED_DOCUMENTS with compose recipes against a real MongoDB (plan v0.8 3.19, ADR-0035)."""

from __future__ import annotations

import hashlib
import os
import unittest
import uuid
from dataclasses import replace
from datetime import datetime, timedelta, timezone

import numpy as np
from trend_processor.config import EmbeddingSettings, Settings
from trend_processor.preprocessing.compose import PREPROCESSING_VERSION
from trend_processor.processing.embedding import identity_of
from trend_processor.steps.base import StepContext, StepError
from trend_processor.steps.embed_documents import EmbedDocumentsStep
from trend_processor.steps.select_documents import SelectDocumentsStep
from trend_processor.storage.mongo import DOCUMENTS, connect, ensure_indexes
from trend_processor.storage.processing import (
    COMPOSED_TEXTS,
    EMBEDDINGS,
    RUN_DOCUMENTS,
    ensure_processing_indexes,
    selected_documents,
    vector_key,
)
from trend_processor.worker.schemas import JobInput

T = datetime(2026, 11, 4, 12, tzinfo=timezone.utc)
# Words that decide a fake vector's direction; "nhạc" marks song lyrics unrelated to the post.
CENTERS = {"vàng": 0, "bão": 1, "nhạc": 2}
PARAMETERS = {
    "max_item_age_hours": 720, "cluster_window_hours": 48, "trend_window_hours": 6, "baseline_windows": 4,
    "coverage_start": None, "min_cluster_size": 5, "min_samples": 2, "umap_neighbors": 5, "umap_components": 2,
    "seed": 42, "topic_match_threshold": 0.8, "score": {},
    "lifecycle": {"min_items_enough_data": 5, "min_channels_spread": 3, "change_ratio": 1.5, "stable_observations": 3,
                  "falling_windows_to_end": 2},
    "detection": {"baseline_days": 1},
}


class FakeEmbedder:
    """Keyword-aware vectors: the first known word sets the direction, the text seeds a little noise."""

    provider = "fake"

    def __init__(self, settings: EmbeddingSettings) -> None:
        self.identity = identity_of(settings)
        self.texts: list[str] = []

    def encode(self, texts: list[str]) -> np.ndarray:
        """Return normalized float32 vectors."""

        self.texts.extend(texts)
        rows = []
        for text in texts:
            center = np.zeros(4, dtype=np.float32)
            center[next((index for word, index in CENTERS.items() if word in text), 3)] = 1
            seed = int(hashlib.sha256(text.encode()).hexdigest()[:8], 16)
            vector = center + np.random.default_rng(seed).normal(0, 0.01, 4).astype(np.float32)
            rows.append(vector / np.linalg.norm(vector))
        return np.stack(rows)


@unittest.skipUnless(os.environ.get("PROCESSOR_INTEGRATION") == "1", "needs MongoDB from docker-compose.test.yml")
class ComposeRecipeIntegrationTests(unittest.TestCase):
    """A non-default recipe composes from parts, stores its texts and keeps its vectors apart from the default."""

    @classmethod
    def setUpClass(cls) -> None:
        settings = Settings.from_env()
        cls.settings = replace(settings, mongo=replace(settings.mongo, database="processor_compose_recipe_it"),
                               embedding=EmbeddingSettings("local", "fake-model", "rev1", "Query: ", 512, 8, 16))
        cls.client = connect(cls.settings.mongo)
        cls.db = cls.client[cls.settings.mongo.database]
        cls.client.drop_database(cls.settings.mongo.database)
        ensure_indexes(cls.db)
        ensure_processing_indexes(cls.db)
        cls.embedders: list[FakeEmbedder] = []
        documents = [
            # Transcript on topic: kept by the gate.
            cls.document("on", title="Giá vàng hôm nay tăng mạnh", text="Giá vàng trong nước tăng theo thế giới, nhà đầu tư chú ý",
                         transcript="giá vàng sjc tăng lên kỷ lục trong phiên sáng nay"),
            # Song lyrics under a storm post: dropped by the gate.
            cls.document("lyrics", title="Bão số 3 đổ bộ miền Bắc", text="Bão số 3 gây mưa lớn diện rộng ở các tỉnh miền Bắc hôm nay",
                         transcript="lời bài hát nhạc trẻ em ơi anh nhớ em nhiều lắm đêm nay"),
            # Too short a caption to judge: the transcript is kept unchecked.
            cls.document("short", title="#bão", text=None, transcript="nhạc nền và lời bài hát dài cho video ngắn này"),
            # Built before parts existed: skipped by non-default recipes.
            {**cls.document("old", title="Giá vàng cũ", text="Giá vàng tuần trước giảm nhẹ so với tuần trước nữa"), "parts": None},
        ]
        cls.db[DOCUMENTS].insert_many(documents)

    @classmethod
    def tearDownClass(cls) -> None:
        cls.client.drop_database(cls.settings.mongo.database)
        cls.client.close()

    @staticmethod
    def document(name: str, *, title: str | None, text: str | None, transcript: str | None = None) -> dict:
        """Build a stored v3 document with parts; `analysis_text` is what the default recipe uses."""

        analysis = "\n".join(part for part in (title, text, transcript) if part)
        return {"_id": f"doc-{name}", "content_item_id": f"item-{name}", "preprocessing_version": PREPROCESSING_VERSION,
                "source": "tiktok", "channel": f"tiktok:{name}", "published_at": T - timedelta(hours=2), "collected_at": T,
                "analysis_text": analysis, "flags": {"empty_text": False, "short_text": False, "bot_author": False, "reply": False,
                                                     "low_content": False},
                "parts": {"title": title, "text": text, "transcript": transcript, "ocr": None, "hashtags": [],
                          "sources": {"title": f"obs-{name}"}}}

    def factory(self, settings: EmbeddingSettings) -> FakeEmbedder:
        """Create and remember a fake encoder."""

        embedder = FakeEmbedder(settings)
        self.embedders.append(embedder)
        return embedder

    def run_steps(self, recipe: str | None) -> tuple[str, dict, dict]:
        """Run SELECT and EMBED with a recipe and return the run ID and both step counters."""

        run_id = str(uuid.uuid4())
        job_input = JobInput.model_validate({"kind": "EVALUATE", "evaluated_at": T.isoformat(),
                                             "parameters": {**PARAMETERS, **({"compose_recipe": recipe} if recipe else {})}})
        context = StepContext(job_id=str(uuid.uuid4()), run_id=run_id)
        select = SelectDocumentsStep(self.settings, embedder_factory=self.factory)(job_input, context).counts
        embed = EmbedDocumentsStep(self.settings, self.factory)(job_input, context).counts
        return run_id, select, embed

    def test_recipe_fails_when_no_document_has_parts(self) -> None:
        saved = {row["_id"]: row["parts"] for row in self.db[DOCUMENTS].find({"parts": {"$exists": True}}, projection={"parts": 1})}
        self.addCleanup(lambda: [self.db[DOCUMENTS].update_one({"_id": key}, {"$set": {"parts": parts}}) for key, parts in saved.items()])
        self.db[DOCUMENTS].update_many({}, {"$unset": {"parts": ""}})

        with self.assertRaises(StepError) as raised:
            self.run_steps("v3-notx")

        self.assertEqual(raised.exception.code, "DOCUMENTS_MISSING_PARTS")

    def test_recipes_compose_gate_and_keep_vectors_apart(self) -> None:
        identity_key = identity_of(self.settings.embedding).key

        default_run, default_select, default_embed = self.run_steps(None)
        self.assertEqual((default_select["documents_selected"], default_embed["embeddings_created"]), (4, 4))
        self.assertIsNone(self.db[RUN_DOCUMENTS].find_one({"run_id": default_run, "text_sha256": {"$exists": True}}))

        notx_run, notx_select, notx_embed = self.run_steps("v3-notx")
        # Without its transcript the "short" post is only "#bão": too short, so it is excluded under this recipe.
        self.assertEqual((notx_select["documents_selected"], notx_select["documents_missing_parts"],
                          notx_select["documents_excluded_short_text"]), (2, 1, 1))
        texts = {document.id: document.text for document in selected_documents(self.db, notx_run)}
        self.assertNotIn("lời bài hát", texts["doc-lyrics"])
        self.assertEqual(notx_embed["embeddings_created"], 2)
        # The default recipe's vectors are untouched; the recipe has its own slot.
        self.assertEqual(self.db[EMBEDDINGS].count_documents({"_id": {"$regex": f":{identity_key}$"}}), 4)
        slot = vector_key(identity_key, "v3-notx")
        self.assertEqual(self.db[EMBEDDINGS].count_documents({"_id": {"$regex": f":{slot.replace('+', '[+]')}$"}}), 2)
        self.assertEqual(self.db[COMPOSED_TEXTS].count_documents({}), notx_select["composed_texts_written"])

        gated_run, gated_select, _ = self.run_steps("v3-gated-p95")
        self.assertEqual((gated_select["gate_checked_transcript"], gated_select["gate_dropped_transcript"]), (2, 1))
        texts = {document.id: document.text for document in selected_documents(self.db, gated_run)}
        self.assertIn("kỷ lục", texts["doc-on"])
        self.assertNotIn("lời bài hát", texts["doc-lyrics"])
        self.assertIn("nhạc nền", texts["doc-short"])

        # A rerun reuses the stored texts and part vectors: nothing is written or encoded again.
        encoded_before = sum(len(embedder.texts) for embedder in self.embedders)
        _, again_select, again_embed = self.run_steps("v3-gated-p95")
        self.assertEqual((again_select["composed_texts_written"], again_embed["embeddings_created"]), (0, 0))
        self.assertEqual(sum(len(embedder.texts) for embedder in self.embedders), encoded_before)


if __name__ == "__main__":
    unittest.main()
