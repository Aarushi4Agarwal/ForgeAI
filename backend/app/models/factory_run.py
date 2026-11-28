"""Factory run, its nine stages, and its event log."""

from __future__ import annotations

from datetime import datetime
from typing import TYPE_CHECKING, Any

from sqlalchemy import JSON, ForeignKey, Integer, String, Text, UniqueConstraint
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.core.database import Base
from app.models.base import UTCDateTime, enum_column, utcnow
from app.models.enums import EventLevel, RunStatus, StageKey, StageStatus

if TYPE_CHECKING:
    from app.models.agent import Agent
    from app.models.document import Document


class FactoryRun(Base):
    __tablename__ = "factory_runs"

    id: Mapped[str] = mapped_column(String(64), primary_key=True)
    title: Mapped[str] = mapped_column(String(200))
    brief: Mapped[str] = mapped_column(Text)
    status: Mapped[RunStatus] = mapped_column(
        enum_column(RunStatus), default=RunStatus.CREATED, index=True
    )
    current_stage: Mapped[StageKey | None] = mapped_column(enum_column(StageKey), nullable=True)
    error_message: Mapped[str | None] = mapped_column(Text, nullable=True)
    # Name of the background job currently working on this run (None = idle).
    active_job: Mapped[str | None] = mapped_column(String(32), nullable=True)
    # Knowledge base built from the run's documents in stage 01.
    knowledge_base_id: Mapped[str | None] = mapped_column(String(32), nullable=True)

    # Scores are written only from real evaluation results (Milestone 08/09).
    initial_score: Mapped[float | None] = mapped_column(nullable=True)
    final_score: Mapped[float | None] = mapped_column(nullable=True)

    # Execution budget accounting.
    llm_calls: Mapped[int] = mapped_column(Integer, default=0)
    prompt_tokens: Mapped[int] = mapped_column(Integer, default=0)
    completion_tokens: Mapped[int] = mapped_column(Integer, default=0)

    created_at: Mapped[datetime] = mapped_column(UTCDateTime, default=utcnow, index=True)
    updated_at: Mapped[datetime] = mapped_column(UTCDateTime, default=utcnow, onupdate=utcnow)
    completed_at: Mapped[datetime | None] = mapped_column(UTCDateTime, nullable=True)

    stages: Mapped[list[RunStage]] = relationship(
        back_populates="run", order_by="RunStage.position", cascade="all, delete-orphan"
    )
    events: Mapped[list[RunEvent]] = relationship(
        back_populates="run", order_by="RunEvent.id", cascade="all, delete-orphan"
    )
    documents: Mapped[list[Document]] = relationship(
        secondary="run_documents", back_populates="runs", order_by="Document.created_at"
    )
    agent: Mapped[Agent | None] = relationship(
        back_populates="run", uselist=False, cascade="all, delete-orphan"
    )


class RunStage(Base):
    __tablename__ = "run_stages"
    __table_args__ = (UniqueConstraint("run_id", "key", name="uq_stage_per_run"),)

    id: Mapped[int] = mapped_column(primary_key=True, autoincrement=True)
    run_id: Mapped[str] = mapped_column(ForeignKey("factory_runs.id", ondelete="CASCADE"), index=True)
    key: Mapped[StageKey] = mapped_column(enum_column(StageKey))
    position: Mapped[int] = mapped_column(Integer)  # 1..9
    status: Mapped[StageStatus] = mapped_column(enum_column(StageStatus), default=StageStatus.PENDING)
    started_at: Mapped[datetime | None] = mapped_column(UTCDateTime, nullable=True)
    completed_at: Mapped[datetime | None] = mapped_column(UTCDateTime, nullable=True)
    # Path (relative to the run directory) of the artifact this stage produced.
    output_artifact: Mapped[str | None] = mapped_column(String(255), nullable=True)
    summary: Mapped[str | None] = mapped_column(Text, nullable=True)
    error_message: Mapped[str | None] = mapped_column(Text, nullable=True)

    run: Mapped[FactoryRun] = relationship(back_populates="stages")

    @property
    def duration_ms(self) -> int | None:
        if self.started_at is None or self.completed_at is None:
            return None
        return int((self.completed_at - self.started_at).total_seconds() * 1000)


class RunEvent(Base):
    """Append-only execution log. Mirrored to logs/execution.jsonl."""

    __tablename__ = "run_events"

    id: Mapped[int] = mapped_column(primary_key=True, autoincrement=True)
    run_id: Mapped[str] = mapped_column(ForeignKey("factory_runs.id", ondelete="CASCADE"), index=True)
    stage: Mapped[StageKey | None] = mapped_column(enum_column(StageKey), nullable=True)
    level: Mapped[EventLevel] = mapped_column(enum_column(EventLevel), default=EventLevel.INFO)
    event_type: Mapped[str] = mapped_column(String(64))
    message: Mapped[str] = mapped_column(Text)
    payload: Mapped[dict[str, Any]] = mapped_column(JSON, default=dict)
    created_at: Mapped[datetime] = mapped_column(UTCDateTime, default=utcnow, index=True)

    run: Mapped[FactoryRun] = relationship(back_populates="events")
