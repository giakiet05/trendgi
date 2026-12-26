"""Document encoders for the Processing stage, selected by `EMBEDDING_PROVIDER`.

Vectors from different identities live in different spaces and must never be mixed, so every
stored vector carries the identity key of the encoder that produced it.
"""

from __future__ import annotations

import hashlib
import io
import json
import logging
import threading
from collections.abc import Callable, Sequence
from dataclasses import asdict, dataclass
from typing import Any, Protocol

import numpy as np

from trend_processor.config import EmbeddingSettings

logger = logging.getLogger("trend_processor.processing.embedding")


@dataclass(frozen=True)
class EmbedderIdentity:
    """Everything that changes the produced vectors.

    The provider is recorded but not part of the key: the Modal GPU app runs the same
    sentence-transformers code in float32 as the local provider (max deviation 3e-7).

    Attributes:
        model: Hugging Face model ID.
        revision: Pinned model commit hash.
        prompt: Instruction prefix.
        max_seq_length: Token limit.
        normalize: Whether vectors are L2-normalized.
        dtype: Vector precision.
    """

    model: str
    revision: str
    prompt: str
    max_seq_length: int
    normalize: bool = True
    dtype: str = "float32"

    @property
    def label(self) -> str:
        """Return a readable model name for topics and clusters, e.g. `intfloat/multilingual-e5-large-instruct@274baa4`."""

        return f"{self.model}@{self.revision[:7]}"

    @property
    def key(self) -> str:
        """Return a short stable hash used in `document_embeddings` IDs and topic records."""

        payload = json.dumps(asdict(self), sort_keys=True, ensure_ascii=False).encode("utf-8")
        return hashlib.sha256(payload).hexdigest()[:16]


class Embedder(Protocol):
    """Encode texts into L2-normalized float32 vectors of one identity."""

    provider: str
    identity: EmbedderIdentity

    def encode(self, texts: Sequence[str]) -> np.ndarray:
        """Encode texts in order.

        Args:
            texts: Documents to encode.

        Returns:
            Array of shape `(len(texts), dimension)`, float32, L2-normalized.
        """


def identity_of(settings: EmbeddingSettings) -> EmbedderIdentity:
    """Build the encoder identity from settings without contacting any provider.

    Args:
        settings: Embedding settings.

    Returns:
        Identity whose key selects stored vectors.
    """

    return EmbedderIdentity(model=settings.model, revision=settings.revision, prompt=settings.prompt,
                            max_seq_length=settings.max_seq_length)


def is_modal_auth_error(error: Exception) -> bool:
    """Return whether an exception is Modal's AuthError (e.g. an expired cached input-plane JWT).

    Args:
        error: Exception raised during a remote Modal call.

    Returns:
        True when the failure indicates expired or rejected Modal authentication.
    """

    try:
        from modal.exception import AuthError
    except ImportError:
        AuthError = None
    return (AuthError is not None and isinstance(error, AuthError)) or (
        type(error).__name__ == "AuthError" and "jwt" in str(error).lower()
    )


def reset_modal_client() -> None:
    """Drop Modal's process-wide default client so a fresh input-plane JWT is fetched on the next call."""

    try:
        import modal
    except ImportError:
        return
    setter = getattr(modal.Client, "_set_env_client", None)
    if callable(setter):
        setter(None)


class ModalEmbedder:
    """Call the deployed Modal GPU app `trend-embed` (see packages/modal-apps/README.md)."""

    provider = "modal"

    def __init__(self, settings: EmbeddingSettings, lookup: Callable[[str, str], Any] | None = None) -> None:
        """Remember settings; the Modal class is looked up lazily on first use.

        Args:
            settings: Embedding settings.
            lookup: `(app, class) -> class` resolver; defaults to `modal.Cls.from_name` (tests inject a fake).
        """

        self._settings = settings
        self._lookup = lookup
        self._remote: Any = None
        # Batches are encoded from several threads; the handle must be built and checked once.
        self._lock = threading.Lock()
        self.identity = identity_of(settings)

    def _instance(self) -> Any:
        """Return the remote encoder and verify it loaded the pinned revision.

        Raises:
            RuntimeError: The app reports a different revision than the pinned one.
        """

        with self._lock:
            if self._remote is None:
                lookup = self._lookup
                if lookup is None:
                    import modal

                    lookup = modal.Cls.from_name
                parameters = {"model_id": self._settings.model, "revision": self._settings.revision,
                              "max_seq_length": self._settings.max_seq_length}
                if self._settings.trust_remote_code:
                    # Sent only when needed: an app deployed before this parameter existed rejects unknown ones.
                    parameters["trust_remote_code"] = True
                remote = lookup(self._settings.modal_app, "Embedder")(**parameters)
                info = remote.describe.remote()
                if info.get("resolved_revision") != self._settings.revision:
                    raise RuntimeError(f"Modal embedder loaded a different model revision than profile {self._settings.profile!r} pins")
                logger.info("modal embedder ready", extra={"model": self._settings.model, "device": info.get("device"),
                                                            "dimension": info.get("dimension")})
                self._remote = remote
            return self._remote

    def encode(self, texts: Sequence[str]) -> np.ndarray:
        """Encode one batch remotely.

        Args:
            texts: Documents to encode in one remote call; callers chunk large inputs.

        Returns:
            Float32 matrix of shape `(len(texts), dimension)`.

        Raises:
            RuntimeError: The remote result has an unexpected shape.
        """

        if not texts:
            return np.zeros((0, 0), dtype=np.float32)
        batch = list(texts)
        try:
            payload = self._instance().encode.remote(batch, self._settings.prompt, True, self._settings.batch_size)
        except Exception as error:
            if not is_modal_auth_error(error):
                raise
            # Modal's client can fall back to an expired input-plane JWT after a transient refresh failure;
            # clearing both the cached handle and default client forces a fresh auth token once.
            logger.warning("modal embedder auth expired; rehydrating remote handle",
                           extra={"model": self._settings.model, "error": str(error)})
            self._remote = None
            if self._lookup is None:
                reset_modal_client()
            payload = self._instance().encode.remote(batch, self._settings.prompt, True, self._settings.batch_size)
        vectors = np.load(io.BytesIO(payload), allow_pickle=False)
        if vectors.ndim != 2 or vectors.shape[0] != len(texts):
            raise RuntimeError(f"Modal embedder returned shape {vectors.shape} for {len(texts)} texts")
        return vectors.astype(np.float32, copy=False)


class LocalEmbedder:
    """Run sentence-transformers in process on CPU (optional `local-embedding` extra)."""

    provider = "local"

    def __init__(self, settings: EmbeddingSettings) -> None:
        """Remember settings; the model loads on first use.

        Args:
            settings: Embedding settings.
        """

        self._settings = settings
        self._model: Any = None
        self.identity = identity_of(settings)

    def encode(self, texts: Sequence[str]) -> np.ndarray:
        """Encode texts on CPU in float32.

        Args:
            texts: Documents to encode.

        Returns:
            Float32 matrix of shape `(len(texts), dimension)`.

        Raises:
            ImportError: The `local-embedding` extra is not installed.
        """

        if self._model is None:
            import torch
            from sentence_transformers import SentenceTransformer

            self._model = SentenceTransformer(self._settings.model, revision=self._settings.revision, device="cpu",
                                              trust_remote_code=self._settings.trust_remote_code,
                                              model_kwargs={"dtype": torch.float32})
            self._model.max_seq_length = self._settings.max_seq_length
        vectors = self._model.encode(list(texts), prompt=self._settings.prompt or None, batch_size=self._settings.batch_size,
                                     show_progress_bar=False, normalize_embeddings=True, convert_to_numpy=True)
        return vectors.astype(np.float32, copy=False)


def build_embedder(settings: EmbeddingSettings) -> Embedder:
    """Select the encoder named by `EMBEDDING_PROVIDER`.

    Args:
        settings: Embedding settings.

    Returns:
        Encoder instance; nothing is loaded or contacted yet.
    """

    return ModalEmbedder(settings) if settings.provider == "modal" else LocalEmbedder(settings)


def to_binary(vector: np.ndarray) -> bytes:
    """Serialize one float32 vector for MongoDB.

    Args:
        vector: One-dimensional vector.

    Returns:
        Little-endian float32 bytes.
    """

    return np.asarray(vector, dtype="<f4").tobytes()


def from_binary(data: bytes) -> np.ndarray:
    """Deserialize a vector written by `to_binary`.

    Args:
        data: Little-endian float32 bytes.

    Returns:
        Float32 vector.
    """

    return np.frombuffer(data, dtype="<f4").astype(np.float32)
