"""On-disk storage for uploaded documents.

    uploads/{document_id}/original.{ext}   exact uploaded bytes
    uploads/{document_id}/extracted.json   ExtractedDocument (segments + metadata)
    uploads/{document_id}/chunks.json      chunks under the default config

Document IDs are validated before use as directory names.
"""

import json
import re
import shutil
from pathlib import Path

from app.core.exceptions import NotFoundError, ValidationFailedError
from app.models.enums import DocumentType
from app.schemas.ingestion import Chunk, ExtractedDocument

DOCUMENT_ID_PATTERN = re.compile(r"^doc_[0-9a-f]{12}$")


class DocumentStorage:
    def __init__(self, uploads_dir: Path) -> None:
        self.uploads_dir = Path(uploads_dir).resolve()

    def directory(self, document_id: str) -> Path:
        if not DOCUMENT_ID_PATTERN.fullmatch(document_id):
            raise ValidationFailedError(f"Invalid document id: {document_id!r}")
        return self.uploads_dir / document_id

    def original_path(self, document_id: str, file_type: DocumentType) -> Path:
        return self.directory(document_id) / f"original.{file_type.value}"

    def save_original(self, document_id: str, file_type: DocumentType, data: bytes) -> Path:
        path = self.original_path(document_id, file_type)
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(data)
        return path

    def save_extraction(self, document_id: str, extracted: ExtractedDocument) -> None:
        self._write_json(document_id, "extracted.json", extracted.model_dump(mode="json"))

    def save_chunks(self, document_id: str, chunks: list[Chunk]) -> None:
        self._write_json(document_id, "chunks.json", [c.model_dump(mode="json") for c in chunks])

    def load_extraction(self, document_id: str) -> ExtractedDocument:
        return ExtractedDocument.model_validate(self._read_json(document_id, "extracted.json"))

    def load_chunks(self, document_id: str) -> list[Chunk]:
        return [Chunk.model_validate(c) for c in self._read_json(document_id, "chunks.json")]

    def delete(self, document_id: str) -> None:
        shutil.rmtree(self.directory(document_id), ignore_errors=True)

    def _write_json(self, document_id: str, name: str, payload: object) -> None:
        path = self.directory(document_id) / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")

    def _read_json(self, document_id: str, name: str) -> object:
        path = self.directory(document_id) / name
        if not path.is_file():
            raise NotFoundError(f"No {name} stored for document '{document_id}'.")
        return json.loads(path.read_text(encoding="utf-8"))
