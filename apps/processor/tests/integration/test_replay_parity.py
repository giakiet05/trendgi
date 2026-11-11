"""Replay a JSONL file through Kafka + Spark and check parity with the plain-Python file mode."""

from __future__ import annotations

import json
import os
import sys
import tempfile
import unittest
from dataclasses import replace
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "unit"))

from fixtures import news_event, raw_event, transcript  # noqa: E402
from trend_processor.app import build_application  # noqa: E402
from trend_processor.config import Settings  # noqa: E402
from trend_processor.execution.models import RunKind  # noqa: E402
from trend_processor.jsonl import preprocess_jsonl  # noqa: E402
from trend_processor.preprocessing.compose import PREPROCESSING_VERSION  # noqa: E402
from trend_processor.replay import replay_jsonl  # noqa: E402

COMPARED_FIELDS = ("_id", "content_item_id", "observation_id", "analysis_text", "text_parts", "char_length", "flags")


@unittest.skipUnless(os.getenv("PROCESSOR_INTEGRATION"), "Run via apps/processor/docker-compose.test.yml")
class ReplayParityTests(unittest.TestCase):
    """The Spark path and the file path must produce identical documents for the same input."""

    def test_spark_and_file_mode_build_identical_documents(self) -> None:
        """Replay -> ingest documents equal preprocess-jsonl documents for every replayed item."""

        content = raw_event()["content"]
        events = [
            raw_event(external_id="parity-v", collected_at="2026-11-10T10:00:00Z", content={**content, "transcript": transcript()}),
            raw_event(external_id="parity-v", collected_at="2026-11-10T11:00:00Z",
                      content={**content, "title": "Tiêu đề mới", "transcript": transcript("FAILED")}),
            news_event(external_id="parity-n1", url="https://vnexpress.net/parity-n1"),
            news_event(external_id="parity-n2", url="https://vnexpress.net/parity-n2", content={
                **news_event()["content"], "title": None, "text": "<p>không   parse</p>"}),
        ]
        settings = Settings.from_env()
        settings = replace(settings, mongo=replace(settings.mongo, database="processor_parity"))
        with tempfile.TemporaryDirectory() as tmp:
            source = Path(tmp) / "parity.jsonl"
            source.write_text("".join(json.dumps(event, ensure_ascii=False) + "\n" for event in events), encoding="utf-8")
            counts = replay_jsonl(source, settings.kafka_bootstrap_servers, allowed=True)
            self.assertEqual(counts["published"], 4)
            file_documents = {}
            preprocess_jsonl(source, Path(tmp) / "out")
            for line in (Path(tmp) / "out" / "documents.jsonl").read_text(encoding="utf-8").splitlines():
                document = json.loads(line)
                file_documents[document["content_item_id"]] = document

        app = build_application(settings)
        try:
            db = app.client[settings.mongo.database]
            for name in ("item_observations", "content_items", "item_documents", "processing_runs"):
                db[name].delete_many({})
            run = app.service.execute(app.service.create_run(RunKind.INGEST, version=PREPROCESSING_VERSION))
            self.assertEqual(run["status"], "COMPLETED")
            stored = {doc["content_item_id"]: doc for doc in db.item_documents.find({"content_item_id": {"$in": list(file_documents)}})}
        finally:
            app.close()

        self.assertEqual(set(stored), set(file_documents))
        for item_id, file_document in file_documents.items():
            with self.subTest(item_id=item_id):
                self.assertEqual({k: stored[item_id][k] for k in COMPARED_FIELDS},
                                 {k: file_document[k] for k in COMPARED_FIELDS})
