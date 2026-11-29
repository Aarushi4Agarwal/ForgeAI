"""Dashboard: platform-wide figures, computed from the database on every request.

Nothing here is cached or hardcoded. Definitions (also shown in the UI):

* **evaluation runs**: evaluated (run, iteration) pairs, i.e. every full pass of
  an agent version over its suite (baseline and each optimization iteration).
* **average evaluation score**: mean, over runs, of the mean case score of each
  run's *latest* evaluated iteration.
* **successful deployments**: agents certified by stage 09.
"""

from __future__ import annotations

from datetime import datetime

from pydantic import BaseModel
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.models.agent import Agent
from app.models.enums import AgentStatus, RunStatus
from app.models.evaluation import EvaluationCase, EvaluationResult
from app.models.factory_run import FactoryRun, RunEvent
from app.schemas.agent import AgentSummary
from app.schemas.factory import RunSummary

# Per-case and per-call events would drown the feed; their outcomes appear in the summary events.
QUIET_EVENTS = {"llm_call", "case_answered", "case_evaluated", "case_generated", "topic_assessed", "tool_decision",
                "stage_started"}


class FailedEvaluation(BaseModel):
    run_id: str
    run_title: str
    case_key: str
    category: str
    question: str
    iteration: int
    agent_version: int
    final_score: float
    failure_category: str | None
    reason: str | None
    fixed_in_version: int | None  # a later iteration of the same run passed this case
    created_at: datetime


class ActivityItem(BaseModel):
    id: int
    run_id: str
    run_title: str
    event_type: str
    level: str
    stage: str | None
    message: str
    created_at: datetime


class RunScore(BaseModel):
    run_id: str
    title: str
    initial_score: float | None
    latest_score: float | None
    agent_status: str | None
    created_at: datetime


class DashboardOverview(BaseModel):
    total_runs: int
    runs_by_status: dict[str, int]
    total_agents: int
    agents_by_status: dict[str, int]
    evaluation_runs: int
    evaluated_cases: int
    average_score: float | None
    successful_deployments: int
    recent_runs: list[RunSummary]
    recent_agents: list[AgentSummary]
    latest_failures: list[FailedEvaluation]
    run_scores: list[RunScore]  # oldest first, runs with at least one evaluation
    activity: list[ActivityItem]


class DashboardService:
    def __init__(self, session: Session) -> None:
        self.session = session

    def _latest_scores(self) -> dict[str, float]:
        latest = (select(EvaluationResult.run_id, func.max(EvaluationResult.iteration).label("it"))
                  .group_by(EvaluationResult.run_id).subquery())
        rows = self.session.execute(
            select(EvaluationResult.run_id, func.avg(EvaluationResult.final_score))
            .join(latest, (EvaluationResult.run_id == latest.c.run_id) & (EvaluationResult.iteration == latest.c.it))
            .group_by(EvaluationResult.run_id)
        ).all()
        return {run_id: round(float(score), 3) for run_id, score in rows}

    def overview(self, *, recent: int = 6, failures: int = 8, activity: int = 15) -> DashboardOverview:
        s = self.session
        runs_by_status = {status.value: 0 for status in RunStatus}
        for status, count in s.execute(select(FactoryRun.status, func.count()).group_by(FactoryRun.status)):
            runs_by_status[status.value] = count
        agents_by_status = {status.value: 0 for status in AgentStatus}
        for status, count in s.execute(select(Agent.status, func.count()).group_by(Agent.status)):
            agents_by_status[status.value] = count

        evaluation_runs = s.scalar(select(func.count()).select_from(
            select(EvaluationResult.run_id, EvaluationResult.iteration).distinct().subquery())) or 0
        latest = self._latest_scores()

        titles = dict(s.execute(select(FactoryRun.id, FactoryRun.title)).all())
        failed_rows = s.execute(
            select(EvaluationResult, EvaluationCase).join(EvaluationCase, EvaluationResult.case_id == EvaluationCase.id)
            .where(EvaluationResult.passed.is_(False))
            .order_by(EvaluationResult.created_at.desc(), EvaluationResult.id.desc()).limit(failures)
        ).all()
        latest_failures = [
            FailedEvaluation(
                run_id=r.run_id, run_title=titles.get(r.run_id, r.run_id), case_key=c.case_key, category=c.category.value,
                question=c.question, iteration=r.iteration, agent_version=r.agent_version, final_score=r.final_score,
                failure_category=r.failure_category.value if r.failure_category else None,
                reason=(r.deterministic_checks.get("score_reasons") or [None])[0],
                fixed_in_version=s.scalar(
                    select(func.min(EvaluationResult.agent_version)).where(
                        EvaluationResult.case_id == r.case_id, EvaluationResult.iteration > r.iteration,
                        EvaluationResult.passed.is_(True))),
                created_at=r.created_at,
            )
            for r, c in failed_rows
        ]

        events = s.scalars(
            select(RunEvent).where(RunEvent.event_type.not_in(QUIET_EVENTS))
            .order_by(RunEvent.id.desc()).limit(activity)
        ).all()
        agents = s.scalars(select(Agent).order_by(Agent.created_at.desc()).limit(recent)).all()
        status_by_run = dict(s.execute(select(Agent.run_id, Agent.status)).all())
        evaluated_runs = s.scalars(
            select(FactoryRun).where(FactoryRun.id.in_(list(latest))).order_by(FactoryRun.created_at)
        ).all()

        return DashboardOverview(
            total_runs=sum(runs_by_status.values()),
            runs_by_status=runs_by_status,
            total_agents=sum(agents_by_status.values()),
            agents_by_status=agents_by_status,
            evaluation_runs=evaluation_runs,
            evaluated_cases=s.scalar(select(func.count(EvaluationResult.id))) or 0,
            average_score=round(sum(latest.values()) / len(latest), 3) if latest else None,
            successful_deployments=agents_by_status[AgentStatus.CERTIFIED.value],
            recent_runs=[RunSummary.model_validate(r) for r in
                         s.scalars(select(FactoryRun).order_by(FactoryRun.created_at.desc()).limit(recent))],
            recent_agents=[AgentSummary.from_model(a) for a in agents],
            latest_failures=latest_failures,
            run_scores=[RunScore(run_id=r.id, title=r.title, initial_score=r.initial_score, latest_score=latest.get(r.id),
                                 agent_status=status_by_run[r.id].value if r.id in status_by_run else None,
                                 created_at=r.created_at) for r in evaluated_runs],
            activity=[ActivityItem(id=e.id, run_id=e.run_id, run_title=titles.get(e.run_id, e.run_id),
                                   event_type=e.event_type, level=e.level.value,
                                   stage=e.stage.value if e.stage else None, message=e.message,
                                   created_at=e.created_at) for e in events],
        )
