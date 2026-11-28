"""FAISS vector store with a persisted manifest.

We use ``IndexFlatIP`` (exact inner-product search) over L2-normalised
vectors, i.e. exact cosine similarity. Knowledge bases here are hundreds to a
few thousand chunks, where exact search takes well under a millisecond, so
approximate indexes (IVF/HNSW) would add tuning and recall loss for no gain.

Index bytes are written with ``faiss.serialize_index`` + Python file I/O
rather than ``faiss.write_index`` because the C++ writer cannot open
non-ASCII Windows paths (e.g. user names with accents).
"""

import json
from pathlib import Path

import faiss
import numpy as np

from app.core.exceptions import ValidationFailedError
from app.schemas.ingestion import Chunk
from app.schemas.retrieval import KnowledgeBaseManifest

INDEX_FILE = "index.faiss"
CHUNKS_FILE = "chunks.json"
MANIFEST_FILE = "manifest.json"


class FaissVectorStore:
    def __init__(self, index: faiss.Index, chunks: list[Chunk]) -> None:
        if index.ntotal != len(chunks):
            raise ValidationFailedError(
                f"Index/chunk mismatch: {index.ntotal} vectors but {len(chunks)} chunks."
            )
        self.index = index
        self.chunks = chunks

    @classmethod
    def build(cls, chunks: list[Chunk], vectors: np.ndarray) -> "FaissVectorStore":
        if not chunks:
            raise ValidationFailedError("Cannot build a vector index with no chunks.")
        if vectors.ndim != 2 or vectors.shape[0] != len(chunks):
            raise ValidationFailedError(f"Expected {len(chunks)} vectors, got shape {vectors.shape}.")
        index = faiss.IndexFlatIP(vectors.shape[1])
        index.add(np.ascontiguousarray(vectors, dtype=np.float32))
        return cls(index, chunks)

    @property
    def dimension(self) -> int:
        return int(self.index.d)

    def search(self, query_vector: np.ndarray, k: int) -> list[tuple[Chunk, float]]:
        """Nearest chunks by cosine similarity, best first."""
        k = min(k, len(self.chunks))
        query = np.ascontiguousarray(query_vector.reshape(1, -1), dtype=np.float32)
        scores, ids = self.index.search(query, k)
        return [(self.chunks[i], float(s)) for s, i in zip(scores[0], ids[0]) if i != -1]

    # --- persistence ------------------------------------------------------

    def save(self, directory: Path, manifest: KnowledgeBaseManifest) -> None:
        directory.mkdir(parents=True, exist_ok=True)
        (directory / INDEX_FILE).write_bytes(faiss.serialize_index(self.index).tobytes())
        (directory / CHUNKS_FILE).write_text(
            json.dumps([c.model_dump(mode="json") for c in self.chunks], ensure_ascii=False), encoding="utf-8"
        )
        # Manifest is written last: its presence marks a complete index.
        (directory / MANIFEST_FILE).write_text(manifest.model_dump_json(indent=2), encoding="utf-8")

    @classmethod
    def load(cls, directory: Path) -> tuple["FaissVectorStore", KnowledgeBaseManifest]:
        manifest = KnowledgeBaseManifest.model_validate_json((directory / MANIFEST_FILE).read_text(encoding="utf-8"))
        raw = np.frombuffer((directory / INDEX_FILE).read_bytes(), dtype=np.uint8)
        index = faiss.deserialize_index(raw)
        chunks = [Chunk.model_validate(c) for c in json.loads((directory / CHUNKS_FILE).read_text(encoding="utf-8"))]
        store = cls(index, chunks)
        if store.dimension != manifest.dimension:
            raise ValidationFailedError("Persisted index dimension does not match its manifest.")
        return store, manifest

    @staticmethod
    def exists(directory: Path) -> bool:
        return all((directory / name).is_file() for name in (MANIFEST_FILE, INDEX_FILE, CHUNKS_FILE))
