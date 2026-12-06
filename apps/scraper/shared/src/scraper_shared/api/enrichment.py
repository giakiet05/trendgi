"""Load startup collection defaults and validate optional per-command image storage."""

import os
from dataclasses import replace
from typing import Callable

from trend_contracts import Source

from scraper_shared.transcripts.enrichment import TranscriptEnricher


def collection_defaults(source: Source) -> dict[str, bool]:
    """Read safe enable flags; invalid environment booleans raise ValueError naming only the setting."""

    names = {'download_images': ('MEDIA_ARCHIVE_ENABLED', False)}
    if source in {Source.TIKTOK, Source.YOUTUBE}:
        names['fetch_transcript'] = (source.upper() + '_TRANSCRIPT_ENABLED', True)
    if source == Source.YOUTUBE:
        names['fetch_comments'] = (source.upper() + '_COMMENTS_ENABLED', False)
    values = {}
    for field, (name, default) in names.items():
        raw = os.getenv(name, str(default)).strip().lower()
        if raw not in {'true', 'false'}:
            raise ValueError(name + ' must be true or false')
        values[field] = raw == 'true'
    return values


def validate_image_storage(command, archiver) -> None:
    """Reject enabled image downloads before queue acceptance when object storage is not configured."""

    if command.options.download_images and archiver is None:
        raise ValueError('Image downloads require configured object storage')


def poll_transcripts(factory: Callable[[], TranscriptEnricher] | None, *, enabled: bool | None) -> TranscriptEnricher | None:
    """Create fresh per-poll subtitle state; explicit enable overrides startup policy without mutation."""

    if factory is None or enabled is False:
        return None
    enricher = factory()
    if enabled is not None:
        enricher.settings = replace(enricher.settings, enabled=enabled)
    return enricher
