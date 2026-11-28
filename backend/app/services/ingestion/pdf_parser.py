"""PDF extraction with PyMuPDF: one segment per page, keeping page numbers."""

import pymupdf

from app.core.exceptions import DocumentProcessingError
from app.schemas.ingestion import ExtractedDocument, Segment
from app.services.ingestion.text_utils import normalize_text


def parse_pdf(data: bytes) -> ExtractedDocument:
    try:
        document = pymupdf.open(stream=data, filetype="pdf")
    except (pymupdf.FileDataError, RuntimeError, ValueError) as exc:
        raise DocumentProcessingError(f"The file is not a readable PDF ({exc}).") from exc

    with document:
        if document.needs_pass:
            raise DocumentProcessingError("The PDF is password-protected and cannot be read.")

        segments = []
        for page_number, page in enumerate(document, start=1):
            text = normalize_text(page.get_text("text"))
            if text:
                segments.append(Segment(text=text, kind="page", page=page_number))
        page_count = document.page_count

    if not segments:
        raise DocumentProcessingError(
            "The PDF contains no extractable text. It is probably scanned images; OCR is not supported."
        )
    return ExtractedDocument(
        segments=segments,
        metadata={"page_count": page_count, "pages_without_text": page_count - len(segments)},
    )
