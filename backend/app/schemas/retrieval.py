"""Retrieval contracts: configuration, knowledge-base manifest and results."""

from __future__ import annotations

from datetime import datetime

from pydantic import BaseModel, Field

from app.schemas.ingestion import ChunkingConfig, SegmentKind


class RetrievalConfig(BaseModel):
    """Per-agent retrieval parameters (targets for the optimizer on retrieval misses)."""

    top_k: int = Field(5, ge=1, le=20, description="Maximum chunks returned per query.")
    min_score: float = Field(0.2, ge=0.0, le=1.0, description="Cosine similarity floor; weaker chunks are dropped.")
    max_per_document: int | None = Field(
        None, ge=1, le=20, description="Diversity cap per document; helps multi-document questions."
    )


class KnowledgeBaseDocument(BaseModel):
    document_id: str
    filename: str
    sha256: str
    chunk_count: int


class KnowledgeBaseManifest(BaseModel):
    """Everything needed to verify a persisted index is still valid and reproducible."""

    kb_id: str
    embedding_model: str
    dimension: int
    chunking: ChunkingConfig
    documents: list[KnowledgeBaseDocument]
    chunk_count: int
    created_at: datetime
    build_seconds: float


class RetrievedChunk(BaseModel):
    rank: int
    score: float
    chunk_id: str
    document_id: str
    filename: str
    location: str
    kind: SegmentKind
    page: int | None
    section: str | None
    row_start: int | None
    row_end: int | None
    text: str


class SearchRequest(BaseModel):
    document_ids: list[str] = Field(min_length=1, max_length=50)
    query: str = Field(min_length=1, max_length=2000)
    retrieval: RetrievalConfig = Field(default_factory=RetrievalConfig)


class SearchResponse(BaseModel):
    kb_id: str
    query: str
    retrieval: RetrievalConfig
    index_reused: bool
    elapsed_ms: int
    results: list[RetrievedChunk]
