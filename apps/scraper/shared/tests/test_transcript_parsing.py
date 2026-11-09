"""Verify subtitle formats and honest timing/language semantics without IO."""

import json
import unittest

from scraper_shared.transcripts.models import TranscriptError, language_matches
from scraper_shared.transcripts.parsing import parse_subtitles


class ParsingTests(unittest.TestCase):
    """Preserve words, Vietnamese accents and observed cue timings."""

    def test_vtt_srt_and_xml(self) -> None:
        """Decode equivalent timed captions across the three text encodings."""

        for payload in ("WEBVTT\n\n00:01.000 --> 00:03.500\n<b>Không tăng</b> &amp; chưa giảm!\n",
                        "1\n00:00:01,000 --> 00:00:03,500\nKhông tăng &amp; chưa giảm!\n",
                        '<transcript><text start="1" dur="2.5">Không tăng &amp; chưa giảm!</text></transcript>'):
            with self.subTest(payload=payload[:12]):
                self.assertEqual(parse_subtitles(payload), [{"text": "Không tăng & chưa giảm!", "start": 1, "duration": 2.5}])

    def test_json3_and_utterances(self) -> None:
        """Convert observed millisecond times without inventing absent values."""

        for data in ({"events": [{"segs": [{"utf8": "Giá "}, {"utf8": "vàng"}], "tStartMs": 1000, "dDurationMs": 2000}]},
                     {"utterances": [{"text": "Giá vàng", "start_time": 1000, "end_time": 3000}]}):
            self.assertEqual(parse_subtitles(json.dumps(data)), [{"text": "Giá vàng", "start": 1, "duration": 2}])
        self.assertIsNone(parse_subtitles('{"events":[{"segs":[{"utf8":"Text"}]}]}')[0]["start"])

    def test_empty_invalid_and_nonfinite_captions(self) -> None:
        """Reject false successes, HTML error pages and invalid numeric timings."""

        for payload in ("", "WEBVTT\n", '{"other":[]}', '<html><p>Error</p></html>',
                        '1\n00:02.000 --> 00:01.000\nBackwards\n',
                        '<transcript><text start="nan">Text</text></transcript>',
                        '{"events":[{"tStartMs":-1,"segs":[{"utf8":"Text"}]}]}'):
            with self.subTest(payload=payload), self.assertRaises(TranscriptError):
                parse_subtitles(payload)

    def test_vietnamese_locale_aliases(self) -> None:
        """Match observed vi/vie locales without interpreting English tracks as Vietnamese."""

        for code in ("vi", "vi-VN", "vie-VN", "vi_VN", "vie"):
            self.assertTrue(language_matches(code, "vi"))
        self.assertFalse(language_matches("en", "vi"))
        self.assertFalse(language_matches(None, "vi"))
