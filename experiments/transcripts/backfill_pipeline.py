"""Enrich exported raw JSONL while preserving every original observation and its order."""

from collections import Counter
from dataclasses import asdict
import hashlib
import json
import logging
import math
from pathlib import Path
import time
from typing import Callable, Iterator

from scraper_shared.transcripts.enrichment import TranscriptEnricher
from scraper_shared.validation import validate_raw_post
from backfill_store import TranscriptCache, output_lock

LOGGER = logging.getLogger('transcript_backfill')


def records(path: Path) -> Iterator[tuple[bytes, dict]]:
    """Stream validated raw records and exact input bytes; malformed rows raise safe ValueError."""

    with path.open('rb') as stream:
        for number, raw in enumerate(stream, 1):
            try:
                event = json.loads(raw)
                validate_raw_post(event)
            except (ValueError, TypeError, KeyError, AttributeError):
                raise ValueError(f'Invalid raw event at {path.name}:{number}') from None
            yield raw, event


def scan_inputs(paths: list[Path], sources: set[str]) -> dict:
    """Hash/count input snapshots and unique eligible videos without network or file writes."""

    files, counts, unique, existing = [], Counter(), set(), set()
    for path in paths:
        digest, count = hashlib.sha256(), 0
        for raw, event in records(path):
            digest.update(raw)
            count += 1
            counts[event['source']] += 1
            if event['source'] in sources and event['content_type'] == 'video':
                identity = (event['source'], event['external_id'])
                unique.add(identity)
                result = event['content'].get('transcript')
                if result and result['status'] not in {'FAILED', 'SKIPPED'}:
                    existing.add(identity)
        files.append({'path': str(path.resolve()), 'name': path.name, 'sha256': digest.hexdigest(), 'records': count})
    return {'files': files, 'rows': sum(counts.values()), 'by_source': dict(counts),
            'unique_videos': len(unique), 'already_observed_unique': len(existing),
            'unique_videos_by_source': dict(Counter(source for source, _ in unique)),
            'sources': sorted(sources)}


def configuration_scope(enricher: TranscriptEnricher, *, transport: dict | None = None) -> str:
    """Fingerprint text-pipeline settings so incompatible cache results are never silently reused."""

    payload = {'version': 'text-only-v1', 'settings': asdict(enricher.settings), 'provider': asdict(enricher.provider)}
    if transport is not None:
        payload['transport'] = transport
    return hashlib.sha256(json.dumps(payload, sort_keys=True).encode()).hexdigest()


def eligible(event: dict, sources: set[str]) -> bool:
    """Select video observations of explicitly requested sources only."""

    return event['source'] in sources and event['content_type'] == 'video'


def usable_existing(event: dict, retry_failed: bool) -> dict | None:
    """Preserve observed outcomes; skipped work and explicitly retried failures remain eligible."""

    result = event['content'].get('transcript')
    if result is None or result['status'] == 'SKIPPED' or (retry_failed and result['status'] == 'FAILED'):
        return None
    return {key: value for key, value in result.items() if key != 'segments'}


def run_backfill(paths: list[Path], output: Path, enrichers: dict[str, TranscriptEnricher], scopes: dict[str, str],
                 *, max_videos: int | None = None, delay: float = 3, retry_failed: bool = False,
                 resume: bool = False, sleep=time.sleep,
                 on_source_stopped: Callable[[str], None] | None = None) -> dict:
    """Cache unique subtitle attempts, then atomically write derived JSONL; originals/Kafka are untouched."""

    if not paths or len({path.name for path in paths}) != len(paths):
        raise ValueError('Inputs must have distinct filenames')
    if max_videos is not None and max_videos < 0:
        raise ValueError('max_videos must be nonnegative')
    if not math.isfinite(delay) or delay < 0:
        raise ValueError('delay must be finite and nonnegative')
    if any(path.resolve() == (output / path.name).resolve() for path in paths):
        raise ValueError('Output must not overwrite an input dataset')
    snapshot = scan_inputs(paths, set(enrichers))
    with output_lock(output):
        return execute(paths, output, enrichers, scopes, snapshot, max_videos, delay, retry_failed, resume, sleep,
                       on_source_stopped)


def execute(paths: list[Path], output: Path, enrichers: dict[str, TranscriptEnricher], scopes: dict[str, str],
            snapshot: dict, max_videos: int | None, delay: float, retry_failed: bool, resume: bool, sleep,
            on_source_stopped: Callable[[str], None] | None) -> dict:
    """Run one directory-locked job, committing each unique outcome before materialization."""

    state = {'inputs': snapshot, 'scopes': scopes}
    manifest = output / 'manifest.json'
    if manifest.exists():
        if not resume or json.loads(manifest.read_text()) != state:
            raise ValueError('Output already exists or input/configuration changed; use a new output directory')
    elif any(path.name != '.backfill.lock' for path in output.iterdir()):
        raise ValueError('Output directory must be empty for a new run')
    output.mkdir(parents=True, exist_ok=True)
    if not manifest.exists():
        manifest.write_text(json.dumps(state, indent=2), encoding='utf-8')
    attempted, seen, stopped, attempt_counts = 0, set(), {}, Counter()
    with TranscriptCache(output / 'cache.sqlite3') as cache:
        # Reuse successful transcripts from any observation before fetching duplicate identities.
        for path in paths:
            for _, event in records(path):
                if not eligible(event, set(enrichers)):
                    continue
                existing = usable_existing(event, retry_failed)
                if existing is not None:
                    source, identity = event['source'], event['external_id']
                    previous = cache.get(source, identity, scopes[source])
                    if previous is None or (existing['status'] == 'SUCCESS' and previous['status'] != 'SUCCESS'):
                        cache.put(source, identity, scopes[source], existing)
        for path in paths:
            for _, original in records(path):
                if not eligible(original, set(enrichers)):
                    continue
                source, identity = original['source'], original['external_id']
                key = (source, identity)
                if key in seen:
                    continue
                seen.add(key)
                cached = cache.get(source, identity, scopes[source])
                if cached and (not retry_failed or cached['status'] != 'FAILED'):
                    continue
                if source in stopped or (max_videos is not None and attempted >= max_videos):
                    continue
                if attempted and delay:
                    sleep(delay)
                event = {**original, 'content': {key: value for key, value in original['content'].items() if key != 'transcript'}}
                enricher = enrichers[source]
                enricher.enrich(event, {}, time.monotonic() + enricher.settings.timeout_seconds
                                + enricher.settings.deadline_reserve_seconds + 1)
                result = event['content']['transcript']
                if result['status'] == 'SKIPPED':
                    stopped[source] = result['error_code']
                    LOGGER.warning(json.dumps({'event': 'source_stopped', 'source': source,
                                               'error_code': result['error_code'], 'attempted': attempted}))
                    if on_source_stopped is not None:
                        on_source_stopped(source)
                    continue
                cache.put(source, identity, scopes[source], result)
                attempted += 1
                attempt_counts[source + ':' + result['status']] += 1
                LOGGER.info(json.dumps({'event': 'subtitle_attempt', 'source': source, 'external_id': identity,
                                        'status': result['status'], 'error_code': result['error_code'],
                                        'attempted': attempted}))
        result = materialize(paths, output, snapshot, cache, scopes, retry_failed, resume)
    result.update(attempted_this_run=attempted, attempts_by_source_status=dict(attempt_counts), stopped_sources=stopped)
    (output / 'summary.json').write_text(json.dumps(result, ensure_ascii=False, indent=2), encoding='utf-8')
    return result


def materialize(paths: list[Path], output: Path, snapshot: dict, cache: TranscriptCache,
                scopes: dict[str, str], retry_failed: bool, resume: bool) -> dict:
    """Merge cached results into full JSONL snapshots, checking input hashes before replacing derived files."""

    statuses, unique, files = Counter(), {}, []
    for path, expected in zip(paths, snapshot['files'], strict=True):
        target, partial = output / path.name, output / (path.name + '.partial')
        if (target.exists() or partial.exists()) and not resume:
            raise ValueError('Derived output exists; explicitly resume or choose a new directory')
        digest, count = hashlib.sha256(), 0
        with partial.open('wb') as stream:
            for raw, original in records(path):
                digest.update(raw)
                event = original
                if eligible(event, set(scopes)):
                    source, identity = event['source'], event['external_id']
                    result = cache.get(source, identity, scopes[source]) or usable_existing(event, retry_failed)
                    if result is not None:
                        event = {**event, 'content': {**event['content'], 'transcript': result}}
                        validate_raw_post(event)
                        raw = (json.dumps(event, ensure_ascii=False, separators=(',', ':'), allow_nan=False) + '\n').encode()
                    status = result['status'] if result is not None else 'NOT_ATTEMPTED'
                    statuses[source + ':' + status] += 1
                    unique[(source, identity)] = status
                stream.write(raw)
                count += 1
        if digest.hexdigest() != expected['sha256'] or count != expected['records']:
            raise ValueError('Input dataset changed during backfill; derived partial output was not finalized')
        partial.replace(target)
        files.append({'file': str(target), 'records': count, 'bytes': target.stat().st_size})
    pending = sum(status in {'NOT_ATTEMPTED', 'SKIPPED'} for status in unique.values())
    failed = sum(status == 'FAILED' for status in unique.values())
    return {'status': 'COMPLETE' if not pending and not failed else 'PARTIAL', 'files': files,
            'rows': sum(file['records'] for file in files), 'outcomes_by_source_status': dict(statuses),
            'unique_videos': len(unique), 'pending_unique': pending, 'failed_unique': failed,
            'kafka_modified': False, 'originals_modified': False}
