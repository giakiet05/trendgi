"""Persist small, resumable subtitle results independently of raw dataset files."""

from contextlib import AbstractContextManager
from contextlib import contextmanager
import fcntl
import json
from pathlib import Path
import sqlite3
from typing import Iterator

from scraper_shared.transcripts.validation import validate_transcript


@contextmanager
def output_lock(path: Path) -> Iterator[None]:
    """Lock one output directory across processes; concurrent jobs raise ValueError."""

    path.mkdir(parents=True, exist_ok=True)
    with (path / '.backfill.lock').open('a') as lock:
        try:
            fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError:
            raise ValueError('Another backfill job owns this output directory') from None
        try:
            yield
        finally:
            fcntl.flock(lock, fcntl.LOCK_UN)


class TranscriptCache(AbstractContextManager):
    """Store one outcome per source/video/configuration; never store signed track URLs."""

    def __init__(self, path: Path) -> None:
        """Open an existing/new SQLite cache and reject unknown versions with ValueError."""

        self.connection = sqlite3.connect(path)
        version = self.connection.execute('PRAGMA user_version').fetchone()[0]
        if version not in {0, 1}:
            self.connection.close()
            raise ValueError('Unsupported transcript cache version')
        self.connection.execute('CREATE TABLE IF NOT EXISTS transcripts ('
                                'source TEXT, external_id TEXT, scope TEXT, outcome TEXT NOT NULL, '
                                'PRIMARY KEY (source, external_id, scope))')
        self.connection.execute('PRAGMA user_version = 1')
        self.connection.commit()

    def get(self, source: str, identity: str, scope: str) -> dict | None:
        """Return a validated detached outcome or None when this configuration has no result."""

        row = self.connection.execute('SELECT outcome FROM transcripts WHERE source=? AND external_id=? AND scope=?',
                                      (source, identity, scope)).fetchone()
        if row is None:
            return None
        result = json.loads(row[0])
        validate_transcript(result)
        result.pop('segments', None)
        return result

    def put(self, source: str, identity: str, scope: str, outcome: dict) -> None:
        """Commit each completed attempt immediately so interruption does not require refetching it."""

        validate_transcript(outcome)
        result = {key: value for key, value in outcome.items() if key != 'segments'}
        self.connection.execute('INSERT INTO transcripts VALUES (?, ?, ?, ?) '
                                'ON CONFLICT(source, external_id, scope) DO UPDATE SET outcome=excluded.outcome',
                                (source, identity, scope, json.dumps(result, ensure_ascii=False, allow_nan=False)))
        self.connection.commit()

    def __exit__(self, exc_type, exc_value, traceback) -> None:
        """Close cache resources without suppressing errors or modifying input datasets."""

        self.connection.close()
