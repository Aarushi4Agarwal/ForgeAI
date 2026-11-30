"""PDF extraction with PyMuPDF: segments per page *and* per section, keeping page numbers.

A PDF has no heading markup, so headings are recognised from typography: a
line is a heading when it is short (<= 12 words) and either set noticeably
larger than the document's body text (>= 1.15x the most common font size) or
short and bold. A heading starts a new segment; its text is the segment's
``section`` (carried across page breaks) and stays in the segment text.

Why it matters (found in the Milestone 12 ship-spares demo): with one segment
per page, page 2 of the procurement policy mixed "7. Lead-Time Planning",
"8. Payment Terms" and "9. Onboard Stock Levels" into one chunk without their
headings, so "Payment terms" retrieved it with only 0.29 similarity and the
groundability guard marked a covered topic unsupported. With sections, the
chunk's embedding header names its section (see ``embedding_text``).

A PDF whose text is all one size and weight (no recognisable headings) is
segmented per page, exactly as before.
"""

from __future__ import annotations

from collections import Counter

import pymupdf

from app.core.exceptions import DocumentProcessingError
from app.schemas.ingestion import ExtractedDocument, Segment
from app.services.ingestion.text_utils import normalize_text

HEADING_SIZE_RATIO = 1.15
HEADING_MAX_WORDS = 12
BOLD_FLAG = 16  # PyMuPDF span flag


def _lines(page: pymupdf.Page) -> list[tuple[str, float, bool]]:
    """(text, max font size, all bold) for every text line on the page, in reading order."""
    out = []
    for block in page.get_text("dict")["blocks"]:
        for line in block.get("lines", []):
            spans = [s for s in line["spans"] if s["text"].strip()]
            if not spans:
                continue
            text = "".join(s["text"] for s in line["spans"]).strip()
            out.append((text, max(s["size"] for s in spans), all(s["flags"] & BOLD_FLAG for s in spans)))
    return out


def _body_size(pages: list[list[tuple[str, float, bool]]]) -> float:
    sizes: Counter[float] = Counter()
    for lines in pages:
        for text, size, _ in lines:
            sizes[round(size, 1)] += len(text)
    return sizes.most_common(1)[0][0] if sizes else 0.0


def _is_heading(text: str, size: float, bold: bool, body: float) -> bool:
    words = len(text.split())
    if words == 0 or words > HEADING_MAX_WORDS or text.endswith((".", ",", ";", ":")):
        return False  # headings are short and do not end like a sentence
    return size >= body * HEADING_SIZE_RATIO or (bold and words <= 8)


def parse_pdf(data: bytes) -> ExtractedDocument:
    try:
        document = pymupdf.open(stream=data, filetype="pdf")
    except (pymupdf.FileDataError, RuntimeError, ValueError) as exc:
        raise DocumentProcessingError(f"The file is not a readable PDF ({exc}).") from exc

    with document:
        if document.needs_pass:
            raise DocumentProcessingError("The PDF is password-protected and cannot be read.")
        pages = [_lines(page) for page in document]
        page_count = document.page_count

    body = _body_size(pages)
    segments: list[Segment] = []
    headings = 0
    section: str | None = None
    carry: list[str] = []  # a heading left alone at the bottom of a page moves to the next page
    for page_number, lines in enumerate(pages, start=1):
        buffer: list[str] = list(carry)
        carry = []

        def flush(page_end: bool = False) -> None:
            text = normalize_text("\n".join(buffer))
            if page_end and section is not None and text == section and page_number < len(pages):
                carry.extend(buffer)
            elif text:
                segments.append(Segment(text=text, kind="page", page=page_number, section=section))
            buffer.clear()

        for text, size, bold in lines:
            if _is_heading(text, size, bold, body):
                flush()
                section = normalize_text(text)
                headings += 1
            buffer.append(text)
        flush(page_end=True)

    if not segments:
        raise DocumentProcessingError(
            "The PDF contains no extractable text. It is probably scanned images; OCR is not supported."
        )
    pages_with_text = len({s.page for s in segments})
    return ExtractedDocument(
        segments=segments,
        metadata={"page_count": page_count, "pages_without_text": page_count - pages_with_text,
                  "headings_detected": headings},
    )
