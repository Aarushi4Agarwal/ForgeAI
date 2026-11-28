from collections.abc import Sequence

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.exceptions import NotFoundError
from app.models.document import Document, run_documents
from app.models.factory_run import FactoryRun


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

    def list_all(self) -> list[Document]:
        """The document library, oldest first."""
        return list(self.session.scalars(select(Document).order_by(Document.created_at, Document.id)))

    def list_for_run(self, run_id: str) -> list[Document]:
        query = (
            select(Document)
            .join(run_documents, run_documents.c.document_id == Document.id)
            .where(run_documents.c.run_id == run_id)
            .order_by(Document.created_at, Document.id)
        )
        return list(self.session.scalars(query))

    def attach_to_run(self, document_ids: Sequence[str], run: FactoryRun) -> list[Document]:
        """Reference documents from a run (idempotent)."""
        documents = [self.get_or_raise(doc_id) for doc_id in dict.fromkeys(document_ids)]
        for document in documents:
            if document not in run.documents:
                run.documents.append(document)
        self.session.flush()
        return documents
