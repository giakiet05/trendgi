"""Test actual subtitle extraction, bounded text-only IO, and honest outcome classification."""

import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

from main import (MAX_CAPTION_BYTES, ProbeError, fetch_text, language_matches, parse_subtitles, probe_video,
                  select_sample, tiktok_tracks, youtube_caption_metadata, youtube_tracks)


def tiktok_page(video_id="123", tracks=None, include_field=True):
    """Return a synthetic public page with explicit subtitle metadata for parser tests."""
    video = {"duration": 30}
    if include_field:
        video["subtitleInfos"] = tracks or []
    payload = {"__DEFAULT_SCOPE__": {"webapp.video-detail": {"statusCode": 0,
               "itemInfo": {"itemStruct": {"id": video_id, "video": video}}}}}
    return '<script id="__UNIVERSAL_DATA_FOR_REHYDRATION__">' + json.dumps(payload) + '</script>'


def youtube_page(video_id="abcdefghijk", tracks=None, status="OK"):
    """Return a synthetic public player response containing optional caption tracks."""
    payload = {"videoDetails": {"videoId": video_id}, "playabilityStatus": {"status": status},
               "captions": {"playerCaptionsTracklistRenderer": {"captionTracks": tracks or []}}}
    return 'var ytInitialPlayerResponse = ' + json.dumps(payload) + '; unrelated = {}'


class TranscriptTests(unittest.TestCase):
    """Exercise parsing and failure boundaries without external requests or third-party packages."""

    def test_tiktok_tracks_extract_language_and_never_invent_generated_status(self):
        """Read observed URLs/languages and retain unknown manual/automatic provenance."""
        tracks, evidence = tiktok_tracks(tiktok_page(tracks=[{"Url": "https://example.com/sub.vtt", "LanguageCodeName": "vi", "Format": "webvtt"}]), "123")
        self.assertEqual(tracks[0]["language"], "vi")
        self.assertIsNone(tracks[0]["is_generated"])
        self.assertTrue(evidence["metadata_observed"])

    def test_absent_tiktok_tracks_is_distinct_from_missing_metadata(self):
        """Only report an empty observed track list after seeing valid matching item metadata."""
        tracks, evidence = tiktok_tracks(tiktok_page(include_field=False), "123")
        self.assertEqual(tracks, [])
        self.assertFalse(evidence["subtitle_infos_present"])
        with self.assertRaises(ProbeError) as caught:
            tiktok_tracks('<html>Loading</html>', "123")
        self.assertEqual(caught.exception.code, "metadata_unavailable")

    def test_tiktok_challenge_is_not_a_missing_transcript(self):
        """Recognize a visible access challenge instead of classifying the video as captionless."""
        with self.assertRaises(ProbeError) as caught:
            tiktok_tracks('<script id="cs"></script>', "123")
        self.assertEqual(caught.exception.code, "challenge")

    def test_mismatched_video_identity_fails(self):
        """Reject metadata belonging to another video on either platform."""
        for function, page, identity in ((tiktok_tracks, tiktok_page(), "999"), (youtube_tracks, youtube_page(), "otherother1")):
            with self.subTest(parser=function.__name__), self.assertRaises(ProbeError) as caught:
                function(page, identity)
            self.assertEqual(caught.exception.code, "video_id_mismatch")

    def test_youtube_tracks_keep_generated_marker(self):
        """Read automatic Vietnamese captions without interpreting arbitrary page captcha strings as a challenge."""
        tracks, evidence = youtube_tracks(youtube_page(tracks=[{"baseUrl": "https://example.com/sub", "languageCode": "vi", "kind": "asr"}]) + ' captcha library', "abcdefghijk")
        self.assertTrue(tracks[0]["is_generated"])
        self.assertEqual(evidence["playability"], "OK")

    def test_youtube_login_is_not_no_tracks(self):
        """Keep login-required pages separate from successfully observed empty caption metadata."""
        with self.assertRaises(ProbeError) as caught:
            youtube_tracks(youtube_page(status="LOGIN_REQUIRED"), "abcdefghijk")
        self.assertEqual(caught.exception.code, "login_required")

    def test_vtt_and_srt_preserve_text_and_timing(self):
        """Parse subtitle cues while preserving Vietnamese negation and decoding markup/entities."""
        for payload in ("WEBVTT\n\n00:00:01.000 --> 00:00:03.500\n<b>Không tăng</b> &amp; chưa giảm!\n", "1\n00:00:01,000 --> 00:00:03,500\nKhông tăng &amp; chưa giảm!\n"):
            with self.subTest(payload=payload[:10]):
                self.assertEqual(parse_subtitles(payload), [{"text": "Không tăng & chưa giảm!", "start": 1.0, "duration": 2.5}])

    def test_json3_and_tiktok_utterances(self):
        """Read both platform JSON caption formats and convert millisecond timings."""
        payload = {"events": [{"tStartMs": 1000, "dDurationMs": 2000, "segs": [{"utf8": "Giá "}, {"utf8": "vàng"}]}]}
        self.assertEqual(parse_subtitles(json.dumps(payload)), [{"text": "Giá vàng", "start": 1, "duration": 2}])
        payload = {"utterances": [{"start_time": 1000, "end_time": 3000, "text": "Giá vàng"}]}
        self.assertEqual(parse_subtitles(json.dumps(payload)), [{"text": "Giá vàng", "start": 1, "duration": 2}])

    def test_xml_captions_and_noncaption_html(self):
        """Parse public timed-text XML but reject HTML error pages as subtitle text."""
        self.assertEqual(parse_subtitles('<transcript><text start="2" dur="3">Không tăng!</text></transcript>'), [{"text": "Không tăng!", "start": 2, "duration": 3}])
        with self.assertRaises(ProbeError):
            parse_subtitles('<html><p>Not a transcript</p></html>')

    def test_empty_and_malformed_captions_fail_explicitly(self):
        """Do not count an empty HTTP-200 response or corrupt subtitle data as a success."""
        for payload in ("", "WEBVTT\n", '{"unexpected": []}', '<broken', '1\nbad --> timestamp\ntext\n'):
            with self.subTest(payload=payload), self.assertRaises(ProbeError):
                parse_subtitles(payload)

    def test_fetch_refuses_media_without_requesting_it(self):
        """Prevent explicit video/audio URLs from issuing network requests."""
        with patch('main.urlopen') as request:
            with self.assertRaises(ProbeError) as caught:
                fetch_text('https://example.com/video.mp4')
            self.assertEqual(caught.exception.code, "media_resource_rejected")
            request.assert_not_called()

    def test_fetch_checks_mime_before_reading_body(self):
        """Reject unexpected media responses before reading any audio/video bytes."""
        with patch('main.urlopen') as request:
            response = request.return_value.__enter__.return_value
            response.headers.get_content_type.return_value = 'video/mp4'
            response.status = 200
            with self.assertRaises(ProbeError):
                fetch_text('https://example.com/unknown')
            response.read.assert_not_called()

    def test_fetch_caps_response_size(self):
        """Reject oversized text resources instead of accumulating unbounded storage/memory."""
        with patch('main.urlopen') as request:
            response = request.return_value.__enter__.return_value
            response.headers.get_content_type.return_value = 'text/vtt'
            response.status = 200
            response.read.return_value = b'x' * 11
            with self.assertRaises(ProbeError) as caught:
                fetch_text('https://example.com/sub', limit=10)
            self.assertEqual(caught.exception.code, 'resource_too_large')

    def test_probe_only_downloads_selected_language_and_hides_signed_url(self):
        """Fetch one Vietnamese track and persist text/provenance rather than signed URL parameters."""
        secret_url = 'https://example.com/sub.vtt?signature=private'
        record = {'source': 'tiktok', 'external_id': '123', 'url': 'https://www.tiktok.com/@test/video/123'}
        page = tiktok_page(tracks=[{'Url': secret_url, 'LanguageCodeName': 'vi', 'Format': 'webvtt'}])
        captions = 'WEBVTT\n\n00:00.000 --> 00:01.000\nGiá vàng\n'
        with patch('main.fetch_text', side_effect=[(page, 200, 1000), (captions, 200, 100)]) as fetch:
            result = probe_video(record)
        self.assertEqual(result['status'], 'success')
        self.assertEqual(result['text'], 'Giá vàng')
        self.assertNotIn('signature', json.dumps(result))
        self.assertEqual(fetch.call_args_list[1].args, (secret_url, 15, MAX_CAPTION_BYTES))
        self.assertEqual(fetch.call_args_list[1].kwargs, {'expected_format': 'webvtt'})

    def test_other_language_is_not_silently_translated(self):
        """Record language unavailability without downloading or auto-translating an unrelated track."""
        page = youtube_page(tracks=[{'baseUrl': 'https://example.com/sub', 'languageCode': 'en'}])
        tracks, evidence = youtube_tracks(page, 'abcdefghijk')
        with patch('main.fetch_text', return_value=(page, 200, 1000)) as fetch, patch('main.youtube_caption_metadata', return_value=(tracks, evidence)):
            result = probe_video({'source': 'youtube', 'external_id': 'abcdefghijk', 'url': 'https://www.youtube.com/watch?v=abcdefghijk'})
        self.assertEqual(result['status'], 'language_unavailable')
        self.assertEqual(fetch.call_count, 1)

    def test_platform_locale_codes_use_same_language(self):
        """Recognize TikTok vie-VN as Vietnamese while preserving unrelated-language distinctions."""
        for code in ('vi', 'vi-VN', 'vie-VN', 'vie', 'vi_VN'):
            with self.subTest(code=code):
                self.assertTrue(language_matches(code, 'vi'))
        self.assertFalse(language_matches('eng-US', 'vi'))
        self.assertFalse(language_matches(None, 'vi'))

    def test_advertised_webvtt_requires_text_signature_when_mime_is_wrong(self):
        """Allow TikTok's mislabeled subtitle text, but stop after 64 bytes if the resource is binary."""
        prefix = b'WEBVTT\n\n00:00.000 --> 00:01.000\nText\n'
        with patch('main.urlopen') as request:
            response = request.return_value.__enter__.return_value
            response.headers.get_content_type.return_value = 'video/mp4'
            response.status = 200
            response.read.side_effect = [prefix, b'']
            text, _, size = fetch_text('https://example.com/caption', expected_format='webvtt')
            self.assertEqual(text, prefix.decode())
            self.assertEqual(size, len(prefix))
        with patch('main.urlopen') as request:
            response = request.return_value.__enter__.return_value
            response.headers.get_content_type.return_value = 'video/mp4'
            response.status = 200
            response.read.return_value = b'\x00\x00\x00\x18ftypmp42'
            with self.assertRaises(ProbeError):
                fetch_text('https://example.com/caption', expected_format='webvtt')
            response.read.assert_called_once_with(64)

    def test_youtube_public_player_metadata_uses_only_caption_fields(self):
        """Fetch metadata using a page-provided public client key and retain only selected caption provenance."""
        player = {'videoDetails': {'videoId': 'abcdefghijk'}, 'playabilityStatus': {'status': 'OK'},
                  'captions': {'playerCaptionsTracklistRenderer': {'captionTracks': [
                      {'baseUrl': 'https://example.com/caption', 'languageCode': 'vi'}]}}}
        with patch('main.fetch_text', return_value=(json.dumps(player), 200, 500)) as fetch:
            tracks, evidence = youtube_caption_metadata('"INNERTUBE_API_KEY":"public-page-key"', 'abcdefghijk', 15)
        self.assertEqual(tracks[0]['provenance'], 'youtube_player_android_caption_tracks')
        self.assertEqual(evidence['metadata_surface'], 'youtube_player_android')
        self.assertEqual(fetch.call_count, 1)
        self.assertEqual(fetch.call_args.kwargs['post_body']['videoId'], 'abcdefghijk')

    def test_sampling_is_deterministic_unique_and_balanced_by_scope(self):
        """Select unique source IDs reproducibly with both seed and keyword discoveries."""
        records = [{'source': 'youtube', 'external_id': f'videoid{i:04}', 'url': 'unused', 'collected_at': '2026-11-04T00:00:00Z',
                    'content': {'title': 'Ví dụ', 'text': ''}, 'discovery': {'scope': 'seed' if i < 10 else 'expanded'}} for i in range(20)]
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / 'raw.jsonl'
            path.write_text('\n'.join(json.dumps(row) for row in records + [records[0]]), encoding='utf-8')
            first, second = select_sample(path, 10), select_sample(path, 10)
        self.assertEqual(first, second)
        self.assertEqual(len({row['external_id'] for row in first}), 10)
        self.assertEqual(sum(row['discovery']['scope'] == 'seed' for row in first), 5)


if __name__ == '__main__':
    unittest.main()
