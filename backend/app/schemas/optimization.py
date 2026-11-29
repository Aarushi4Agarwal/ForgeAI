"""Critic–optimizer contracts: diagnoses, repairs, iteration records, overview."""

from __future__ import annotations

from datetime import datetime
from typing import Annotated, Any, Literal

from pydantic import BaseModel, StringConstraints

from app.schemas.evaluation import EvaluationSummary

FailureCategoryLiteral = Literal["retrieval_miss", "prompt_defect", "hallucination", "wrong_refusal"]
StopReason = Literal[
    "no_failures", "acceptance_reached", "max_iterations", "budget_exhausted", "no_improvement", "no_applicable_repair",
]


class CriticDraft(BaseModel):
    """The only part of a diagnosis the LLM writes: plain-language explanation."""

    root_cause: Annotated[str, StringConstraints(strip_whitespace=True, min_length=20, max_length=400)]
    recommended_repair: Annotated[str, StringConstraints(strip_whitespace=True, min_length=10, max_length=300)]


class Diagnosis(BaseModel):
    case_key: str
    iteration: int  # the evaluation iteration whose failure is diagnosed
    question: str
    category: FailureCategoryLiteral  # primary root cause (deterministic)
    secondary: list[FailureCategoryLiteral]  # other problems present in the same answer
    decided_by: str  # the classification rule that fired
    evidence: list[str]  # what the checks found
    missing_evidence: list[str]  # expected facts / sources the answer lacked, and whether they were retrieved
    repairs: list[str]  # repair ids that target this case
    root_cause: str | None
    recommended_repair: str | None
    explained_by: Literal["critic_llm", "unavailable"]
    critic_error: str | None = None


class Change(BaseModel):
    """One targeted modification (the change log entry)."""

    repair_id: str
    category: FailureCategoryLiteral
    component: str  # e.g. "prompt_sections.citations", "retrieval.top_k"
    description: str
    reason: str
    before: Any
    after: Any
    addresses: list[str]  # case keys


class IterationRecord(BaseModel):
    number: int
    agent_version_before: int
    agent_version_after: int
    failures_analyzed: list[str]
    classifications: dict[str, FailureCategoryLiteral]
    changes: list[Change]
    score_before: float
    score_after: float
    pass_rate_before: float
    pass_rate_after: float
    newly_passing: list[str]
    newly_failing: list[str]  # regressions, never hidden
    remaining_failures: list[str]
    improved: bool
    case_scores: dict[str, list[float]]  # case -> [before, after]
    started_at: datetime
    completed_at: datetime


class OptimizationOutcome(BaseModel):
    run_id: str
    agent_id: str
    stop_reason: StopReason
    stop_explanation: str
    iterations_run: int
    baseline_version: int
    final_version: int  # the agent's current version after the loop (best by pass rate, then mean score)
    baseline: EvaluationSummary
    final: EvaluationSummary
    accepted: bool
    acceptance_rule: str
    change_log: list[dict[str, Any]]  # Change + iteration, agent_version, score/pass rate before and after


class OptimizationOverview(BaseModel):
    run_id: str
    status: Literal["not_started", "diagnosing", "diagnosed", "optimizing", "completed", "failed"]
    diagnoses: dict[int, list[Diagnosis]]  # by evaluation iteration
    iterations: list[IterationRecord]
    outcome: OptimizationOutcome | None
    summaries: list[EvaluationSummary]  # iteration 0..n scorecards for the repair timeline
    detail: dict[str, Any] = {}
