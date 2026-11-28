"""Generated evaluation cases and their per-iteration results.

Results are append-only: each (case, iteration) evaluation is a new row, so
regressions remain visible and nothing is silently overwritten. Cases are
never deleted by the optimizer.
"""

from __future__ import annotations

from datetime import datetime
from typing import Any

from sqlalchemy import (
    JSON,
    Boolean,
    CheckConstraint,
    ForeignKey,
    Integer,
    String,
    Text,
    UniqueConstraint,
)
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.core.database import Base
from app.models.base import UTCDateTime, enum_column, utcnow
from app.models.enums import EvalCategory, FailureCategory

_SCORE_COLUMNS = ("groundedness", "correctness", "citation_score", "completeness", "final_score")


class EvaluationCase(Base):
    __tablename__ = "evaluation_cases"
    __table_args__ = (UniqueConstraint("run_id", "case_key", name="uq_case_per_run"),)

    id: Mapped[int] = mapped_column(primary_key=True, autoincrement=True)
    run_id: Mapped[str] = mapped_column(ForeignKey("factory_runs.id", ondelete="CASCADE"), index=True)
    case_key: Mapped[str] = mapped_column(String(16))  # e.g. "TC-001"
    category: Mapped[EvalCategory] = mapped_column(enum_column(EvalCategory))
    question: Mapped[str] = mapped_column(Text)
    expected_behavior: Mapped[str] = mapped_column(Text)
    expected_answer: Mapped[str | None] = mapped_column(Text, nullable=True)
    expected_facts: Mapped[list[str]] = mapped_column(JSON, default=list)
    expected_sources: Mapped[list[dict[str, Any]]] = mapped_column(JSON, default=list)
    should_refuse: Mapped[bool] = mapped_column(Boolean, default=False)
    created_at: Mapped[datetime] = mapped_column(UTCDateTime, default=utcnow)

    results: Mapped[list[EvaluationResult]] = relationship(
        back_populates="case", order_by="EvaluationResult.id", cascade="all, delete-orphan"
    )


class EvaluationResult(Base):
    __tablename__ = "evaluation_results"
    __table_args__ = (
        CheckConstraint("iteration >= 0 AND iteration <= 3", name="ck_result_iteration_range"),
        *(
            CheckConstraint(f"{col} IS NULL OR ({col} >= 0 AND {col} <= 1)", name=f"ck_{col}_range")
            for col in _SCORE_COLUMNS
        ),
    )

    id: Mapped[int] = mapped_column(primary_key=True, autoincrement=True)
    case_id: Mapped[int] = mapped_column(ForeignKey("evaluation_cases.id", ondelete="CASCADE"), index=True)
    run_id: Mapped[str] = mapped_column(ForeignKey("factory_runs.id", ondelete="CASCADE"), index=True)
    iteration: Mapped[int] = mapped_column(Integer)  # 0 = baseline, 1..3 = after optimization
    agent_version: Mapped[int] = mapped_column(Integer)

    actual_response: Mapped[str] = mapped_column(Text)
    retrieved_evidence: Mapped[list[dict[str, Any]]] = mapped_column(JSON, default=list)

    groundedness: Mapped[float | None] = mapped_column(nullable=True)
    correctness: Mapped[float | None] = mapped_column(nullable=True)
    citation_score: Mapped[float | None] = mapped_column(nullable=True)
    completeness: Mapped[float | None] = mapped_column(nullable=True)
    refusal_correct: Mapped[bool | None] = mapped_column(Boolean, nullable=True)
    final_score: Mapped[float] = mapped_column()
    passed: Mapped[bool] = mapped_column(Boolean)

    failure_category: Mapped[FailureCategory | None] = mapped_column(
        enum_column(FailureCategory), nullable=True
    )
    judge_rationale: Mapped[str | None] = mapped_column(Text, nullable=True)
    deterministic_checks: Mapped[dict[str, Any]] = mapped_column(JSON, default=dict)
    created_at: Mapped[datetime] = mapped_column(UTCDateTime, default=utcnow)

    case: Mapped[EvaluationCase] = relationship(back_populates="results")
