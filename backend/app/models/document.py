"""Uploaded knowledge document metadata. Extracted text lives on disk.

Documents form a reusable library: a run *references* the documents it used
(many-to-many via ``run_documents``) and also snapshots their bytes into its
own artifact directory. A failed run therefore never locks documents, and the
same documents can feed several runs (re-runs, regression mode).
"""

from __future__ import annotations

from datetime import datetime
from typing import TYPE_CHECKING, Any

from sqlalchemy import JSON, Column, ForeignKey, Integer, String, Table, Text
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.core.database import Base
from app.models.base import UTCDateTime, enum_column, utcnow
from app.models.enums import DocumentStatus, DocumentType

if TYPE_CHECKING:
    from app.models.factory_run import FactoryRun


run_documents = Table(
    "run_documents",
    Base.metadata,
    Column("run_id", ForeignKey("factory_runs.id", ondelete="CASCADE"), primary_key=True),
    Column("document_id", ForeignKey("documents.id", ondelete="RESTRICT"), primary_key=True),
)


class Document(Base):
    __tablename__ = "documents"

    id: Mapped[str] = mapped_column(String(32), primary_key=True)
    filename: Mapped[str] = mapped_column(String(255))
    file_type: Mapped[DocumentType] = mapped_column(enum_column(DocumentType))
    content_type: Mapped[str | None] = mapped_column(String(128), nullable=True)
    size_bytes: Mapped[int] = mapped_column(Integer)
    sha256: Mapped[str] = mapped_column(String(64), index=True)
    storage_path: Mapped[str] = mapped_column(String(512))
    status: Mapped[DocumentStatus] = mapped_column(
        enum_column(DocumentStatus), default=DocumentStatus.UPLOADED
    )
    char_count: Mapped[int | None] = mapped_column(Integer, nullable=True)
    chunk_count: Mapped[int | None] = mapped_column(Integer, nullable=True)
    # Parser-specific facts: page_count, row_count, columns, sections, encoding…
    extraction_meta: Mapped[dict[str, Any]] = mapped_column(JSON, default=dict)
    error_message: Mapped[str | None] = mapped_column(Text, nullable=True)
    created_at: Mapped[datetime] = mapped_column(UTCDateTime, default=utcnow)
    processed_at: Mapped[datetime | None] = mapped_column(UTCDateTime, nullable=True)

    runs: Mapped[list[FactoryRun]] = relationship(secondary=run_documents, back_populates="documents")
