"""Upload → validate → store → extract → chunk → persist.

Two failure classes are handled differently on purpose:
* Invalid uploads (unsupported type, wrong signature, empty, too large) are
  rejected with a 4xx error and nothing is stored.
* Valid-looking files whose content cannot be extracted (corrupt, encrypted,
  scanned) are stored with status FAILED and a clear reason, so the user can
  see exactly which document has a problem instead of it silently vanishing.
"""

import hashlib
from pathlib import PurePath

from sqlalchemy.orm import Session

from app.core.exceptions import (
    ConflictError,
    DocumentProcessingError,
    PayloadTooLargeError,
    ValidationFailedError,
)
from app.core.ids import new_id
from app.core.logging import get_logger
from app.models.base import utcnow
from app.models.document import Document
from app.models.enums import DocumentStatus
from app.repositories.document_repository import DocumentRepository
from app.schemas.ingestion import Chunk, ChunkingConfig, ExtractedDocument
from app.services.ingestion.chunker import chunk_document
from app.services.ingestion.document_loader import detect_type, extract, validate_signature
from app.services.ingestion.document_storage import DocumentStorage

logger = get_logger(__name__)

MAX_FILENAME_LENGTH = 200
PREVIEW_CHARS = 2000


def clean_filename(filename: str) -> str:
    """Keep only the base name (browsers may send full paths) and cap length."""
    name = PurePath(filename.replace("\\", "/")).name.strip()
    if not name:
        raise ValidationFailedError("The uploaded file has no name.")
    if len(name) > MAX_FILENAME_LENGTH:
        stem, suffix = PurePath(name).stem, PurePath(name).suffix
        name = stem[: MAX_FILENAME_LENGTH - len(suffix)] + suffix
    return name


class DocumentService:
    def __init__(
        self,
        session: Session,
        storage: DocumentStorage,
        *,
        max_upload_bytes: int,
        chunking: ChunkingConfig | None = None,
    ) -> None:
        self.session = session
        self.repository = DocumentRepository(session)
        self.storage = storage
        self.max_upload_bytes = max_upload_bytes
        self.chunking = chunking or ChunkingConfig()

    # --- upload -----------------------------------------------------------

    def upload(self, filename: str, content_type: str | None, data: bytes) -> Document:
        name = clean_filename(filename)
        file_type = detect_type(name)
        if not data:
            raise ValidationFailedError(f"'{name}' is empty.")
        if len(data) > self.max_upload_bytes:
            raise PayloadTooLargeError(
                f"'{name}' exceeds the {self.max_upload_bytes // (1024 * 1024)} MB upload limit.",
                details={"max_bytes": self.max_upload_bytes},
            )
        validate_signature(file_type, data)

        document_id = new_id("doc")
        path = self.storage.save_original(document_id, file_type, data)
        document = self.repository.add(
            Document(
                id=document_id,
                filename=name,
                file_type=file_type,
                content_type=content_type,
                size_bytes=len(data),
                sha256=hashlib.sha256(data).hexdigest(),
                storage_path=str(path),
                status=DocumentStatus.PROCESSING,
            )
        )
        self.session.commit()

        self._process(document, data)
        return document

    def _process(self, document: Document, data: bytes) -> None:
        try:
            extracted = extract(document.file_type, data)
            chunks = chunk_document(document.id, document.filename, extracted, self.chunking)
            self.storage.save_extraction(document.id, extracted)
            self.storage.save_chunks(document.id, chunks)
        except DocumentProcessingError as exc:
            document.status = DocumentStatus.FAILED
            document.error_message = exc.message
            logger.warning("Document extraction failed", extra={"context": {"document_id": document.id, "reason": exc.message}})
        else:
            document.status = DocumentStatus.PROCESSED
            document.char_count = extracted.char_count
            document.chunk_count = len(chunks)
            document.extraction_meta = extracted.metadata
        document.processed_at = utcnow()
        self.session.commit()

    # --- queries ----------------------------------------------------------

    def get(self, document_id: str) -> Document:
        return self.repository.get_or_raise(document_id)

    def list_all(self) -> list[Document]:
        return self.repository.list_all()

    def list_for_run(self, run_id: str) -> list[Document]:
        return self.repository.list_for_run(run_id)

    def extraction(self, document: Document) -> ExtractedDocument | None:
        if document.status != DocumentStatus.PROCESSED:
            return None
        return self.storage.load_extraction(document.id)

    def preview(self, document: Document) -> tuple[str, bool]:
        """First PREVIEW_CHARS of extracted text, and whether it was truncated."""
        extracted = self.extraction(document)
        if extracted is None:
            return "", False
        text = extracted.full_text
        return text[:PREVIEW_CHARS], len(text) > PREVIEW_CHARS

    def chunks(self, document: Document) -> list[Chunk]:
        if document.status != DocumentStatus.PROCESSED:
            return []
        return self.storage.load_chunks(document.id)

    # --- delete -----------------------------------------------------------

    def delete(self, document_id: str) -> None:
        document = self.get(document_id)
        if document.runs:
            # Runs must stay reproducible, so referenced documents are kept.
            raise ConflictError(
                "This document is used by a factory run and cannot be deleted.",
                details={"document_id": document_id, "run_ids": [r.id for r in document.runs]},
            )
        self.session.delete(document)
        self.session.commit()
        self.storage.delete(document_id)
