"""Read archived images from MinIO (S3 API) with a read-only key."""

from __future__ import annotations

from contextlib import closing
from typing import Protocol

from trend_processor.config import MediaSettings

MAX_IMAGE_BYTES = 10 * 1024 * 1024


class ImageNotReadable(RuntimeError):
    """An archived image is missing, too large or could not be read."""


class MediaReader(Protocol):
    """Reads one archived object; tests inject a fake."""

    def read(self, bucket: str, key: str) -> bytes:
        """Return the object bytes.

        Args:
            bucket: Bucket name.
            key: Object key, e.g. `images/sha256/<hash>`.

        Returns:
            Object bytes.

        Raises:
            ImageNotReadable: The object cannot be read or exceeds the size limit.
        """


class S3MediaReader:
    """boto3 client for MinIO, created lazily so importing the processor needs no S3 access."""

    def __init__(self, settings: MediaSettings) -> None:
        """Remember the connection settings.

        Args:
            settings: Endpoint, bucket and read-only credentials.
        """

        self._settings = settings
        self._client = None

    def read(self, bucket: str, key: str) -> bytes:
        """Return the object bytes, refusing objects over 10 MiB.

        Args:
            bucket: Bucket name.
            key: Object key.

        Returns:
            Object bytes.

        Raises:
            ImageNotReadable: The object is missing, too large or the request failed.
        """

        from botocore.exceptions import BotoCoreError, ClientError

        try:
            response = self._s3().get_object(Bucket=bucket, Key=key)
            if int(response.get("ContentLength") or 0) > MAX_IMAGE_BYTES:
                raise ImageNotReadable(f"image {key} exceeds {MAX_IMAGE_BYTES} bytes")
            with closing(response["Body"]) as stream:
                content = stream.read(MAX_IMAGE_BYTES + 1)
        except (BotoCoreError, ClientError) as error:
            raise ImageNotReadable(f"image {key} could not be read: {type(error).__name__}") from error
        if len(content) > MAX_IMAGE_BYTES:
            raise ImageNotReadable(f"image {key} exceeds {MAX_IMAGE_BYTES} bytes")
        return content

    def _s3(self):
        """Create the S3 client on first use."""

        if self._client is None:
            import boto3
            from botocore.config import Config

            self._client = boto3.client(
                "s3", endpoint_url=self._settings.endpoint, region_name=self._settings.region,
                aws_access_key_id=self._settings.access_key, aws_secret_access_key=self._settings.secret_key,
                config=Config(signature_version="s3v4", connect_timeout=5, read_timeout=30, retries={"total_max_attempts": 3},
                              s3={"addressing_style": self._settings.addressing_style}),
            )
        return self._client
