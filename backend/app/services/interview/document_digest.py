"""Compact, bounded overview of the uploaded documents for intake prompts.

The interviewer must "inspect the documents", but a 3B model on CPU cannot
read whole corpora (and every prompt token costs time). The digest gives it
the structure (pages, headings, CSV columns) plus a short excerpt per
document, within a hard character budget shared fairly across documents.
"""

from dataclasses import dataclass

from app.schemas.ingestion import ExtractedDocument


@dataclass(frozen=True)
class DigestInput:
    filename: str
    file_type: str
    metadata: dict
    extracted: ExtractedDocument


def _structure(item: DigestInput) -> list[str]:
    meta = item.metadata
    lines = []
    if meta.get("page_count"):
        lines.append(f"{meta['page_count']} pages")
    if meta.get("row_count"):
        lines.append(f"{meta['row_count']} rows")
    if meta.get("columns"):
        lines.append("columns: " + ", ".join(meta["columns"]))
    if meta.get("sections"):
        lines.append("sections: " + "; ".join(meta["sections"][:12]))
    return lines


def _excerpt(extracted: ExtractedDocument, limit: int) -> str:
    text = " ".join(extracted.full_text.split())
    if len(text) <= limit:
        return text
    return text[:limit].rsplit(" ", 1)[0] + " …"


def build_document_digest(items: list[DigestInput], *, per_document_chars: int, max_chars: int) -> str:
    if not items:
        return "(no documents)"
    budget = max(120, min(per_document_chars, max_chars // len(items)))
    blocks = []
    for item in items:
        header = f"- {item.filename} ({item.file_type.upper()})"
        structure = _structure(item)
        if structure:
            header += ": " + " | ".join(structure)
        blocks.append(f"{header}\n  excerpt: {_excerpt(item.extracted, budget)}")
    digest = "\n".join(blocks)
    return digest[:max_chars]
