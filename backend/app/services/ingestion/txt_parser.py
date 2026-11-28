"""Plain-text extraction. Markdown-style ``#`` headings start new sections."""

import re

from app.core.exceptions import DocumentProcessingError
from app.schemas.ingestion import ExtractedDocument, Segment
from app.services.ingestion.text_utils import decode_text, normalize_text

_HEADING = re.compile(r"^#{1,6}\s+(.+?)\s*#*$")


def parse_txt(data: bytes) -> ExtractedDocument:
    try:
        raw, encoding = decode_text(data)
    except UnicodeDecodeError as exc:
        raise DocumentProcessingError("The text file is not valid UTF-8 or Windows-1252 text.") from exc

    segments: list[Segment] = []
    sections: list[str] = []
    current_section: str | None = None
    buffer: list[str] = []

    def flush() -> None:
        text = normalize_text("\n".join(buffer))
        if text:
            segments.append(Segment(text=text, kind="section" if current_section else "text", section=current_section))
        buffer.clear()

    for line in normalize_text(raw).split("\n"):
        heading = _HEADING.match(line)
        if heading:
            flush()
            current_section = heading.group(1)
            sections.append(current_section)
        else:
            buffer.append(line)
    flush()

    if not segments:
        raise DocumentProcessingError("The text file is empty.")
    return ExtractedDocument(segments=segments, metadata={"encoding": encoding, "sections": sections})
