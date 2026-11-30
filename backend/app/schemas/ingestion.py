"""Contracts for document extraction and chunking.

``ChunkingConfig`` is deliberately a standalone schema: it is embedded in the
generated agent definition and is one of the components the optimizer may
adjust when it diagnoses a retrieval miss.
"""

from __future__ import annotations

from typing import Any, Literal

from pydantic import BaseModel, Field, model_validator

SegmentKind = Literal["page", "section", "row", "text"]


class Segment(BaseModel):
    """A structural unit of a document. Chunks never cross segment boundaries."""

    text: str
    kind: SegmentKind
    page: int | None = None  # PDF page number (1-based)
    section: str | None = None  # DOCX/TXT heading the text belongs to
    row: int | None = None  # CSV data row number (1-based, header excluded)


class ExtractedDocument(BaseModel):
    segments: list[Segment]
    metadata: dict[str, Any] = Field(default_factory=dict)

    @property
    def char_count(self) -> int:
        return sum(len(s.text) for s in self.segments)

    @property
    def full_text(self) -> str:
        return "\n\n".join(s.text for s in self.segments)


class ChunkingConfig(BaseModel):
    chunk_size: int = Field(800, ge=200, le=4000, description="Target maximum characters per chunk.")
    chunk_overlap: int = Field(120, ge=0, description="Characters of trailing context repeated in the next chunk.")
    csv_rows_per_chunk: int = Field(1, ge=1, le=50, description="CSV rows grouped into one chunk.")

    @model_validator(mode="after")
    def _overlap_smaller_than_half_chunk(self) -> ChunkingConfig:
        if self.chunk_overlap > self.chunk_size // 2:
            raise ValueError("chunk_overlap must be at most half of chunk_size")
        return self


class Chunk(BaseModel):
    chunk_id: str  # "{document_id}:{index:04d}"
    document_id: str
    filename: str
    index: int
    text: str
    kind: SegmentKind
    page: int | None = None
    section: str | None = None
    row_start: int | None = None
    row_end: int | None = None

    @property
    def location(self) -> str:
        """Human-readable citation location, e.g. 'p.3', 'p.2 · § 7. Lead-Time Planning' or 'rows 4–6'."""
        if self.page is not None:
            return f"p.{self.page} · § {self.section}" if self.section else f"p.{self.page}"
        if self.row_start is not None:
            if self.row_end is not None and self.row_end != self.row_start:
                return f"rows {self.row_start}–{self.row_end}"
            return f"row {self.row_start}"
        if self.section:
            return f"§ {self.section}"
        return f"chunk {self.index}"
