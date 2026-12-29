"""Test backend target validation and per-poll defaults without external services."""

import unittest
from dataclasses import dataclass
from uuid import uuid4, uuid7

from pydantic import ValidationError
from scraper_shared.api.commands import (
    OPTION_FIELDS,
    PollCommand,
    command_settings,
    prepare_command,
    profile_targets,
)
from trend_contracts import Source


@dataclass(frozen=True)
class Settings:
    """Provide distinct immutable environment defaults for all source option mappings."""

    seed_limit: int = 11
    keyword_limit: int = 22
    seed_timeout_seconds: float = 33
    keyword_timeout_seconds: float = 44
    poll_timeout_seconds: float = 55
    delay_seconds: float = 0
    target_delay_min_seconds: float = 1
    target_delay_max_seconds: float = 3
    request_timeout_seconds: float = 66
    http_timeout_seconds: float = 77
    workers: int = 2
    limit_per_feed: int = 0
    download_images: bool = True
    fetch_transcript: bool = True
    fetch_comments: bool = False
    comments_per_target: int = 10
    comments_per_post: int = 20
    captcha_reload_rounds: int = 1


def seed(source: Source = Source.THREADS) -> dict:
    """Return a valid target for each source, including complete News metadata."""

    key = "UCabsTV34JwALXKGMqHpvUiA" if source == Source.YOUTUBE else "creator"
    config = {"publisher_id": "example.com", "feed_urls": ["https://example.com/rss"]} if source == Source.NEWS else None
    return {"kind": "SEED", "target_key": key, "display_name": "Example", "channel_config": config}


class CommandTests(unittest.TestCase):
    """Cover strict payloads, platform capability, immutable defaults, and identity."""

    def test_requires_explicit_targets_and_canonical_identity(self) -> None:
        """Reject the obsolete name-only/implicit-file contract and noncanonical IDs."""

        for payload in (
            {"command_id": str(uuid7())}, {"command_id": str(uuid7()), "targets": []},
            {"command_id": str(uuid7()), "targets": ["creator"]},
            {"command_id": str(uuid7()), "targets": [seed()], "unknown": True},
            {"command_id": str(uuid7()), "targets": [seed()], "options": None},
        ):
            with self.subTest(payload=payload), self.assertRaises(ValidationError):
                PollCommand.model_validate(payload)
        for identity in (str(uuid4()), str(uuid7()).upper(), "urn:uuid:"+str(uuid7()), str(uuid7()).replace("-", "")):
            with self.subTest(identity=identity), self.assertRaises(ValidationError):
                PollCommand(command_id=identity, targets=[seed()])

    def test_option_types_ranges_and_forbidden_settings(self) -> None:
        """Reject coercion, nonfinite values, zero limits/timeouts, and secret/process fields."""

        for options in (
            {"download_images": "false"}, {"fetch_transcript": 1},
            {"seed_item_limit": True}, {"worker_count": 1.5}, {"seed_item_limit": "10"},
            {"seed_item_limit": 0}, {"item_limit_per_feed": -1}, {"poll_timeout_seconds": 0},
            {"request_timeout_seconds": float("inf")}, {"seed_timeout_seconds": float("nan")},
            {"target_delay_seconds": -1}, {"headless": False}, {"api_key": "rejected"},
            {"session_dir": "/tmp"}, {"kafka_bootstrap_servers": "other"},
        ):
            with self.subTest(options=options), self.assertRaises(ValidationError):
                PollCommand(command_id=str(uuid7()), targets=[seed()], options=options)

    def test_defaults_and_all_approved_overrides_are_poll_local(self) -> None:
        """Map every approved public option to the correct dataclass field without leaks."""

        settings = Settings()
        for source, mapping in OPTION_FIELDS.items():
            command = PollCommand(command_id=str(uuid7()), targets=[seed(source)])
            effective = prepare_command(command, source, settings)
            local = command_settings(settings, effective, source)
            self.assertEqual(local, settings)
            for name, field in mapping.items():
                with self.subTest(source=source, option=name):
                    value = False if name in {'download_images', 'fetch_transcript', 'fetch_comments'} else 2 if name in {"target_delay_min_seconds", "captcha_reload_rounds"} else 15 if name in {'comments_per_target', 'comments_per_post'} else 99
                    override = command.model_copy(update={"options": command.options.model_validate({name: value})})
                    prepared = prepare_command(override, source, settings)
                    local = command_settings(settings, prepared, source)
                    self.assertEqual(getattr(local, field), value)
                    self.assertEqual(settings, Settings())
            replay = prepare_command(command.model_copy(update={"options": effective.options}), source, settings)
            self.assertEqual(effective, replay)
            with self.assertRaises(ValidationError):
                effective.options.seed_item_limit = 500

    def test_platform_restrictions_and_effective_delay_bounds(self) -> None:
        """Reject source-incompatible fields and ranges after merging environment defaults."""

        for source, options in (
            (Source.THREADS, {"worker_count": 1}), (Source.TIKTOK, {"target_delay_seconds": 0}),
            (Source.YOUTUBE, {"target_delay_min_seconds": 1}), (Source.NEWS, {"seed_item_limit": 1}),
            (Source.TIKTOK, {"target_delay_min_seconds": 4}), (Source.TIKTOK, {"target_delay_max_seconds": 0}),
        ):
            with self.subTest(source=source, options=options), self.assertRaises(ValueError):
                prepare_command(PollCommand(command_id=str(uuid7()), targets=[seed(source)], options=options), source, Settings())
        with self.assertRaises(ValueError):
            prepare_command(PollCommand(command_id=str(uuid7()), targets=[{"kind": "KEYWORD", "query": "news"}]), Source.NEWS, Settings())

    def test_normalization_and_duplicates(self) -> None:
        """Normalize handles and search phrases while preventing duplicate identities."""

        profile = {**seed(), "target_key": " @CREATOR ", "display_name": " Example "}
        command = prepare_command(PollCommand(command_id=str(uuid7()), targets=[profile, {"kind": "KEYWORD", "query": "  ĐẾN\tVIỆT NAM "}]), Source.THREADS, Settings())
        self.assertEqual(profile_targets(command), ({"creator": "Example"}, {"keyword:đến việt nam": "đến việt nam"}))
        with self.assertRaises(ValueError):
            prepare_command(PollCommand(command_id=str(uuid7()), targets=[profile, seed()]), Source.THREADS, Settings())
        with self.assertRaises(ValidationError):
            PollCommand(command_id=str(uuid7()), targets=[{"kind": "KEYWORD", "query": " BIGBANG "}, {"kind": "KEYWORD", "query": "bigbang"}])
        for query in (" ", "a"*201):
            with self.subTest(query=query), self.assertRaises(ValidationError):
                PollCommand(command_id=str(uuid7()), targets=[{"kind": "KEYWORD", "query": query}])

    def test_facebook_pages_and_delay_bounds(self) -> None:
        """Facebook seeds are lowercase Page names; keywords are allowed; delay bounds stay ordered."""

        page = {**seed(Source.FACEBOOK), "target_key": " @Kenh14.VN "}
        command = prepare_command(PollCommand(command_id=str(uuid7()), targets=[page, {"kind": "KEYWORD", "query": "Giá Vàng"}]),
                                  Source.FACEBOOK, Settings())
        self.assertEqual(profile_targets(command), ({"kenh14.vn": "Example"}, {"keyword:giá vàng": "giá vàng"}))
        self.assertEqual(command.options.target_delay_min_seconds, 1)
        group = {**page, "target_key": "Groups/Hong_Bien-HN"}
        command = prepare_command(PollCommand(command_id=str(uuid7()), targets=[group]), Source.FACEBOOK, Settings())
        self.assertEqual(profile_targets(command), ({"groups/hong_bien-hn": "Example"}, {}))
        for target in ({**page, "target_key": "under_score"}, {**page, "target_key": "https://facebook.com/x"},
                       {**page, "target_key": "groups/"}, {**page, "target_key": "groups/1/posts"},
                       {**page, "channel_config": {}}):
            with self.subTest(target=target), self.assertRaises(ValueError):
                prepare_command(PollCommand(command_id=str(uuid7()), targets=[target]), Source.FACEBOOK, Settings())
        with self.assertRaises(ValueError):
            prepare_command(PollCommand(command_id=str(uuid7()), targets=[page], options={"target_delay_min_seconds": 9}),
                            Source.FACEBOOK, Settings())
        with self.assertRaises(ValueError):
            prepare_command(PollCommand(command_id=str(uuid7()), targets=[page], options={"fetch_transcript": True}),
                            Source.FACEBOOK, Settings())

    def test_source_seed_validation(self) -> None:
        """Reject unsupported channel fields, malformed identities, and unsafe RSS shapes."""

        for source, target in (
            (Source.THREADS, {**seed(), "target_key": "bad/handle"}),
            (Source.TIKTOK, {**seed(), "channel_config": {}}),
            (Source.YOUTUBE, seed()),
            (Source.YOUTUBE, {**seed(Source.YOUTUBE), "channel_config": {"publisher_id": "no"}}),
            (Source.NEWS, seed()),
        ):
            with self.subTest(source=source, target=target), self.assertRaises(ValueError):
                prepare_command(PollCommand(command_id=str(uuid7()), targets=[target]), source, Settings())
        for config in (
            {}, {"publisher_id": "example"}, {"publisher_id": "example", "feed_urls": ["http://example.com/rss"]},
            {"publisher_id": "example", "rss_index_url": "https://user:password@example.com/rss"},
            {"publisher_id": "example", "feed_urls": ["https://example.com/rss", "https://example.com/rss"]},
            {"publisher_id": "example", "feed_urls": ["https://example.com/rss"], "group": None},
            {"publisher_id": "example", "feed_urls": ["https://example.com/rss"], "default_timezone": "Local"},
            {"publisher_id": "example", "feed_urls": ["https://example.com/rss"], "feed_path_prefixes": ["rss"]},
        ):
            with self.subTest(config=config), self.assertRaises(ValueError):
                prepare_command(PollCommand(command_id=str(uuid7()), targets=[{**seed(Source.NEWS), "channel_config": config}]), Source.NEWS, Settings())
