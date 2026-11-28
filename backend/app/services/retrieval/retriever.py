"""Query → ranked, filtered, citable chunks.

Steps:
1. Embed the query (no context header: queries are short natural language).
2. Over-fetch candidates from FAISS when a per-document cap is set, so the
   cap can be applied without running out of candidates.
3. Drop chunks below ``min_score``. The agent should rather say "not in the
   documents" than answer from weak evidence.
4. Apply ``max_per_document`` (diversity), then keep ``top_k``.
"""

from collections import Counter

from app.core.exceptions import ValidationFailedError
from app.schemas.retrieval import RetrievalConfig, RetrievedChunk
from app.services.retrieval.embeddings import Embedder
from app.services.retrieval.knowledge_base import KnowledgeBase

OVERFETCH_FACTOR = 4


class Retriever:
    def __init__(self, knowledge_base: KnowledgeBase, embedder: Embedder, config: RetrievalConfig) -> None:
        self.knowledge_base = knowledge_base
        self.embedder = embedder
        self.config = config

    def retrieve(self, query: str) -> list[RetrievedChunk]:
        query = query.strip()
        if not query:
            raise ValidationFailedError("The retrieval query must not be empty.")

        config = self.config
        fetch_k = config.top_k * OVERFETCH_FACTOR if config.max_per_document else config.top_k
        query_vector = self.embedder.embed([query])[0]
        candidates = self.knowledge_base.store.search(query_vector, fetch_k)

        per_document: Counter[str] = Counter()
        results: list[RetrievedChunk] = []
        for chunk, score in candidates:
            if score < config.min_score:
                break  # candidates are sorted best-first
            if config.max_per_document and per_document[chunk.document_id] >= config.max_per_document:
                continue
            per_document[chunk.document_id] += 1
            results.append(
                RetrievedChunk(
                    rank=len(results) + 1,
                    score=round(score, 4),
                    chunk_id=chunk.chunk_id,
                    document_id=chunk.document_id,
                    filename=chunk.filename,
                    location=chunk.location,
                    kind=chunk.kind,
                    page=chunk.page,
                    section=chunk.section,
                    row_start=chunk.row_start,
                    row_end=chunk.row_end,
                    text=chunk.text,
                )
            )
            if len(results) == config.top_k:
                break
        return results
