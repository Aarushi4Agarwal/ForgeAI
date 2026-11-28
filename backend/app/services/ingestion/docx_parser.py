"""DOCX extraction with python-docx.

Paragraphs and tables are read in document order. Heading/Title paragraphs
start a new section, so every segment knows which heading it belongs to.
That heading is later used in citations and to enrich embeddings.
"""

import io
import zipfile

from docx import Document as load_docx
from docx.opc.exceptions import PackageNotFoundError
from docx.table import Table
from docx.text.paragraph import Paragraph

from app.core.exceptions import DocumentProcessingError
from app.schemas.ingestion import ExtractedDocument, Segment
from app.services.ingestion.text_utils import normalize_text


def _is_heading(paragraph: Paragraph) -> bool:
    style_name = (paragraph.style.name if paragraph.style is not None else "") or ""
    return style_name.startswith("Heading") or style_name == "Title"


def _table_lines(table: Table) -> list[str]:
    lines = []
    for row in table.rows:
        cells: list[str] = []
        for cell in row.cells:
            text = " ".join(cell.text.split())
            # Merged cells are repeated by python-docx; keep one copy.
            if text and (not cells or cells[-1] != text):
                cells.append(text)
        if cells:
            lines.append(" | ".join(cells))
    return lines


def parse_docx(data: bytes) -> ExtractedDocument:
    try:
        document = load_docx(io.BytesIO(data))
    except (PackageNotFoundError, zipfile.BadZipFile, KeyError, ValueError) as exc:
        raise DocumentProcessingError(f"The file is not a readable DOCX document ({exc}).") from exc

    segments: list[Segment] = []
    sections: list[str] = []
    current_section: str | None = None
    buffer: list[str] = []
    table_count = 0

    def flush() -> None:
        text = normalize_text("\n".join(buffer))
        if text:
            segments.append(Segment(text=text, kind="section", section=current_section))
        buffer.clear()

    for block in document.iter_inner_content():
        if isinstance(block, Paragraph):
            text = block.text.strip()
            if not text:
                continue
            if _is_heading(block):
                flush()
                current_section = text
                sections.append(text)
            else:
                buffer.append(text)
        elif isinstance(block, Table):
            table_count += 1
            buffer.extend(_table_lines(block))
    flush()

    if not segments:
        raise DocumentProcessingError("The DOCX document contains no text.")
    return ExtractedDocument(segments=segments, metadata={"sections": sections, "table_count": table_count})
