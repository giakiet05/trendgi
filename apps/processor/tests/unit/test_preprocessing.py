"""Unit tests for normalization, composition, record parsing and selection rules."""

from __future__ import annotations

import json
import unittest
from datetime import datetime, timezone

from fixtures import news_event, observation, raw_event, transcript
from trend_processor.preprocessing.cleaning import (
    EXCLUDING_FLAGS,
    clean_transcript,
    content_words,
    drop_boilerplate_lines,
    is_reply,
    ocr_lines,
    signature_hashtags,
    signatures_from_observations,
    strip_hashtags,
    strip_signature_lines,
)
from trend_processor.preprocessing.compose import (
    V3_TOTAL_CHARS,
    compose_text,
    options_for,
)
from trend_processor.preprocessing.identity import content_item_id, document_id
from trend_processor.preprocessing.normalize import normalize_text
from trend_processor.preprocessing.records import KafkaRecord, Rejection, parse_record
from trend_processor.preprocessing.selection import (
    build_document,
    latest_observation,
    summarize_item,
)
from trend_processor.processing.keywords import encode_tokens, keyword_tokens_version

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


class DocumentV3Tests(unittest.TestCase):
    """Length budget and description boilerplate of document v3; v2 output stays unchanged."""

    DESCRIPTION = "\n".join([
        "Giá vàng hôm nay tăng mạnh sau phiên giao dịch biến động của thị trường thế giới.",
        "Đăng ký kênh để xem thêm video mới mỗi ngày!",
        "Facebook: fb.com/kenhtintuc",
        "Liên hệ quảng cáo: 0912 345 678",
        "Email: lienhe@kenhtintuc.vn",
        "https://youtube.com/@kenhtintuc",
        "Các chuyên gia dự báo giá vàng có thể tiếp tục tăng trong tuần tới do lạm phát.",
    ])

    def test_boilerplate_lines_dropped_only_from_youtube_descriptions(self) -> None:
        """Links, contacts and subscribe calls are dropped from YouTube text; other sources keep them."""

        cleaned, removed = drop_boilerplate_lines(self.DESCRIPTION)
        self.assertEqual(removed, 5)
        self.assertEqual(cleaned.splitlines(), [self.DESCRIPTION.splitlines()[0], self.DESCRIPTION.splitlines()[-1]])
        youtube = compose_text(title="Giá vàng", body=self.DESCRIPTION, tags=[], observation_id="o", source="youtube",
                               options=options_for("v3"))
        self.assertEqual(youtube.removed_lines, 5)
        self.assertNotIn("0912", youtube.text)
        tiktok = compose_text(title=None, body=self.DESCRIPTION, tags=[], observation_id="o", source="tiktok",
                              options=options_for("v3"))
        self.assertEqual((tiktok.removed_lines, "0912" in tiktok.text), (0, True))

    def test_long_content_line_mentioning_facebook_is_kept(self) -> None:
        """Only short lines can be boilerplate."""

        line = "Facebook vừa công bố " + "thay đổi lớn về chính sách nội dung " * 6
        self.assertEqual(drop_boilerplate_lines(line), (line, 0))

    def test_budget_caps_parts_at_word_boundaries(self) -> None:
        """Parts are cut to their caps and the total budget, and marked truncated."""

        body = " ".join(f"từ{index}" for index in range(600))
        composed = compose_text(title="Tiêu đề", body=body, tags=["vang"], observation_id="o", transcript=body + " lời",
                                transcript_observation_id="t", source="youtube", options=options_for("v3"))
        self.assertLessEqual(len(composed.text), V3_TOTAL_CHARS)
        parts = {part.part: part for part in composed.parts}
        self.assertEqual((parts["title"].truncated, parts["text"].truncated, parts["transcript"].truncated), (False, True, True))
        self.assertLessEqual(parts["text"].chars, 1000)
        self.assertFalse(parts["text"].chars and composed.text.split("\n")[1].endswith("từ"))
        self.assertEqual([part.chars for part in composed.parts], [len(line) for line in composed.text.split("\n")])

    def test_transcript_is_cleaned_and_capped(self) -> None:
        """Cues, speaker markers and repeated lines go; the transcript keeps at most its cap."""

        self.assertEqual(clean_transcript("[âm nhạc]\n>> xin chào các bạn\nxin chào các bạn\n[Music]\nhôm nay [vỗ tay] trời đẹp"),
                         "xin chào các bạn\nhôm nay trời đẹp")
        long = "\n".join(f"câu nói thứ {index} trong video" for index in range(200))
        composed = compose_text(title=None, body="Video về thời tiết", tags=[], observation_id="o", transcript="[âm nhạc]\n" + long,
                                transcript_observation_id="t", options=options_for("v3"))
        transcript = next(part for part in composed.parts if part.part == "transcript")
        self.assertTrue(transcript.truncated)
        self.assertLessEqual(transcript.chars, 600)
        self.assertNotIn("[âm nhạc]", composed.text)

    def test_transcript_variant_and_v2_unchanged(self) -> None:
        """v3-notx drops the transcript; v2 keeps every part uncut and records lengths."""

        body = "nội dung " * 400
        notx = compose_text(title=None, body="Bài viết", tags=[], observation_id="o", transcript="lời thoại", options=options_for("v3-notx"))
        self.assertEqual([part.part for part in notx.parts], ["text"])
        v2 = compose_text(title=None, body=body, tags=[], observation_id="o", source="youtube", options=options_for("v2"))
        self.assertEqual(v2.text, body.strip())
        self.assertEqual((v2.parts[0].chars, v2.parts[0].truncated, v2.removed_lines), (len(body.strip()), False, 0))
        with self.assertRaises(ValueError):
            options_for("v9")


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
        result = build_document(old["content_item_id"], [old, new], version="v2", run_id="run-2", built_at=BUILT_AT)
        document = result.document
        self.assertTrue(result.transcript_borrowed)
        self.assertEqual(document["observation_id"], new["_id"])
        self.assertIn("Giá vàng hôm nay giảm mạnh.", document["analysis_text"])
        self.assertIn(("transcript", old["_id"]), [(part["part"], part["observation_id"]) for part in document["text_parts"]])
        self.assertEqual(document["_id"], document_id(old["content_item_id"], "v2"))
        self.assertEqual(document["char_length"], len(document["analysis_text"]))

    def test_empty_latest_text_is_not_replaced_by_older_content(self) -> None:
        """Only transcripts are borrowed; emptied text stays empty and is flagged."""

        old = observation(news_event(collected_at="2026-11-07T03:00:00Z"), 0)
        emptied = news_event(collected_at="2026-11-07T04:00:00Z")
        emptied["content"] = {**emptied["content"], "title": None, "text": "  "}
        new = observation(emptied, 1)
        result = build_document(old["content_item_id"], [old, new], version="v2", run_id="r", built_at=BUILT_AT)
        self.assertEqual(result.document["analysis_text"], "")
        self.assertEqual(result.document["flags"], {"empty_text": True, "short_text": False, "bot_author": False,
                                                   "reply": False, "low_content": False})
        self.assertFalse(result.transcript_borrowed)

    def test_short_text_is_flagged_not_dropped(self) -> None:
        """Short documents are kept with a flag."""

        event = news_event()
        event["content"] = {**event["content"], "title": "Bão", "text": None}
        result = build_document("i", [observation(event)], version="v2", run_id="r", built_at=BUILT_AT)
        self.assertEqual(result.document["analysis_text"], "Bão")
        self.assertTrue(result.document["flags"]["short_text"])
        self.assertTrue(result.document["flags"]["low_content"])
        self.assertFalse(result.document["flags"]["empty_text"])



def threads_event(text: str, username: str = "fan.page", **overrides: object) -> dict:
    """Return a Threads search-card event (no author external ID) with the given text."""

    content = {"title": None, "text": text, "tags": None, "language": None, "thumbnail_url": None,
               "duration_seconds": None, "media": None, "media_completeness": "UNKNOWN"}
    base = {
        "source": "threads", "external_id": f"T{abs(hash((text, username))) % 10**9}", "content_type": "post",
        "url": f"https://www.threads.com/@{username}/post/x", "content": content, "metrics": None,
        "author": {"external_id": None, "username": username, "display_name": None, "followers": None, "verified": None},
        "discovery": {"method": "keyword_search", "scope": "expanded", "target": None, "query": "bigbang hà nội"},
        "source_specific": {"threads": {"web_status": "parsed_search_card"}},
    }
    base.update(overrides)
    return raw_event(**base)


class CleaningTests(unittest.TestCase):
    """Junk rules flag documents and strip boilerplate without touching raw data."""

    def test_signature_needs_enough_items_and_share(self) -> None:
        """Habitual hashtags of a channel become its signature; a small channel has none."""

        items = [{"theanh28", "tiktoknews", "bigbang"}, {"theanh28"}, {"theanh28", "halloween"}, {"theanh28"}, {"vang"}]
        self.assertEqual(signature_hashtags(items), frozenset({"theanh28"}))
        self.assertEqual(signature_hashtags(items[:4]), frozenset())

    def test_strip_hashtags_keeps_content_tags_and_drops_separator(self) -> None:
        """Only listed hashtags go, whole-word and case-insensitive; a lone slash line goes too."""

        text, removed = strip_hashtags("Đêm diễn #BIGBANG #TheAnh28 #theanh28trending\n/", frozenset({"theanh28"}))
        self.assertEqual(text, "Đêm diễn #BIGBANG #theanh28trending")
        self.assertEqual(removed, ["theanh28"])

    def test_content_words_ignore_mentions_urls_and_numbers(self) -> None:
        """Hashtags carry topic words; mentions, links and bare numbers do not."""

        self.assertEqual(content_words("@a @b xem https://x.vn/a cafef.vn/bo-ta 2026 #halloween #buivien"), 3)

    def test_reply_only_on_threads(self) -> None:
        """A handle line (optionally after the topic label) marks a Threads reply."""

        self.assertTrue(is_reply("threads", "@zi_kakaka\nai đúng"))
        self.assertTrue(is_reply("threads", "tình cảm\n@lejonle\nnói gì vậy"))
        self.assertFalse(is_reply("threads", "Cảm ơn @bigbang đã đến Hà Nội"))
        self.assertFalse(is_reply("tiktok", "@bạn_quay\nđêm diễn"))

    def test_document_flags_and_removed_hashtags(self) -> None:
        """Channel signatures and generic tags are removed; junk documents are flagged, not dropped."""

        caption = "Đêm diễn BIGBANG tại Mỹ Đình quá cháy, khán giả hát theo #theanh28 #xuhuong #bigbang"
        event = raw_event(source="tiktok", content={**raw_event()["content"], "title": None, "text": caption, "tags": None})
        obs = observation(event)
        channel = f"tiktok:{event['author']['external_id']}"
        document = build_document(obs["content_item_id"], [obs], version="v2", run_id="r", built_at=BUILT_AT,
                                  signatures={channel: frozenset({"theanh28"})}).document
        self.assertEqual(document["analysis_text"], "Đêm diễn BIGBANG tại Mỹ Đình quá cháy, khán giả hát theo #bigbang")
        self.assertEqual(document["removed_hashtags"], ["theanh28", "xuhuong"])
        self.assertEqual(document["channel"], channel)
        self.assertFalse(any(document["flags"][name] for name in EXCLUDING_FLAGS))
        # Kept documents carry their keyword tokens, segmented once here (plan v0.7 section 3.12).
        self.assertEqual(document["keyword_tokens"], encode_tokens(document["analysis_text"]))
        self.assertEqual(document["keyword_version"], keyword_tokens_version())

        bot = observation(threads_event("Người trong ảnh là Đoàn Lê Anh Đức, tân vô địch Olympia năm thứ 26", "meta.ai"))
        reply = observation(threads_event("@zi_kakaka\nai đúng ai sai thì tự biết thôi nha mọi người"))
        hollow = observation(threads_event("nghe mà hân hoan #theanh28", "news.page"))
        flags = {name: build_document(o["content_item_id"], [o], version="v2", run_id="r", built_at=BUILT_AT,
                                      signatures={"threads:news.page": frozenset({"theanh28"})}).document["flags"]
                 for name, o in (("bot", bot), ("reply", reply), ("hollow", hollow))}
        self.assertTrue(flags["bot"]["bot_author"])
        self.assertTrue(flags["reply"]["reply"])
        self.assertTrue(flags["hollow"]["low_content"])
        skipped = build_document(bot["content_item_id"], [bot], version="v2", run_id="r", built_at=BUILT_AT).document
        self.assertEqual((skipped["keyword_tokens"], skipped["keyword_version"]), (None, None))

    def test_ocr_signature_lines_are_removed(self) -> None:
        """OCR lines compare case-insensitively; a channel's signature lines leave the text, other lines stay."""

        self.assertEqual(ocr_lines("Hotline  0983 663 092\nAB\nTin NÓNG"), {"hotline 0983 663 092", "tin nóng"})
        items = [ocr_lines(f"HOTLINE 0983 663 092\nsự kiện {n}") for n in range(5)]
        signature = signature_hashtags(items)
        self.assertEqual(signature, frozenset({"hotline 0983 663 092"}))
        self.assertEqual(strip_signature_lines("Hotline 0983  663 092\nCầu Vàng đông khách", signature), ("Cầu Vàng đông khách", 1))
        self.assertEqual(strip_signature_lines("hotline 0983 663 092", signature), (None, 1))
        self.assertEqual(strip_signature_lines(None, signature), (None, 0))

    def test_signatures_from_observations_use_username_for_threads(self) -> None:
        """Threads channels are keyed by username because the external ID is absent."""

        history = {f"i{n}": [observation(threads_event(f"bài số {n} #hoatuoi #hanoi", "shop.hoa"), n)] for n in range(5)}
        self.assertEqual(signatures_from_observations(history), {"threads:shop.hoa": frozenset({"hoatuoi", "hanoi"})})


if __name__ == "__main__":
    unittest.main()
