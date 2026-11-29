"""Persistence for evaluation cases (immutable once generated) and results (append-only)."""

from __future__ import annotations

from sqlalchemy import select
from sqlalchemy.orm import Session, selectinload

from app.models.enums import EvalCategory
from app.models.evaluation import EvaluationCase, EvaluationResult


class EvaluationRepository:
    def __init__(self, session: Session) -> None:
        self.session = session

    def count_cases(self, run_id: str) -> int:
        return len(self.session.scalars(select(EvaluationCase.id).where(EvaluationCase.run_id == run_id)).all())

    def list_cases(self, run_id: str, *, category: EvalCategory | None = None) -> list[EvaluationCase]:
        query = (
            select(EvaluationCase)
            .where(EvaluationCase.run_id == run_id)
            .options(selectinload(EvaluationCase.results))
            .order_by(EvaluationCase.case_key)
        )
        if category is not None:
            query = query.where(EvaluationCase.category == category)
        return list(self.session.scalars(query).all())

    def add_cases(self, cases: list[EvaluationCase]) -> None:
        self.session.add_all(cases)

    def add_result(self, result: EvaluationResult) -> None:
        self.session.add(result)

    def results(self, run_id: str, iteration: int) -> list[EvaluationResult]:
        return list(
            self.session.scalars(
                select(EvaluationResult)
                .where(EvaluationResult.run_id == run_id, EvaluationResult.iteration == iteration)
                .order_by(EvaluationResult.id)
            ).all()
        )

    def iterations(self, run_id: str) -> list[int]:
        rows = self.session.scalars(
            select(EvaluationResult.iteration).where(EvaluationResult.run_id == run_id).distinct()
        ).all()
        return sorted(rows)
