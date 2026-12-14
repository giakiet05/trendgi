"""OCR client: reads text in archived images through the shared Modal app `trend-ocr`."""

from __future__ import annotations

import hashlib
import json
import logging
from collections.abc import Callable, Sequence
from dataclasses import asdict, dataclass
from typing import Any, Protocol

from trend_processor.config import OcrSettings
from trend_processor.processing.embedding import is_modal_auth_error, reset_modal_client

logger = logging.getLogger("trend_processor.processing.ocr")


@dataclass(frozen=True)
class OcrIdentity:
    """Everything that changes OCR output; results of different identities are never mixed.

    Attributes:
        provider: OCR provider.
        model: Pinned engine tag (models and their revisions).
    """

    provider: str
    model: str

    @property
    def key(self) -> str:
        """Return a short stable hash of the identity."""

        return hashlib.sha256(json.dumps(asdict(self), sort_keys=True).encode("utf-8")).hexdigest()[:16]


def identity_of(settings: OcrSettings) -> OcrIdentity:
    """Build the OCR identity from settings without contacting the provider.

    Args:
        settings: OCR settings.

    Returns:
        Identity.
    """

    return OcrIdentity(settings.provider, settings.model)


class OcrEngine(Protocol):
    """Reads text in images; tests inject a fake."""

    identity: OcrIdentity

    def extract(self, images: Sequence[bytes]) -> list[dict]:
        """Read every image.

        Args:
            images: Raw image bytes.

        Returns:
            One `{status, text, regions, ...}` result per image, in order.
        """


def engine_tag(description: dict) -> str:
    """Return the engine tag of a `describe()` answer, comparable with `OCR_MODEL`.

    Args:
        description: Output of the app's `describe()`.

    Returns:
        Tag `ppocrv6-tiny-det+vietocr-<model>@<commit prefix>`.
    """

    vietocr = description["models"]["vietocr"]
    model, _, commit = vietocr.partition("@")
    return f"ppocrv6-tiny-det+vietocr-{model}@{commit[:7]}"


class ModalOcr:
    """Client of the deployed `trend-ocr` app; checks that the app runs the pinned engine."""

    def __init__(self, settings: OcrSettings, lookup: Callable[[str, str], Any] | None = None) -> None:
        """Remember settings; the remote class is resolved on first use.

        Args:
            settings: OCR settings.
            lookup: Replaces `modal.Cls.from_name`; tests inject a fake.
        """

        self._settings = settings
        self._lookup = lookup
        self._remote = None
        self.identity = identity_of(settings)

    def extract(self, images: Sequence[bytes]) -> list[dict]:
        """Read every image remotely.

        Args:
            images: Raw image bytes.

        Returns:
            One result per image, in order.

        Raises:
            RuntimeError: The app runs another engine than `OCR_MODEL`, or returned a wrong number of results.
        """

        if not images:
            return []
        batch = list(images)
        try:
            results = self._instance().extract.remote(batch)
        except Exception as error:
            if not is_modal_auth_error(error):
                raise
            logger.warning("modal ocr auth expired; rehydrating remote handle",
                           extra={"model": self._settings.model, "error": str(error)})
            self._remote = None
            if self._lookup is None:
                reset_modal_client()
            results = self._instance().extract.remote(batch)
        if len(results) != len(images):
            raise RuntimeError(f"OCR app returned {len(results)} results for {len(images)} images")
        return results

    def _instance(self) -> Any:
        """Resolve the remote class and verify its engine once."""

        if self._remote is None:
            lookup = self._lookup
            if lookup is None:
                import modal

                lookup = modal.Cls.from_name
            remote = lookup(self._settings.modal_app, "Ocr")()
            tag = engine_tag(remote.describe.remote())
            if tag != self._settings.model:
                raise RuntimeError(f"OCR app runs {tag}, but OCR_MODEL pins {self._settings.model}")
            self._remote = remote
        return self._remote


def build_ocr(settings: OcrSettings) -> OcrEngine:
    """Choose the OCR engine for the configured provider.

    Args:
        settings: OCR settings.

    Returns:
        Engine.

    Raises:
        ValueError: The provider is unknown.
    """

    if settings.provider == "modal":
        return ModalOcr(settings)
    raise ValueError(f"unknown OCR provider {settings.provider}")
