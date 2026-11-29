"""Stage 09 (Final Certification): decide, record and report.

Reads only persisted artifacts, so the report can be regenerated and every
claim in it traced back. Writes:

    reports/final_report.json   the full FinalReport
    reports/final_report.md     the same, as Markdown
    reports/scorecard.json      certification + score per iteration

and records the decision on the agent (status, final score) and the run
(final score). The pipeline then marks the run completed.
"""

from __future__ import annotations

from app.core.exceptions import ExecutionError
from app.models.enums import AgentStatus, EventLevel, StageKey
from app.orchestration.context import (
    AGENT_DEFINITION,
    COVERAGE_REPORT,
    EVAL_ITERATION_TEMPLATE,
    EVAL_RESULTS,
    EVAL_SET,
    REQUIREMENTS,
    JobContext,
)
from app.orchestration.pipeline import StageResult
from app.orchestration.stages_impl.optimization import CHANGE_LOG, OUTCOME
from app.repositories.agent_repository import AgentRepository
from app.schemas.agent_definition import AgentDefinition
from app.schemas.evaluation import EvalDataset
from app.schemas.groundability import CoverageReport
from app.schemas.requirements import RequirementsDocument
from app.services.optimization.queries import OptimizationQueries
from app.services.reporting.report_generator import ReportInputs, build_report, final_iteration, render_markdown

FINAL_REPORT = "reports/final_report.json"
FINAL_REPORT_MD = "reports/final_report.md"
SCORECARD = "reports/scorecard.json"


def run_final_certification_stage(ctx: JobContext) -> StageResult:
    run_id = ctx.run_id
    settings = ctx.deps.settings
    run = ctx.state.runs.get_or_raise(run_id)
    agents = AgentRepository(ctx.session)
    agent = agents.get_for_run(run_id)
    if agent is None:
        raise ExecutionError("The run has no agent to certify.")

    overview = OptimizationQueries(ctx.session, ctx.artifacts).overview(run_id)
    if overview.outcome is None:
        raise ExecutionError("Stage 08 left no optimization outcome; nothing to certify.")
    outcome = overview.outcome
    definition = AgentDefinition.model_validate(agents.get_version(agent.id, outcome.final_version).definition)
    final = final_iteration(overview.summaries, outcome.final_version)
    final_file = EVAL_ITERATION_TEMPLATE.format(iteration=final.iteration)

    report = build_report(ReportInputs(
        run_id=run_id,
        run={"title": run.title, "brief": run.brief,
             "usage": {"llm_calls": run.llm_calls, "prompt_tokens": run.prompt_tokens,
                       "completion_tokens": run.completion_tokens}},
        requirements=RequirementsDocument.model_validate(ctx.artifacts.read_json(run_id, REQUIREMENTS)),
        coverage=CoverageReport.model_validate(ctx.artifacts.read_json(run_id, COVERAGE_REPORT)),
        definition=definition,
        dataset=EvalDataset.model_validate(ctx.artifacts.read_json(run_id, EVAL_SET)),
        summaries=overview.summaries,
        iterations=overview.iterations,
        outcome=outcome,
        diagnoses=overview.diagnoses,
        final_rows=ctx.artifacts.read_json(run_id, final_file)["results"],
        min_cases=settings.eval_min_cases,
        artifacts={"requirements": REQUIREMENTS, "groundability": COVERAGE_REPORT, "definition": AGENT_DEFINITION,
                   "dataset": EVAL_SET, "evaluations": EVAL_RESULTS, "final_evaluation": final_file,
                   "optimization": OUTCOME, "change_log": CHANGE_LOG},
    ))
    c = report.certification

    ctx.artifacts.write_json(run_id, FINAL_REPORT, report)
    ctx.artifacts.write_text(run_id, FINAL_REPORT_MD, render_markdown(report))
    ctx.artifacts.write_json(run_id, SCORECARD, {
        "run_id": run_id, "agent_id": agent.id, "certification": c.model_dump(mode="json"),
        "initial": report.initial.model_dump(mode="json"), "final": report.final.model_dump(mode="json"),
        "iterations": [line.model_dump(mode="json") for line in report.iterations],
    })

    agent.status = AgentStatus.CERTIFIED if c.status == "certified" else AgentStatus.UNCERTIFIED
    agent.final_score = c.final_score
    run.final_score = c.final_score
    ctx.session.commit()

    failed = [ch.name.replace("_", " ") for ch in c.checks if not ch.passed]
    ctx.state.events.log(
        run_id, "certification_decided",
        f"Agent v{c.final_version} {c.status}: {report.final.passed}/{report.final.total} passed "
        f"({c.final_pass_rate:.0%}), final score {c.final_score:.3f}"
        + (f"; failed checks: {', '.join(failed)}" if failed else "; all certification checks passed"),
        stage=StageKey.FINAL_CERTIFICATION,
        level=EventLevel.INFO if c.status == "certified" else EventLevel.WARNING,
        payload=c.model_dump(mode="json"),
    )
    return StageResult(
        output_artifact=FINAL_REPORT,
        summary=f"{c.status.capitalize()}: v{c.final_version}, {report.final.passed}/{report.final.total} passed, "
                f"score {c.final_score:.2f}",
    )
