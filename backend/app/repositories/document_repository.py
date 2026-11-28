from collections.abc import Sequence

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.exceptions import NotFoundError, ValidationFailedError
from app.models.document import Document


class DocumentRepository:
    def __init__(self, session: Session) -> None:
        self.session = session

    def add(self, document: Document) -> Document:
        self.session.add(document)
        self.session.flush()
        return document

    def get(self, document_id: str) -> Document | None:
        return self.session.get(Document, document_id)

    def get_or_raise(self, document_id: str) -> Document:
        document = self.get(document_id)
        if document is None:
            raise NotFoundError(f"Document '{document_id}' was not found.", details={"document_id": document_id})
        return document

    def list_for_run(self, run_id: str) -> list[Document]:
        query = select(Document).where(Document.run_id == run_id).order_by(Document.created_at, Document.id)
        return list(self.session.scalars(query))

    def list_unattached(self) -> list[Document]:
        """Uploads not yet claimed by a factory run (the intake 'staging area')."""
        query = select(Document).where(Document.run_id.is_(None)).order_by(Document.created_at, Document.id)
        return list(self.session.scalars(query))

    def attach_to_run(self, document_ids: Sequence[str], run_id: str) -> list[Document]:
        """Attach unattached uploads to a run. Fails if any ID is unknown or taken."""
        documents = [self.get_or_raise(doc_id) for doc_id in document_ids]
        claimed = [d.id for d in documents if d.run_id not in (None, run_id)]
        if claimed:
            raise ValidationFailedError(
                "Some documents already belong to another run.", details={"document_ids": claimed}
            )
        for document in documents:
            document.run_id = run_id
        self.session.flush()
        return documents
