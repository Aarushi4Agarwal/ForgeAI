from __future__ import annotations

from datetime import datetime
from typing import Any

from pydantic import BaseModel, computed_field

from app.models.document import Document
from app.models.enums import DocumentStatus, DocumentType
from app.schemas.ingestion import Chunk, ChunkingConfig, SegmentKind


class DocumentRead(BaseModel):
    id: str
    run_ids: list[str]  # factory runs that used this document
    filename: str
    file_type: DocumentType
    content_type: str | None
    size_bytes: int
    sha256: str
    status: DocumentStatus
    char_count: int | None
    chunk_count: int | None
    extraction_meta: dict[str, Any]
    error_message: str | None
    created_at: datetime
    processed_at: datetime | None

    @classmethod
    def from_model(cls, document: Document) -> DocumentRead:
        return cls.model_validate({**{c: getattr(document, c) for c in _COLUMNS}, "run_ids": [r.id for r in document.runs]})


_COLUMNS = (
    "id", "filename", "file_type", "content_type", "size_bytes", "sha256", "status", "char_count",
    "chunk_count", "extraction_meta", "error_message", "created_at", "processed_at",
)


class DocumentDetail(DocumentRead):
    preview: str
    preview_truncated: bool


class DocumentList(BaseModel):
    items: list[DocumentRead]


class ChunkRead(BaseModel):
    chunk_id: str
    index: int
    text: str
    kind: SegmentKind
    page: int | None
    section: str | None
    row_start: int | None
    row_end: int | None
    location: str

    @computed_field  # type: ignore[prop-decorator]
    @property
    def char_count(self) -> int:
        return len(self.text)

    @classmethod
    def from_chunk(cls, chunk: Chunk) -> ChunkRead:
        return cls(**chunk.model_dump(exclude={"document_id", "filename"}), location=chunk.location)


class DocumentChunks(BaseModel):
    document_id: str
    chunking: ChunkingConfig
    items: list[ChunkRead]
