"""Text embeddings.

``Embedder`` is a small protocol so retrieval code does not depend on a
specific library. The production implementation wraps sentence-transformers
(default ``all-MiniLM-L6-v2``: 384 dimensions, fast on CPU). Vectors are
L2-normalised, so inner product == cosine similarity.
"""

import os
import threading
from functools import lru_cache
from typing import Protocol

import numpy as np

from app.core.logging import get_logger
from app.schemas.ingestion import Chunk

# Keep the Hugging Face client quiet and private.
os.environ.setdefault("HF_HUB_DISABLE_TELEMETRY", "1")
os.environ.setdefault("HF_HUB_DISABLE_SYMLINKS_WARNING", "1")

logger = get_logger(__name__)


class Embedder(Protocol):
    model_name: str

    @property
    def dimension(self) -> int: ...

    def embed(self, texts: list[str]) -> np.ndarray:
        """Return a float32 array of shape (len(texts), dimension), L2-normalised."""
        ...


def embedding_text(chunk: Chunk) -> str:
    """Text actually embedded for a chunk: a short context header + the chunk.

    The header (file name and section/location) lets a query like
    "sick leave policy" match a chunk whose body never repeats the heading.
    """
    context = chunk.section or chunk.location
    return f"{chunk.filename} | {context}\n{chunk.text}"


class SentenceTransformerEmbedder:
    """Lazy-loading wrapper: the model loads on first use, not at import/startup."""

    def __init__(self, model_name: str, *, device: str = "cpu", batch_size: int = 32) -> None:
        self.model_name = model_name
        self.device = device
        self.batch_size = batch_size
        self._model = None
        self._lock = threading.Lock()

    def _load(self):  # type: ignore[no-untyped-def]
        if self._model is None:
            with self._lock:
                if self._model is None:
                    from sentence_transformers import SentenceTransformer  # heavy import (torch)

                    # If cached, never touch the network (works offline, no startup latency).
                    cached = is_model_cached(self.model_name)
                    logger.info(
                        "Loading embedding model",
                        extra={"context": {"model": self.model_name, "local_files_only": cached}},
                    )
                    self._model = SentenceTransformer(self.model_name, device=self.device, local_files_only=cached)
        return self._model

    @property
    def dimension(self) -> int:
        return int(self._load().get_sentence_embedding_dimension())

    def embed(self, texts: list[str]) -> np.ndarray:
        model = self._load()
        if not texts:
            return np.zeros((0, self.dimension), dtype=np.float32)
        with self._lock:  # one encode at a time; torch already uses all cores
            vectors = model.encode(
                texts,
                batch_size=self.batch_size,
                normalize_embeddings=True,
                convert_to_numpy=True,
                show_progress_bar=False,
            )
        return np.asarray(vectors, dtype=np.float32)


@lru_cache(maxsize=4)
def get_sentence_transformer(model_name: str, device: str = "cpu", batch_size: int = 32) -> SentenceTransformerEmbedder:
    """Process-wide embedder per model (loading a model costs seconds)."""
    return SentenceTransformerEmbedder(model_name, device=device, batch_size=batch_size)


def is_model_cached(model_name: str) -> bool:
    """True if the model is already in the local Hugging Face cache (no network)."""
    try:
        from huggingface_hub import try_to_load_from_cache
    except ImportError:
        return False
    if os.path.isdir(model_name):  # a local path counts as available
        return True
    result = try_to_load_from_cache(repo_id=model_name, filename="config.json")
    return isinstance(result, str)
