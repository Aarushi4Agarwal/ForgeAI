"""Critic–optimizer iterations (hard maximum of three, enforced by the DB)."""

from __future__ import annotations

from datetime import datetime
from typing import Any

from sqlalchemy import JSON, CheckConstraint, ForeignKey, Integer, String, UniqueConstraint
from sqlalchemy.orm import Mapped, mapped_column

from app.core.database import Base
from app.models.base import UTCDateTime, utcnow

MAX_OPTIMIZATION_ITERATIONS = 3


class OptimizationIteration(Base):
    __tablename__ = "optimization_iterations"
    __table_args__ = (
        UniqueConstraint("run_id", "number", name="uq_iteration_per_run"),
        CheckConstraint(
            f"number >= 1 AND number <= {MAX_OPTIMIZATION_ITERATIONS}", name="ck_iteration_max_three"
        ),
    )

    id: Mapped[int] = mapped_column(primary_key=True, autoincrement=True)
    run_id: Mapped[str] = mapped_column(ForeignKey("factory_runs.id", ondelete="CASCADE"), index=True)
    number: Mapped[int] = mapped_column(Integer)
    agent_version_before: Mapped[int] = mapped_column(Integer)
    agent_version_after: Mapped[int | None] = mapped_column(Integer, nullable=True)
    score_before: Mapped[float] = mapped_column()
    score_after: Mapped[float | None] = mapped_column(nullable=True)

    failures_analyzed: Mapped[list[str]] = mapped_column(JSON, default=list)  # case keys
    classifications: Mapped[dict[str, str]] = mapped_column(JSON, default=dict)  # case -> category
    changes: Mapped[list[dict[str, Any]]] = mapped_column(JSON, default=list)  # change log entries
    newly_passing: Mapped[list[str]] = mapped_column(JSON, default=list)
    newly_failing: Mapped[list[str]] = mapped_column(JSON, default=list)  # regressions
    remaining_failures: Mapped[list[str]] = mapped_column(JSON, default=list)
    stop_reason: Mapped[str | None] = mapped_column(String(64), nullable=True)

    started_at: Mapped[datetime] = mapped_column(UTCDateTime, default=utcnow)
    completed_at: Mapped[datetime | None] = mapped_column(UTCDateTime, nullable=True)
