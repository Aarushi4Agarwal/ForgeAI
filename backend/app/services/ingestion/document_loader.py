"""File-type detection, signature validation and parser dispatch."""

from collections.abc import Callable
from pathlib import PurePath

from app.core.exceptions import DocumentProcessingError, UnsupportedFileTypeError
from app.core.logging import get_logger
from app.models.enums import DocumentType
from app.schemas.ingestion import ExtractedDocument
from app.services.ingestion.csv_parser import parse_csv
from app.services.ingestion.docx_parser import parse_docx
from app.services.ingestion.pdf_parser import parse_pdf
from app.services.ingestion.text_utils import looks_like_text
from app.services.ingestion.txt_parser import parse_txt

logger = get_logger(__name__)

PARSERS: dict[DocumentType, Callable[[bytes], ExtractedDocument]] = {
    DocumentType.PDF: parse_pdf,
    DocumentType.DOCX: parse_docx,
    DocumentType.TXT: parse_txt,
    DocumentType.CSV: parse_csv,
}

SUPPORTED_EXTENSIONS = {f".{t.value}" for t in DocumentType}


def detect_type(filename: str) -> DocumentType:
    extension = PurePath(filename).suffix.lower()
    if extension not in SUPPORTED_EXTENSIONS:
        raise UnsupportedFileTypeError(
            f"'{extension or filename}' files are not supported. Upload PDF, DOCX, TXT or CSV.",
            details={"filename": filename, "supported": sorted(SUPPORTED_EXTENSIONS)},
        )
    return DocumentType(extension.lstrip("."))


def validate_signature(file_type: DocumentType, data: bytes) -> None:
    """Check the content matches the extension (a renamed file is rejected)."""
    ok = {
        DocumentType.PDF: data.startswith(b"%PDF-"),
        DocumentType.DOCX: data.startswith(b"PK\x03\x04"),  # DOCX is a ZIP container
        DocumentType.TXT: looks_like_text(data),
        DocumentType.CSV: looks_like_text(data),
    }[file_type]
    if not ok:
        raise UnsupportedFileTypeError(
            f"The file content does not match the .{file_type.value} extension.",
            details={"file_type": file_type.value},
        )


def extract(file_type: DocumentType, data: bytes) -> ExtractedDocument:
    """Run the parser. Any parser failure becomes a DocumentProcessingError."""
    try:
        return PARSERS[file_type](data)
    except DocumentProcessingError:
        raise
    except Exception as exc:  # third-party parsers raise many exception types
        logger.exception("Unexpected parser failure", extra={"context": {"file_type": file_type.value}})
        raise DocumentProcessingError(
            f"The {file_type.value.upper()} parser failed unexpectedly ({type(exc).__name__})."
        ) from exc
