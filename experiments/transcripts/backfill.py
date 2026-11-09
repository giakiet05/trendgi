"""Backfill existing subtitle text into exported JSONL without recrawling source posts."""

import argparse
from contextlib import ExitStack
import json
import logging
import math
import os
import sqlite3
from pathlib import Path

from scraper_shared.logging import configure_logging
from backfill_pipeline import configuration_scope, run_backfill, scan_inputs


def main() -> int:
    """Validate CLI/env settings and run a resumable job; return 1 on execution/input failure."""

    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--input', type=Path, nargs='+', required=True, help='Raw JSONL exports; originals stay read-only')
    parser.add_argument('--output-dir', type=Path, required=True, help='New directory for derived files, cache and summary')
    parser.add_argument('--sources', nargs='+', choices=['tiktok', 'youtube'], default=['tiktok', 'youtube'])
    parser.add_argument('--max-videos', type=int, help='Maximum new unique video attempts in this invocation; 0 reuses cache only')
    parser.add_argument('--resume', action='store_true', help='Continue a matching output directory using committed cache')
    parser.add_argument('--retry-failed', action='store_true', help='Retry FAILED outcomes once per unique video in this invocation')
    parser.add_argument('--dry-run', action='store_true', help='Validate/count/hash inputs without network or writes')
    parser.add_argument('--tiktok-browser', action='store_true', help='Use the exclusively locked TikTok browser profile; visibility follows TIKTOK_HEADLESS')
    args = parser.parse_args()
    logging.basicConfig(level=logging.INFO, format='%(message)s')
    try:
        try:
            delay = float(os.getenv('TRANSCRIPT_BACKFILL_DELAY_SECONDS', '3'))
        except ValueError:
            raise ValueError('TRANSCRIPT_BACKFILL_DELAY_SECONDS must be numeric') from None
        if not math.isfinite(delay) or delay < 0:
            raise ValueError('TRANSCRIPT_BACKFILL_DELAY_SECONDS must be finite and nonnegative')
        if args.dry_run:
            print(json.dumps(scan_inputs(args.input, set(args.sources)), ensure_ascii=False, indent=2))
            return 0
        factories = {}
        for source in args.sources:
            configure_logging(source)
        if 'youtube' in args.sources:
            from youtube_scraper.transcripts import transcript_factory_from_environment
            factories['youtube'] = transcript_factory_from_environment
        if 'tiktok' in args.sources:
            from tiktok_scraper.transcripts import transcript_factory_from_environment
            factories['tiktok'] = transcript_factory_from_environment
        enrichers = {source: factory()() for source, factory in factories.items()}
        with ExitStack() as resources:
            transports = {}
            runtime = None
            if args.tiktok_browser:
                if 'tiktok' not in enrichers:
                    raise ValueError('--tiktok-browser requires tiktok in --sources')
                from backfill_browser import (BrowserDetailClient, browser_configuration, browser_transcript_settings,
                                              page_batch_size_from_environment)
                from tiktok_scraper.browser import PersistentBrowserRuntime
                from tiktok_scraper.config import load_settings

                browser_settings = load_settings()
                enricher = enrichers['tiktok']
                enricher.settings = browser_transcript_settings(enricher.settings, browser_settings)
                runtime = PersistentBrowserRuntime(browser_settings, logging.getLogger('scraper.tiktok'))
                resources.callback(runtime.close)
                enricher.client = BrowserDetailClient(runtime, enricher.client, browser_settings, enricher.settings,
                                                     page_batch_size=page_batch_size_from_environment())
                transports['tiktok'] = browser_configuration(browser_settings)

            def release_stopped_browser(source: str) -> None:
                """Release Chromium RAM/profile as soon as TikTok stops, while other sources continue."""

                if source == 'tiktok' and runtime is not None:
                    runtime.close()

            scopes = {source: configuration_scope(enricher, transport=transports.get(source))
                      for source, enricher in enrichers.items()}
            result = run_backfill(args.input, args.output_dir, enrichers, scopes, max_videos=args.max_videos,
                                  delay=delay, retry_failed=args.retry_failed, resume=args.resume,
                                  on_source_stopped=release_stopped_browser)
        print(json.dumps(result, ensure_ascii=False, indent=2))
        return 0
    except (OSError, ValueError, sqlite3.Error) as error:
        logging.error(json.dumps({'event': 'backfill_failed', 'error_type': type(error).__name__,
                                  'message': str(error) if isinstance(error, ValueError) else 'Dataset/cache IO failed'}))
        return 1
    except KeyboardInterrupt:
        logging.warning(json.dumps({'event': 'backfill_interrupted', 'message': 'Committed subtitle cache can be resumed'}))
        return 130


if __name__ == '__main__':
    raise SystemExit(main())
