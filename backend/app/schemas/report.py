"""Stage 09: the certification decision and the Final Quality Report.

The report is assembled **deterministically** from persisted artifacts
(requirements, coverage report, agent definition, evaluation dataset and
results, optimization records). No LLM writes any part of it, so every
number and claim in it can be traced to a file in the run directory.
"""

from __future__ import annotations

from datetime import datetime
from typing import Any, Literal

from pydantic import BaseModel

from app.schemas.evaluation import EvaluationSummary
from app.schemas.optimization import Change


class CertificationCheck(BaseModel):
    name: str
    passed: bool
    detail: str


class Certification(BaseModel):
    status: Literal["certified", "uncertified"]
    decided_at: datetime
    rule: str
    checks: list[CertificationCheck]
    final_version: int
    final_score: float  # mean case score of the shipped version
    final_pass_rate: float


class TopicLine(BaseModel):
    topic: str
    status: str
    best_score: float
    documents: list[str]
    recommendation: str


class ToolLine(BaseModel):
    tool_id: str
    selected: bool
    rationale: str
    called_during_evaluation: int  # successful + failed calls in the final evaluation


class RemainingFailure(BaseModel):
    case_key: str
    category: str  # evaluation category (answerable, …)
    question: str
    final_score: float
    failure_category: str | None  # root cause from the last diagnosis, if any
    reason: str


class IterationLine(BaseModel):
    iteration: int
    agent_version: int
    passed: int
    total: int
    pass_rate: float
    mean_score: float
    by_category: dict[str, dict[str, float]]
    changes: list[Change]  # what produced this version (empty for the baseline)
    newly_passing: list[str]
    newly_failing: list[str]


class FinalReport(BaseModel):
    schema_version: str = "1.0"
    run_id: str
    generated_at: datetime
    agent: dict[str, Any]  # id, name, purpose, audience, version, status, models
    certification: Certification
    requirements: dict[str, Any]  # the approved requirements, verbatim
    groundability: dict[str, Any]  # summary + per-topic lines
    definition: dict[str, Any]  # the shipped definition's key configuration
    tools: list[ToolLine]
    dataset: dict[str, Any]  # counts, rejected drafts, generation notes
    initial: EvaluationSummary
    iterations: list[IterationLine]
    final: EvaluationSummary
    optimization: dict[str, Any]  # stop reason, explanation, iterations run
    remaining_failures: list[RemainingFailure]
    tested: list[str]
    untested: list[str]
    limitations: list[str]
    recommendations: list[str]
    usage: dict[str, Any]  # LLM calls, tokens, duration
    artifacts: dict[str, str]  # where each source of the report lives in the run directory
