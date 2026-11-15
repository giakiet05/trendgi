"""Unit tests for file-mode preprocessing, replay routing and the file CLI commands."""

from __future__ import annotations

import io
import json
import os
import tempfile
import unittest
from contextlib import redirect_stdout
from pathlib import Path
from unittest.mock import patch

from fixtures import news_event, raw_event, transcript
from trend_processor.__main__ import main
from trend_processor.jsonl import preprocess_jsonl
from trend_processor.preprocessing.identity import content_item_id
from trend_processor.replay import ReplayNotAllowedError, _route, replay_jsonl


def write_lines(path: Path, lines: list[bytes]) -> None:
    """Write raw byte lines with newline terminators."""

    path.write_bytes(b"".join(line + b"\n" for line in lines))


def read_jsonl(path: Path) -> list[dict]:
    """Read a JSONL file into dictionaries."""

    return [json.loads(line) for line in path.read_text(encoding="utf-8").splitlines()]


class PreprocessJsonlTests(unittest.TestCase):
    """File mode applies the same rules as the Spark path."""

    def setUp(self) -> None:
        """Create a temporary workspace."""

        self.tmp = tempfile.TemporaryDirectory()
        self.root = Path(self.tmp.name)

    def tearDown(self) -> None:
        """Remove the workspace."""

        self.tmp.cleanup()

    def test_counts_dedup_rejections_and_documents(self) -> None:
        """Replays, invalid lines and item grouping are reported like the ingest step."""

        content = raw_event()["content"]
        old = raw_event(external_id="v1", collected_at="2026-11-10T10:00:00Z", content={**content, "transcript": transcript()})
        new = raw_event(external_id="v1", collected_at="2026-11-10T11:00:00Z",
                        content={**content, "transcript": transcript("FAILED")})
        news = news_event()
        invalid = raw_event()
        del invalid["author"]
        source = self.root / "raw.jsonl"
        write_lines(source, [json.dumps(old).encode(), b"", json.dumps(new).encode(), json.dumps(news).encode(),
                             json.dumps(news).encode(), b"{oops", json.dumps(invalid).encode(),
                             json.dumps({"source": "myspace"}).encode()])

        report = preprocess_jsonl(source, self.root / "out")

        counts = report["counts"]
        self.assertEqual((counts["records_read"], counts["accepted"], counts["replayed"]), (7, 3, 1))
        self.assertEqual((counts["rejected_INVALID_JSON"], counts["rejected_INVALID_CONTRACT"]), (1, 2))
        self.assertEqual((counts["items"], counts["documents"], counts["transcript_borrowed"]), (2, 2, 1))
        self.assertEqual([r["line"] for r in report["rejections"]], [6, 7, 8])
        documents = {doc["content_item_id"]: doc for doc in read_jsonl(self.root / "out" / "documents.jsonl")}
        video = documents[content_item_id("youtube", "v1")]
        self.assertEqual(video["observation_id"], new["event_id"])
        self.assertIn(("transcript", old["event_id"]), [(part["part"], part["observation_id"]) for part in video["text_parts"]])
        self.assertTrue(video["collected_at"].endswith("Z"))
        items = read_jsonl(self.root / "out" / "items.jsonl")
        self.assertEqual(sorted(item["observation_count"] for item in items), [1, 2])
        stored = json.loads((self.root / "out" / "report.json").read_text(encoding="utf-8"))
        self.assertEqual(stored["counts"], counts)
        self.assertEqual(len(stored["input"]["sha256"]), 64)

    def test_refuses_existing_output_and_leaves_no_temporary_dirs(self) -> None:
        """Existing output is never overwritten; success leaves only the final directory."""

        source = self.root / "raw.jsonl"
        write_lines(source, [json.dumps(news_event()).encode()])
        (self.root / "taken").mkdir()
        with self.assertRaises(FileExistsError):
            preprocess_jsonl(source, self.root / "taken")
        preprocess_jsonl(source, self.root / "fresh")
        self.assertEqual(sorted(p.name for p in self.root.iterdir()), ["fresh", "raw.jsonl", "taken"])
        self.assertEqual(sorted(p.name for p in (self.root / "fresh").iterdir()),
                         ["documents.jsonl", "items.jsonl", "report.json"])

    def test_cli_runs_without_pipeline_environment(self) -> None:
        """preprocess-jsonl needs no MongoDB/Kafka variables; bad paths exit with code 2."""

        source = self.root / "raw.jsonl"
        write_lines(source, [json.dumps(news_event()).encode()])
        output = io.StringIO()
        with redirect_stdout(output):
            code = main(["preprocess-jsonl", str(source), "--output", str(self.root / "cli")])
        self.assertEqual(code, 0)
        self.assertEqual(json.loads(output.getvalue().splitlines()[-1])["counts"]["documents"], 1)
        with redirect_stdout(io.StringIO()):
            self.assertEqual(main(["preprocess-jsonl", str(self.root / "missing.jsonl"), "--output", str(self.root / "x")]), 2)


class ReplayTests(unittest.TestCase):
    """Replay is guarded and routes like the scrapers."""

    def test_route_uses_source_topic_and_scraper_key(self) -> None:
        """Valid events get their source topic and `source:external_id` key; others are unroutable."""

        event = news_event(external_id="n-1")
        self.assertEqual(_route(json.dumps(event).encode()), ("raw-news", b"news:n-1"))
        self.assertIsNone(_route(b"{oops"))
        self.assertIsNone(_route(b"[]"))
        self.assertIsNone(_route(json.dumps({"source": "myspace"}).encode()))

    def test_replay_requires_explicit_permission(self) -> None:
        """Without the isolation flag nothing is published."""

        with self.assertRaises(ReplayNotAllowedError):
            replay_jsonl(Path("/nonexistent.jsonl"), "kafka:9092", allowed=False)

    def test_cli_replay_refuses_without_flag(self) -> None:
        """The CLI exits with code 2 when replay is not enabled."""

        with patch.dict(os.environ, {"KAFKA_BOOTSTRAP_SERVERS": "kafka:9092"}):
            os.environ.pop("PROCESSOR_ALLOW_REPLAY", None)
            self.assertEqual(main(["replay-jsonl", "/nonexistent.jsonl"]), 2)


if __name__ == "__main__":
    unittest.main()
