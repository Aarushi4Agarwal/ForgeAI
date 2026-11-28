"""Knowledge bases: a persisted FAISS index over a set of documents.

A knowledge base is content-addressed. Its ID is a hash of:
  * each document's ID and SHA-256 (the exact bytes indexed),
  * the ChunkingConfig,
  * the embedding model name.
So identical inputs reuse the stored index, and *any* change (a re-uploaded
document, a new chunk size chosen by the optimizer, a different embedding
model) produces a new ID and a fresh index. An index can never silently be
stale relative to what it claims to contain.

    artifacts/indexes/{kb_id}/index.faiss | chunks.json | manifest.json
"""

import hashlib
import json
import shutil
import threading
import time
from dataclasses import dataclass
from pathlib import Path

from app.core.exceptions import NotFoundError, ValidationFailedError
from app.core.logging import get_logger
from app.models.base import utcnow
from app.models.document import Document
from app.models.enums import DocumentStatus
from app.schemas.ingestion import Chunk, ChunkingConfig
from app.schemas.retrieval import KnowledgeBaseDocument, KnowledgeBaseManifest
from app.services.ingestion.chunker import chunk_document
from app.services.ingestion.document_storage import DocumentStorage
from app.services.retrieval.embeddings import Embedder, embedding_text
from app.services.retrieval.vector_store import FaissVectorStore

logger = get_logger(__name__)
_build_lock = threading.Lock()


@dataclass(frozen=True)
class KnowledgeBase:
    manifest: KnowledgeBaseManifest
    store: FaissVectorStore

    @property
    def kb_id(self) -> str:
        return self.manifest.kb_id


def compute_kb_id(documents: list[Document], chunking: ChunkingConfig, embedding_model: str) -> str:
    fingerprint = {
        "documents": sorted([d.id, d.sha256] for d in documents),
        "chunking": chunking.model_dump(),
        "embedding_model": embedding_model,
    }
    digest = hashlib.sha256(json.dumps(fingerprint, sort_keys=True).encode()).hexdigest()
    return f"kb_{digest[:16]}"


class KnowledgeBaseService:
    def __init__(self, storage: DocumentStorage, indexes_dir: Path, embedder: Embedder) -> None:
        self.storage = storage
        self.indexes_dir = Path(indexes_dir)
        self.embedder = embedder

    def directory(self, kb_id: str) -> Path:
        if not kb_id.startswith("kb_") or not kb_id[3:].isalnum():
            raise ValidationFailedError(f"Invalid knowledge base id: {kb_id!r}")
        return self.indexes_dir / kb_id

    def load(self, kb_id: str) -> KnowledgeBase:
        directory = self.directory(kb_id)
        if not FaissVectorStore.exists(directory):
            raise NotFoundError(f"Knowledge base '{kb_id}' does not exist.")
        store, manifest = FaissVectorStore.load(directory)
        if manifest.embedding_model != self.embedder.model_name:
            raise ValidationFailedError(
                f"Knowledge base '{kb_id}' was built with '{manifest.embedding_model}', "
                f"but the configured embedding model is '{self.embedder.model_name}'. Rebuild it.",
            )
        return KnowledgeBase(manifest, store)

    def get_or_build(self, documents: list[Document], chunking: ChunkingConfig) -> tuple[KnowledgeBase, bool]:
        """Return (knowledge_base, reused) for these documents and chunking config."""
        if not documents:
            raise ValidationFailedError("Select at least one document to build a knowledge base.")
        unusable = [d.filename for d in documents if d.status != DocumentStatus.PROCESSED]
        if unusable:
            raise ValidationFailedError(
                "Only successfully processed documents can be indexed.", details={"documents": unusable}
            )

        kb_id = compute_kb_id(documents, chunking, self.embedder.model_name)
        with _build_lock:
            if FaissVectorStore.exists(self.directory(kb_id)):
                return self.load(kb_id), True
            return self._build(kb_id, documents, chunking), False

    def _build(self, kb_id: str, documents: list[Document], chunking: ChunkingConfig) -> KnowledgeBase:
        started = time.perf_counter()
        chunks: list[Chunk] = []
        kb_documents: list[KnowledgeBaseDocument] = []
        for document in sorted(documents, key=lambda d: d.id):
            extracted = self.storage.load_extraction(document.id)
            doc_chunks = chunk_document(document.id, document.filename, extracted, chunking)
            chunks.extend(doc_chunks)
            kb_documents.append(
                KnowledgeBaseDocument(
                    document_id=document.id, filename=document.filename,
                    sha256=document.sha256, chunk_count=len(doc_chunks),
                )
            )

        vectors = self.embedder.embed([embedding_text(c) for c in chunks])
        store = FaissVectorStore.build(chunks, vectors)
        manifest = KnowledgeBaseManifest(
            kb_id=kb_id,
            embedding_model=self.embedder.model_name,
            dimension=store.dimension,
            chunking=chunking,
            documents=kb_documents,
            chunk_count=len(chunks),
            created_at=utcnow(),
            build_seconds=round(time.perf_counter() - started, 3),
        )

        # Build in a temporary directory, then rename: readers never see a
        # half-written index.
        final_dir = self.directory(kb_id)
        tmp_dir = final_dir.with_name(f".{kb_id}.building")
        shutil.rmtree(tmp_dir, ignore_errors=True)
        store.save(tmp_dir, manifest)
        tmp_dir.replace(final_dir)

        logger.info(
            "Knowledge base built",
            extra={"context": {"kb_id": kb_id, "chunks": len(chunks), "seconds": manifest.build_seconds}},
        )
        return KnowledgeBase(manifest, store)
