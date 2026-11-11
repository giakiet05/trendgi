"""Unit tests for normalization, composition, record parsing and selection rules."""

from __future__ import annotations

import json
import unittest
from datetime import datetime, timezone

from fixtures import news_event, observation, raw_event, transcript
from trend_processor.preprocessing.compose import compose_text
from trend_processor.preprocessing.identity import content_item_id, document_id
from trend_processor.preprocessing.normalize import normalize_text
from trend_processor.preprocessing.records import KafkaRecord, Rejection, parse_record
from trend_processor.preprocessing.selection import build_document, latest_observation, summarize_item

BUILT_AT = datetime(2026, 11, 11, 8, tzinfo=timezone.utc)


class NormalizeTests(unittest.TestCase):
    """Safe normalization keeps meaning while cleaning encoding noise."""

    def test_nfc_whitespace_and_control_characters(self) -> None:
        """Decomposed Vietnamese becomes NFC; Cc chars and repeated spaces collapse."""

        decomposed = "Giá   vàng\x00\x07 tăng\r\n\r\n\r\n\r\nmạnh  "
        self.assertEqual(normalize_text(decomposed), "Giá vàng tăng\n\nmạnh")

    def test_emoji_joiner_url_and_negation_survive(self) -> None:
        """Format characters such as ZWJ are not Cc and must be kept."""

        value = "Không mua 👨‍👩‍👧 https://x.vn/a?b=1"
        self.assertEqual(normalize_text(value), value)

    def test_html_only_when_declared(self) -> None:
        """Markup is parsed only on request and script/style content is dropped."""

        raw = "<p>Tin &amp; bài</p><script>alert(1)</script><div>Tiếp</div>"
        self.assertEqual(normalize_text(raw), raw)
        self.assertEqual(normalize_text(raw, is_html=True), "Tin & bài\n\nTiếp")


class ComposeTests(unittest.TestCase):
    """Composition order, deduplication and tag handling."""

    def test_order_dedup_and_missing_tags(self) -> None:
        """Identical title/text appear once; tags already present as hashtags are not repeated."""

        composed = compose_text(title="Giá vàng", body="Giá vàng", tags=["#giávàng", "kinhte", "kinhte"],
                                observation_id="o1", transcript="Phụ đề #kinhte", transcript_observation_id="o0")
        self.assertEqual(composed.text, "Giá vàng\nPhụ đề #kinhte\n#giávàng")
        self.assertEqual([(p.part, p.observation_id) for p in composed.parts],
                         [("title", "o1"), ("transcript", "o0"), ("tags", "o1")])

    def test_whole_hashtag_match(self) -> None:
        """A longer hashtag does not hide a shorter missing one."""

        composed = compose_text(title=None, body="#vangbac", tags=["vang"], observation_id="o1")
        self.assertEqual(composed.text, "#vangbac\n#vang")

    def test_empty_parts(self) -> None:
        """Null, empty and whitespace-only parts produce empty text and no parts."""

        composed = compose_text(title=None, body="  \n ", tags=[], observation_id="o1")
        self.assertEqual((composed.text, composed.parts), ("", ()))


class RecordTests(unittest.TestCase):
    """Kafka records become unchanged raw copies plus five processor fields."""

    def parse(self, value: bytes | None, topic: str = "raw-youtube") -> dict | Rejection:
        """Parse a record at a fixed coordinate."""

        return parse_record(KafkaRecord(topic, 1, 42, value), run_id="run-1", stored_at=BUILT_AT)

    def test_accepted_record_preserves_raw_fields(self) -> None:
        """Every raw field is kept untouched and only processor fields are added."""

        event = raw_event(content={**raw_event()["content"], "transcript": transcript()})
        result = self.parse(json.dumps(event).encode())
        self.assertIsInstance(result, dict)
        added = set(result) - set(event)
        self.assertEqual(added, {"_id", "content_item_id", "kafka", "ingest_run_id", "stored_at"})
        self.assertEqual({key: result[key] for key in event}, event)
        self.assertEqual(result["_id"], event["event_id"])
        self.assertEqual(result["kafka"], {"topic": "raw-youtube", "partition": 1, "offset": 42})
        self.assertEqual(result["content_item_id"], content_item_id("youtube", "abcdefghijk"))

    def test_rejection_codes(self) -> None:
        """Each invalid input maps to a stable reason code."""

        invalid_contract = raw_event()
        del invalid_contract["discovery"]
        cases = {
            None: "EMPTY_VALUE",
            b"\xff\xfe": "INVALID_ENCODING",
            b"{not json": "INVALID_JSON",
            b"[]": "INVALID_CONTRACT",
            json.dumps(invalid_contract).encode(): "INVALID_CONTRACT",
        }
        for value, code in cases.items():
            with self.subTest(code=code):
                result = self.parse(value)
                self.assertIsInstance(result, Rejection)
                self.assertEqual(result.code, code)
                self.assertLessEqual(len(result.message), 300)

    def test_source_must_match_topic(self) -> None:
        """A news event published to the YouTube topic is rejected."""

        result = self.parse(json.dumps(news_event()).encode(), topic="raw-youtube")
        self.assertEqual(result.code, "TOPIC_SOURCE_MISMATCH")

    def test_v1_events_remain_readable(self) -> None:
        """Legacy v1 events without media fields are still accepted."""

        event = raw_event(schema_version=1)
        del event["content"]["media"], event["content"]["media_completeness"]
        self.assertIsInstance(self.parse(json.dumps(event).encode()), dict)


class SelectionTests(unittest.TestCase):
    """Observation selection, item summaries and document building."""

    def test_item_and_document_ids_are_deterministic(self) -> None:
        """Same inputs always produce the same IDs; sources do not collide."""

        self.assertEqual(content_item_id("news", "x"), content_item_id("news", "x"))
        self.assertNotEqual(content_item_id("news", "x"), content_item_id("tiktok", "x"))
        self.assertNotEqual(document_id("i", "v1"), document_id("i", "v2"))

    def test_latest_uses_collection_time_then_offset(self) -> None:
        """Later collection wins over input order; equal times fall back to offset."""

        early = observation(raw_event(collected_at="2026-11-07T03:00:00Z"), offset=9)
        late = observation(raw_event(collected_at="2026-11-07T04:00:00.123456Z"), offset=1)
        tie = observation(raw_event(collected_at="2026-11-07T04:00:00.123456Z"), offset=2)
        self.assertIs(latest_observation([late, early]), late)
        self.assertIs(latest_observation([late, tie, early]), tie)

    def test_summary_keeps_first_published_at_and_flags_conflict(self) -> None:
        """published_at never flips to a later value; disagreement is only flagged."""

        first = observation(raw_event(collected_at="2026-11-07T03:00:00Z", published_at=None), offset=0)
        second = observation(raw_event(collected_at="2026-11-07T04:00:00Z", published_at="2026-11-07T02:00:00Z"), offset=1)
        third = observation(raw_event(collected_at="2026-11-07T05:00:00Z", published_at="2026-11-07T02:30:00Z",
                                      url="https://youtu.be/abcdefghijk"), offset=2)
        summary = summarize_item(first["content_item_id"], [third, first, second])
        fields = summary.fields
        self.assertEqual(fields["published_at"], datetime(2026, 11, 7, 2, tzinfo=timezone.utc))
        self.assertTrue(summary.published_at_conflict)
        self.assertEqual(fields["observation_count"], 3)
        self.assertEqual(fields["latest_observation_id"], third["_id"])
        self.assertEqual(fields["canonical_url"], "https://youtu.be/abcdefghijk")
        self.assertEqual((fields["first_seen_at"].hour, fields["last_seen_at"].hour), (3, 5))

    def test_document_borrows_older_successful_transcript(self) -> None:
        """A later transcript timeout keeps the earlier subtitles with provenance."""

        content = raw_event()["content"]
        old = observation(raw_event(collected_at="2026-11-07T03:00:00Z", content={**content, "transcript": transcript()}), 0)
        new = observation(raw_event(collected_at="2026-11-07T04:00:00Z",
                                    content={**content, "transcript": transcript("FAILED")}), 1)
        result = build_document(old["content_item_id"], [old, new], version="v1", run_id="run-2", built_at=BUILT_AT)
        document = result.document
        self.assertTrue(result.transcript_borrowed)
        self.assertEqual(document["observation_id"], new["_id"])
        self.assertIn("Giá vàng hôm nay giảm mạnh.", document["analysis_text"])
        self.assertIn({"part": "transcript", "observation_id": old["_id"]}, document["text_parts"])
        self.assertEqual(document["_id"], document_id(old["content_item_id"], "v1"))
        self.assertEqual(document["char_length"], len(document["analysis_text"]))

    def test_empty_latest_text_is_not_replaced_by_older_content(self) -> None:
        """Only transcripts are borrowed; emptied text stays empty and is flagged."""

        old = observation(news_event(collected_at="2026-11-07T03:00:00Z"), 0)
        emptied = news_event(collected_at="2026-11-07T04:00:00Z")
        emptied["content"] = {**emptied["content"], "title": None, "text": "  "}
        new = observation(emptied, 1)
        result = build_document(old["content_item_id"], [old, new], version="v1", run_id="r", built_at=BUILT_AT)
        self.assertEqual(result.document["analysis_text"], "")
        self.assertEqual(result.document["flags"], {"empty_text": True, "short_text": False})
        self.assertFalse(result.transcript_borrowed)

    def test_short_text_is_flagged_not_dropped(self) -> None:
        """Short documents are kept with a flag."""

        event = news_event()
        event["content"] = {**event["content"], "title": "Bão", "text": None}
        result = build_document("i", [observation(event)], version="v1", run_id="r", built_at=BUILT_AT)
        self.assertEqual(result.document["analysis_text"], "Bão")
        self.assertEqual(result.document["flags"], {"empty_text": False, "short_text": True})


if __name__ == "__main__":
    unittest.main()
