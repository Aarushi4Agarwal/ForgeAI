"""Stage 07 (Failure Diagnosis) and stage 08 (Targeted Optimization)."""

from __future__ import annotations

from app.core.exceptions import ExecutionError
from app.models.agent import AgentVersion
from app.models.base import utcnow
from app.models.enums import EventLevel, FailureCategory, StageKey
from app.models.iteration import OptimizationIteration
from app.orchestration.context import (
    AGENT_DEFINITION,
    AGENT_SYSTEM_PROMPT,
    AGENT_VERSION_TEMPLATE,
    EVAL_RESULTS,
    JobContext,
)
from app.orchestration.pipeline import StageResult
from app.orchestration.stages_impl.evaluation import BASELINE_ITERATION, _agent_and_definition, evaluate_iteration
from app.repositories.agent_repository import AgentRepository
from app.repositories.evaluation_repository import EvaluationRepository
from app.schemas.agent_definition import AgentDefinition
from app.schemas.evaluation import EvaluationSummary
from app.schemas.optimization import Diagnosis, IterationRecord, OptimizationOutcome, StopReason
from app.services.optimization.critic import Critic
from app.services.optimization.failure_classifier import FailedCase, classify
from app.services.optimization.iteration_manager import (
    ACCEPTANCE_RULE,
    MAX_ITERATIONS,
    accepted,
    better,
    calls_needed,
    compare,
    improved,
)
from app.services.optimization.targeted_optimizer import apply_repairs, plan_repairs

DIAGNOSIS_TEMPLATE = "optimization/diagnosis_iteration_{iteration}.json"
ITERATION_TEMPLATE = "optimization/iteration_{iteration}.json"
CHANGE_LOG = "optimization/change_log.json"
OUTCOME = "optimization/outcome.json"

STOP_EXPLANATION: dict[str, str] = {
    "no_failures": "Every case passed the baseline evaluation; nothing to repair.",
    "acceptance_reached": "The acceptance rule is met: " + ACCEPTANCE_RULE + ".",
    "max_iterations": f"The maximum of {MAX_ITERATIONS} optimization iterations was used.",
    "budget_exhausted": "Not enough LLM-call budget left for another full re-evaluation.",
    "no_improvement": "The last iteration did not improve the pass count or the mean score meaningfully.",
    "no_applicable_repair": "Every repair that targets the remaining failures has already been applied.",
}


# --- helpers -------------------------------------------------------------------------


def _summary(ctx: JobContext, iteration: int) -> EvaluationSummary:
    history = ctx.artifacts.read_json(ctx.run_id, EVAL_RESULTS)["iterations"]
    found = next((h for h in history if h["iteration"] == iteration), None)
    if found is None:
        raise ExecutionError(f"No evaluation summary for iteration {iteration}.")
    return EvaluationSummary.model_validate(found)


def _results(ctx: JobContext, iteration: int) -> dict[str, tuple[bool, float]]:
    cases = EvaluationRepository(ctx.session).list_cases(ctx.run_id)
    out = {}
    for case in cases:
        result = next((r for r in case.results if r.iteration == iteration), None)
        if result is not None:
            out[case.case_key] = (result.passed, result.final_score)
    return out


def diagnose(ctx: JobContext, iteration: int, stage: StageKey) -> list[Diagnosis]:
    """Classify (deterministic) and explain (critic LLM) every failed case of an iteration."""
    critic = Critic(ctx.generator())
    diagnoses = []
    for case in EvaluationRepository(ctx.session).list_cases(ctx.run_id):
        result = next((r for r in case.results if r.iteration == iteration), None)
        if result is None or result.passed:
            continue
        if result.deterministic_checks.get("unscored"):
            continue  # the judge failed: there is nothing reliable to diagnose
        failed = FailedCase(
            case_key=case.case_key, category=case.category.value, question=case.question,
            should_refuse=case.should_refuse, expected_sources=case.expected_sources,
            response=result.actual_response, retrieved_evidence=result.retrieved_evidence,
            details=result.deterministic_checks, iteration=iteration,
        )
        diagnosis = critic.explain(classify(failed), expected_behavior=case.expected_behavior,
                                   response=result.actual_response)
        result.failure_category = FailureCategory(diagnosis.category)
        ctx.session.commit()
        diagnoses.append(diagnosis)
        ctx.state.events.log(
            ctx.run_id, "failure_diagnosed",
            f"{case.case_key}: {diagnosis.category.replace('_', ' ')} ({diagnosis.decided_by}); "
            f"repairs: {', '.join(diagnosis.repairs) or 'none'}",
            stage=stage, level=EventLevel.WARNING, payload=diagnosis.model_dump(mode="json"),
        )
    ctx.artifacts.write_json(ctx.run_id, DIAGNOSIS_TEMPLATE.format(iteration=iteration),
                             {"iteration": iteration, "diagnoses": [d.model_dump(mode="json") for d in diagnoses]})
    return diagnoses


def _load_diagnoses(ctx: JobContext, iteration: int) -> list[Diagnosis]:
    data = ctx.artifacts.read_json(ctx.run_id, DIAGNOSIS_TEMPLATE.format(iteration=iteration))
    return [Diagnosis.model_validate(d) for d in data["diagnoses"]]


def _publish_version(ctx: JobContext, definition: AgentDefinition) -> None:
    ctx.artifacts.write_json(ctx.run_id, AGENT_DEFINITION, definition)
    ctx.artifacts.write_text(ctx.run_id, AGENT_SYSTEM_PROMPT, definition.system_prompt + "\n")


# --- stage 07 --------------------------------------------------------------------------


def run_failure_diagnosis_stage(ctx: JobContext) -> StageResult:
    diagnoses = diagnose(ctx, BASELINE_ITERATION, StageKey.FAILURE_DIAGNOSIS)
    if not diagnoses:
        return StageResult(DIAGNOSIS_TEMPLATE.format(iteration=0), "No failed cases to diagnose")
    counts: dict[str, int] = {}
    for d in diagnoses:
        counts[d.category] = counts.get(d.category, 0) + 1
    return StageResult(
        DIAGNOSIS_TEMPLATE.format(iteration=0),
        f"{len(diagnoses)} failed case(s): " + ", ".join(f"{n} {c.replace('_', ' ')}" for c, n in counts.items()),
    )


# --- stage 08 --------------------------------------------------------------------------


def run_targeted_optimization_stage(ctx: JobContext) -> StageResult:
    settings = ctx.deps.settings
    run_id = ctx.run_id
    stage = StageKey.TARGETED_OPTIMIZATION
    agents = AgentRepository(ctx.session)
    agent, baseline_def = _agent_and_definition(ctx)
    case_count = EvaluationRepository(ctx.session).count_cases(run_id)

    baseline = _summary(ctx, BASELINE_ITERATION)
    diagnoses = _load_diagnoses(ctx, BASELINE_ITERATION)
    prev_summary, prev_results, prev_def = baseline, _results(ctx, BASELINE_ITERATION), baseline_def
    best_summary, best_version, best_diagnoses = baseline, baseline_def.version, diagnoses
    applied: set[str] = set()
    change_log = []
    stop: StopReason | None = None
    iterations_run = 0

    for number in range(1, MAX_ITERATIONS + 1):
        if not diagnoses and prev_summary.failed == 0:
            stop = "no_failures" if number == 1 else "acceptance_reached"
            break
        if accepted(prev_summary, diagnoses):
            stop = "acceptance_reached"
            break
        run = ctx.state.runs.get_or_raise(run_id)
        if settings.max_llm_calls_per_run - run.llm_calls < calls_needed(case_count, len(diagnoses)):
            stop = "budget_exhausted"
            break
        plan = plan_repairs(diagnoses, applied)
        if not plan:
            stop = "no_applicable_repair"
            break

        started = utcnow()
        new_def, changes = apply_repairs(prev_def, plan, diagnoses)
        agent.versions.append(AgentVersion(version=new_def.version, definition=new_def.model_dump(mode="json"),
                                           system_prompt=new_def.system_prompt, change_summary=new_def.change_summary))
        agent.current_version = new_def.version
        ctx.session.commit()
        ctx.artifacts.write_json(run_id, AGENT_VERSION_TEMPLATE.format(version=new_def.version), new_def)
        _publish_version(ctx, new_def)
        for change in changes:
            ctx.state.events.log(
                run_id, "repair_applied",
                f"Iteration {number}: {change.repair_id} on {change.component}, for {', '.join(change.addresses)}",
                stage=stage, payload=change.model_dump(mode="json"),
            )

        summary = evaluate_iteration(ctx, number, stage)
        results = _results(ctx, number)
        comparison = compare(prev_results, results)
        did_improve = improved(prev_summary, summary)
        for change in changes:
            change_log.append({**change.model_dump(mode="json"), "iteration": number,
                               "agent_version": new_def.version, "score_before": prev_summary.mean_score,
                               "score_after": summary.mean_score, "pass_rate_before": prev_summary.pass_rate,
                               "pass_rate_after": summary.pass_rate})
        record = IterationRecord(
            number=number, agent_version_before=prev_def.version, agent_version_after=new_def.version,
            failures_analyzed=[d.case_key for d in diagnoses],
            classifications={d.case_key: d.category for d in diagnoses}, changes=changes,
            score_before=prev_summary.mean_score, score_after=summary.mean_score,
            pass_rate_before=prev_summary.pass_rate, pass_rate_after=summary.pass_rate,
            newly_passing=comparison.newly_passing, newly_failing=comparison.newly_failing,
            remaining_failures=comparison.remaining_failures, improved=did_improve,
            case_scores=comparison.case_scores, started_at=started, completed_at=utcnow(),
        )
        ctx.session.add(OptimizationIteration(
            run_id=run_id, number=number, agent_version_before=record.agent_version_before,
            agent_version_after=record.agent_version_after, score_before=record.score_before,
            score_after=record.score_after, failures_analyzed=record.failures_analyzed,
            classifications=dict(record.classifications), changes=[c.model_dump(mode="json") for c in changes],
            newly_passing=record.newly_passing, newly_failing=record.newly_failing,
            remaining_failures=record.remaining_failures, completed_at=record.completed_at,
        ))
        ctx.session.commit()
        ctx.artifacts.write_json(run_id, ITERATION_TEMPLATE.format(iteration=number), record)
        ctx.artifacts.write_json(run_id, CHANGE_LOG, {"run_id": run_id, "changes": change_log})
        iterations_run = number
        regressions = f"; regressions: {', '.join(comparison.newly_failing)}" if comparison.newly_failing else ""
        ctx.state.events.log(
            run_id, "iteration_completed",
            f"Iteration {number} (v{prev_def.version} -> v{new_def.version}): {prev_summary.passed}/{prev_summary.total} -> "
            f"{summary.passed}/{summary.total} passed, mean {prev_summary.mean_score:.3f} -> {summary.mean_score:.3f}; "
            f"newly passing: {', '.join(comparison.newly_passing) or 'none'}{regressions}",
            stage=stage, level=EventLevel.WARNING if comparison.newly_failing else EventLevel.INFO,
            payload=record.model_dump(mode="json"),
        )

        diagnoses = diagnose(ctx, number, stage)
        applied |= set(plan)
        if better(summary, best_summary):
            best_summary, best_version, best_diagnoses = summary, new_def.version, diagnoses
        if not did_improve:
            stop = "no_improvement"
            break
        prev_summary, prev_results, prev_def = summary, results, new_def

    if stop is None:
        stop = "acceptance_reached" if accepted(prev_summary, diagnoses) else "max_iterations"

    # Ship the best evaluated version, never a regression.
    if agent.current_version != best_version:
        agent.current_version = best_version
        ctx.session.commit()
        _publish_version(ctx, AgentDefinition.model_validate(agents.get_version(agent.id, best_version).definition))
        ctx.state.events.log(run_id, "version_restored",
                             f"Kept v{best_version}: later versions did not evaluate better.", stage=stage,
                             level=EventLevel.WARNING)

    outcome = OptimizationOutcome(
        run_id=run_id, agent_id=agent.id, stop_reason=stop, stop_explanation=STOP_EXPLANATION[stop],
        iterations_run=iterations_run, baseline_version=baseline_def.version, final_version=best_version,
        baseline=baseline, final=best_summary, accepted=accepted(best_summary, best_diagnoses),
        acceptance_rule=ACCEPTANCE_RULE, change_log=change_log,
    )
    ctx.artifacts.write_json(run_id, OUTCOME, outcome)
    ctx.state.events.log(
        run_id, "optimization_completed",
        f"Stopped: {STOP_EXPLANATION[stop]} Final v{best_version}: {best_summary.passed}/{best_summary.total} passed, "
        f"mean {best_summary.mean_score:.3f} (baseline {baseline.passed}/{baseline.total}, {baseline.mean_score:.3f}); "
        f"{'accepted' if outcome.accepted else 'not accepted'}.",
        stage=stage, level=EventLevel.INFO if outcome.accepted else EventLevel.WARNING,
    )
    return StageResult(
        OUTCOME,
        f"{iterations_run} iteration(s), stopped: {stop.replace('_', ' ')}; v{best_version} "
        f"{best_summary.passed}/{best_summary.total} passed (baseline {baseline.passed}/{baseline.total})",
    )
