"""Aggregate per-case scores into an iteration summary. Pure arithmetic over real results."""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass
from datetime import datetime

from app.models.enums import EvalCategory
from app.schemas.evaluation import CaseScore, CategorySummary, EvaluationSummary, MetricMeans


@dataclass(frozen=True)
class ScoredCase:
    category: EvalCategory
    score: CaseScore
    unscored: bool = False


def _mean(values: Sequence[float | None]) -> float | None:
    present = [v for v in values if v is not None]
    return round(sum(present) / len(present), 3) if present else None


def summarise(
    scored: list[ScoredCase],
    *,
    iteration: int,
    agent_version: int,
    case_pass_threshold: float,
    acceptance_pass_rate: float,
    agent_model: str,
    judge_model: str,
    started_at: datetime,
    finished_at: datetime,
) -> EvaluationSummary:
    total = len(scored)
    passed = sum(s.score.passed for s in scored)
    by_category: dict[str, CategorySummary] = {}
    for category in EvalCategory:
        members = [s for s in scored if s.category == category]
        if members:
            by_category[category.value] = CategorySummary(
                total=len(members),
                passed=sum(m.score.passed for m in members),
                mean_score=round(sum(m.score.final_score for m in members) / len(members), 3),
            )
    pass_rate = round(passed / total, 3) if total else 0.0
    return EvaluationSummary(
        iteration=iteration,
        agent_version=agent_version,
        total=total,
        passed=passed,
        failed=total - passed,
        unscored=sum(s.unscored for s in scored),
        pass_rate=pass_rate,
        mean_score=round(sum(s.score.final_score for s in scored) / total, 3) if total else 0.0,
        metrics=MetricMeans(
            groundedness=_mean([s.score.groundedness for s in scored if not s.unscored]),
            correctness=_mean([s.score.correctness for s in scored if not s.unscored]),
            citation_score=_mean([s.score.citation_score for s in scored if not s.unscored]),
            completeness=_mean([s.score.completeness for s in scored if not s.unscored]),
            refusal_accuracy=_mean([float(s.score.refusal_correct) for s in scored if not s.unscored]),
        ),
        by_category=by_category,
        case_pass_threshold=case_pass_threshold,
        acceptance_pass_rate=acceptance_pass_rate,
        meets_acceptance=total > 0 and pass_rate >= acceptance_pass_rate,
        agent_model=agent_model,
        judge_model=judge_model,
        same_model_as_agent=agent_model == judge_model,
        started_at=started_at,
        finished_at=finished_at,
        duration_seconds=round((finished_at - started_at).total_seconds(), 1),
    )
