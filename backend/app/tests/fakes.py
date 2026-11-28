"""Deterministic test doubles. Used ONLY by tests, never by the application.

``HashingEmbedder`` maps each lower-cased word to a fixed dimension via a
stable hash (a classic "feature hashing" bag-of-words). Texts that share
words get high cosine similarity, which is enough to test the indexing and
retrieval *plumbing* exactly and fast. Semantic quality is tested separately
against the real model in test_embedding_model.py.
"""

import hashlib
import re

import numpy as np

_WORD = re.compile(r"[a-z0-9]+")


class HashingEmbedder:
    model_name = "test/hashing-embedder"

    def __init__(self, dimension: int = 256) -> None:
        self._dimension = dimension
        self.calls = 0
        self.texts_embedded = 0

    @property
    def dimension(self) -> int:
        return self._dimension

    def embed(self, texts: list[str]) -> np.ndarray:
        self.calls += 1
        self.texts_embedded += len(texts)
        vectors = np.zeros((len(texts), self._dimension), dtype=np.float32)
        for row, text in enumerate(texts):
            for word in _WORD.findall(text.lower()):
                bucket = int(hashlib.md5(word.encode()).hexdigest(), 16) % self._dimension
                vectors[row, bucket] += 1.0
        norms = np.linalg.norm(vectors, axis=1, keepdims=True)
        return vectors / np.where(norms == 0, 1, norms)
