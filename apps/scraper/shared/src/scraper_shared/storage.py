"""Store immutable media through an injectable S3-compatible boundary."""

from __future__ import annotations

import os
import time
from contextlib import closing
from dataclasses import dataclass
from threading import local
from typing import Protocol

from scraper_shared.diagnostics import log_failure


class StorageError(RuntimeError):
    """Report an object-store failure without leaking SDK request credentials."""

    def __init__(self, message: str, *, retryable: bool = True) -> None:
        """Retain safe retry classification without retaining a signed SDK request."""

        super().__init__(message)
        self.retryable = retryable


class ObjectStore(Protocol):
    """Persist image bytes by hash and return whether a new object was uploaded."""

    bucket: str

    def put(self, key: str, data: bytes, mime_type: str, deadline: float) -> bool:
        """Return True for a new upload; raise StorageError on an unconfirmed write."""


@dataclass(frozen=True, slots=True)
class S3Settings:
    """Configure local or AWS storage without embedding deployment credentials."""

    bucket: str
    endpoint: str | None = None
    region: str = "us-east-1"
    addressing_style: str = "auto"

    @classmethod
    def from_environment(cls) -> S3Settings:
        """Read explicit storage settings; AWS credentials remain with the SDK chain."""

        bucket = os.getenv("MEDIA_S3_BUCKET", "").strip()
        style = os.getenv("MEDIA_S3_ADDRESSING_STYLE", "auto").strip()
        if not bucket or style not in {"auto", "path", "virtual"}:
            raise ValueError("Media storage requires a bucket and valid addressing style")
        return cls(bucket, os.getenv("MEDIA_S3_ENDPOINT", "").strip() or None,
                   os.getenv("MEDIA_S3_REGION", os.getenv("AWS_DEFAULT_REGION", "us-east-1")), style)


class S3ObjectStore:
    """Use Boto3 for S3 operations, allowing an injected session in offline tests."""

    def __init__(self, settings: S3Settings, *, session: object | None = None) -> None:
        """Bind settings; defer network access until prepare or put is called."""

        self._session = session
        self._thread_state = local()
        self._settings = settings
        self.bucket = settings.bucket

    def _client(self, deadline: float) -> object:
        """Build a bounded client without overriding the default AWS credential chain."""

        from botocore.config import Config

        remaining = deadline - time.monotonic()
        if remaining <= 0:
            raise StorageError("Media storage deadline expired")
        session = self._session
        if session is None:
            # Boto3 sessions contain mutable state and must stay within one worker.
            session = getattr(self._thread_state, "session", None)
            if session is None:
                import boto3
                session = boto3.session.Session()
                self._thread_state.session = session
        return session.client(
            "s3", endpoint_url=self._settings.endpoint, region_name=self._settings.region,
            config=Config(signature_version="s3v4", connect_timeout=min(5, remaining),
                          read_timeout=min(15, remaining), retries={"total_max_attempts": 1},
                          s3={"addressing_style": self._settings.addressing_style}),
        )

    def prepare(self) -> None:
        """Verify the deployment-provisioned private bucket or raise StorageError."""

        try:
            with closing(self._client(time.monotonic() + 20)) as client:
                client.head_bucket(Bucket=self.bucket)
        except Exception as failure:
            log_failure(failure, stage="media", error_code="MEDIA_BUCKET_UNAVAILABLE")
            raise StorageError("Media bucket is unavailable") from None

    def put(self, key: str, data: bytes, mime_type: str, deadline: float) -> bool:
        """Reuse an existing immutable object; propagate denied or failed operations."""

        from botocore.exceptions import ClientError

        try:
            with closing(self._client(deadline)) as client:
                try:
                    client.head_object(Bucket=self.bucket, Key=key)
                    return False
                except ClientError as error:
                    if error.response.get("Error", {}).get("Code") not in {"404", "NoSuchKey", "NotFound"}:
                        raise
                if time.monotonic() >= deadline:
                    raise StorageError("Media storage deadline expired")
                try:
                    client.put_object(Bucket=self.bucket, Key=key, Body=data, ContentType=mime_type,
                                      IfNoneMatch="*", Metadata={"sha256": key.rsplit("/", 1)[-1]})
                except ClientError as error:
                    if error.response.get("Error", {}).get("Code") in {"412", "PreconditionFailed"}:
                        return False
                    raise
                return True
        except ClientError as error:
            status = error.response.get("ResponseMetadata", {}).get("HTTPStatusCode", 0)
            code = error.response.get("Error", {}).get("Code", "")
            log_failure(error, stage="media", error_code="MEDIA_STORAGE_FAILED", http_status=status)
            raise StorageError("Media object could not be confirmed", retryable=status >= 500 or code in {"RequestTimeout", "SlowDown", "InternalError", "ConditionalRequestConflict", "409"}) from None
        except StorageError:
            raise
        except Exception as failure:
            log_failure(failure, stage="media", error_code="MEDIA_STORAGE_FAILED")
            raise StorageError("Media object could not be confirmed") from None
