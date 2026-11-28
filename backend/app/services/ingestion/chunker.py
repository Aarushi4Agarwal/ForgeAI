"""Structure-aware chunking.

Algorithm for prose segments (PDF page, DOCX/TXT section):
1. Split into units: paragraphs; a paragraph longer than ``chunk_size`` is
   split into sentences; a sentence still too long is split into word windows.
2. Greedily pack units into chunks up to ``chunk_size`` characters.
3. When a chunk is closed, its trailing units (up to ``chunk_overlap``
   characters) are carried into the next chunk, so a fact that straddles a
   boundary is still retrievable with its context.

CSV row segments are grouped ``csv_rows_per_chunk`` at a time.

Chunks never cross segment boundaries, which keeps citations exact (one page,
one section, or one contiguous row range). This is a pure function: the
optimizer can re-chunk with a new config without re-parsing documents.
"""

import re

from app.schemas.ingestion import Chunk, ChunkingConfig, ExtractedDocument, Segment

_PARAGRAPH_BREAK = re.compile(r"\n\s*\n")
_SENTENCE_END = re.compile(r"(?<=[.!?])\s+")


def _word_windows(text: str, size: int) -> list[str]:
    windows: list[str] = []
    current: list[str] = []
    length = 0
    for word in text.split():
        if current and length + 1 + len(word) > size:
            windows.append(" ".join(current))
            current, length = [], 0
        current.append(word)
        length += len(word) + (1 if length else 0)
    if current:
        windows.append(" ".join(current))
    return windows


def split_units(text: str, chunk_size: int) -> list[str]:
    units: list[str] = []
    for paragraph in _PARAGRAPH_BREAK.split(text):
        paragraph = paragraph.strip()
        if not paragraph:
            continue
        if len(paragraph) <= chunk_size:
            units.append(paragraph)
            continue
        for sentence in _SENTENCE_END.split(paragraph):
            sentence = sentence.strip()
            if not sentence:
                continue
            units.extend([sentence] if len(sentence) <= chunk_size else _word_windows(sentence, chunk_size))
    return units


def pack_units(units: list[str], chunk_size: int, chunk_overlap: int) -> list[str]:
    chunks: list[str] = []
    current: list[str] = []

    def length(parts: list[str]) -> int:
        return sum(len(p) for p in parts) + max(len(parts) - 1, 0)

    for unit in units:
        if current and length(current) + 1 + len(unit) > chunk_size:
            chunks.append("\n".join(current))
            carry: list[str] = []
            for previous in reversed(current):
                if length([previous, *carry]) > chunk_overlap:
                    break
                carry.insert(0, previous)
            current = carry
        current.append(unit)
    if current:
        chunks.append("\n".join(current))
    return chunks


def _row_groups(segments: list[Segment], rows_per_chunk: int) -> list[list[Segment]]:
    return [segments[i : i + rows_per_chunk] for i in range(0, len(segments), rows_per_chunk)]


def chunk_document(
    document_id: str, filename: str, extracted: ExtractedDocument, config: ChunkingConfig
) -> list[Chunk]:
    chunks: list[Chunk] = []

    def add(text: str, segment: Segment, row_start: int | None = None, row_end: int | None = None) -> None:
        index = len(chunks)
        chunks.append(
            Chunk(
                chunk_id=f"{document_id}:{index:04d}",
                document_id=document_id,
                filename=filename,
                index=index,
                text=text,
                kind=segment.kind,
                page=segment.page,
                section=segment.section,
                row_start=row_start,
                row_end=row_end,
            )
        )

    rows = [s for s in extracted.segments if s.kind == "row"]
    for group in _row_groups(rows, config.csv_rows_per_chunk):
        add("\n".join(s.text for s in group), group[0], row_start=group[0].row, row_end=group[-1].row)

    for segment in (s for s in extracted.segments if s.kind != "row"):
        units = split_units(segment.text, config.chunk_size)
        for text in pack_units(units, config.chunk_size, config.chunk_overlap):
            add(text, segment)

    return chunks
