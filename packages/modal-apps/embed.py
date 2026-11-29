"""Shared Modal GPU app that encodes documents with a sentence-transformers model.

Used by experiments/bertopic now and intended for the processor later. Deploy once; it scales to zero when idle:
    uvx --from modal==1.6.4 modal deploy packages/modal-apps/embed.py

Callers do not import this file. They look the class up by name:
    modal.Cls.from_name("trend-embed", "Embedder")(model_id=..., revision=..., max_seq_length=...)
Payloads use only primitive types and .npy bytes, so callers may run a different Python version.
"""

import io
import logging

import modal

APP_NAME = "trend-embed"
CACHE_DIR = "/cache"

app = modal.App(APP_NAME)
# Pinned to the versions used by experiments/bertopic so GPU and CPU runs share model code.
image = (
    modal.Image.debian_slim(python_version="3.12")
    .uv_pip_install("torch==2.15.0", "sentence-transformers==6.2.0", "transformers==5.22.1", "numpy")
    .env({"HF_HOME": f"{CACHE_DIR}/huggingface"})
)
weights = modal.Volume.from_name("trend-hf-cache", create_if_missing=True)
logger = logging.getLogger("trend_embed")


# Fallback list: Modal schedules the first type with capacity; L4 is often unavailable on demand.
@app.cls(gpu=["L4", "A10", "T4"], image=image, volumes={CACHE_DIR: weights}, scaledown_window=120, timeout=3600)
class Embedder:
    """One loaded encoder per (model_id, revision, max_seq_length, trust_remote_code) parameter set.

    Attributes:
        model_id: Hugging Face model ID.
        revision: Requested revision; empty string means the default branch.
        max_seq_length: Token limit override; 0 keeps the model default.
        trust_remote_code: Allow models that ship custom modelling code (e.g. gte-multilingual).
    """

    model_id: str = modal.parameter()
    revision: str = modal.parameter(default="")
    max_seq_length: int = modal.parameter(default=0)
    trust_remote_code: bool = modal.parameter(default=False)

    @modal.enter()
    def load(self) -> None:
        """Load the model in float32 on GPU and persist downloaded weights to the volume.

        Raises:
            OSError: If the model or revision cannot be downloaded.
        """
        import torch
        from sentence_transformers import SentenceTransformer

        logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s %(message)s")
        # float32 matches the local runs; some checkpoints default to float16.
        self.model = SentenceTransformer(self.model_id, revision=self.revision or None, device="cuda",
                                         trust_remote_code=self.trust_remote_code,
                                         model_kwargs={"dtype": torch.float32})
        if self.max_seq_length:
            self.model.max_seq_length = self.max_seq_length
        weights.commit()
        logger.info("model loaded model_id=%s revision=%s max_seq_length=%d",
                    self.model_id, self.revision or "default", self.model.max_seq_length)

    @modal.method()
    def describe(self) -> dict:
        """Report the loaded model identity used for the notebook's embedding cache key.

        Returns:
            Resolved commit hash, effective token limit, embedding dimension and library versions.

        Raises:
            RuntimeError: If the snapshot commit hash cannot be determined.
        """
        import importlib.metadata

        # Callers should pin a commit hash as `revision`; the container then echoes it instead of
        # inspecting the HF cache, which proved unreliable inside Modal containers.
        resolved = self.revision or getattr(self.model[0].auto_model.config, "_commit_hash", None)
        if not resolved:
            raise RuntimeError(f"Cannot resolve snapshot revision for {self.model_id}")
        return {
            "resolved_revision": resolved,
            "max_sequence_length": self.model.max_seq_length,
            "dimension": self.model.get_sentence_embedding_dimension(),
            "sentence_transformers": importlib.metadata.version("sentence-transformers"),
            "transformers": importlib.metadata.version("transformers"),
            "torch": importlib.metadata.version("torch"),
            "device": str(self.model.device),
        }

    @modal.method()
    def encode(self, docs: list[str], prompt: str, normalize: bool, batch_size: int) -> bytes:
        """Encode documents and return the float32 matrix serialized as .npy bytes.

        Args:
            docs: Documents in embedding order.
            prompt: Instruction prefix; empty string for none.
            normalize: Whether to L2-normalize embeddings.
            batch_size: Encoder batch size on GPU.

        Returns:
            ``numpy.save`` bytes of shape (len(docs), dimension).
        """
        import numpy as np

        vectors = self.model.encode(docs, prompt=prompt or None, batch_size=batch_size, show_progress_bar=False,
                                    normalize_embeddings=normalize, convert_to_numpy=True, precision="float32")
        buffer = io.BytesIO()
        np.save(buffer, vectors.astype(np.float32, copy=False), allow_pickle=False)
        logger.info("encoded documents=%d", len(docs))
        return buffer.getvalue()
