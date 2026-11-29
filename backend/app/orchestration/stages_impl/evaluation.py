"""Stage 05 (Evaluation Generation) and stage 06 (Automated Evaluation)."""

from __future__ import annotations

from app.core.exceptions import ExecutionError, LLMOutputError
from app.models.agent import Agent
from app.models.base import utcnow
from app.models.enums import EvalCategory, EventLevel, StageKey
from app.models.evaluation import EvaluationCase, EvaluationResult
from app.orchestration.context import (
    COVERAGE_REPORT,
    EVAL_ITERATION_TEMPLATE,
    EVAL_PROGRESS,
    EVAL_RESULTS,
    EVAL_SET,
    JobContext,
)
from app.orchestration.pipeline import StageResult
from app.repositories.agent_repository import AgentRepository
from app.repositories.evaluation_repository import EvaluationRepository
from app.schemas.agent_definition import AgentDefinition
from app.schemas.evaluation import CaseScore, EvalCase, EvaluationProgress, EvaluationSummary, RejectedCase
from app.schemas.groundability import CoverageReport
from app.schemas.retrieval import RetrievalConfig
from app.services.evaluation.deterministic_checks import is_clean_refusal, run_checks
from app.services.evaluation.eval_generator import EvalGenerator, EvalInputs
from app.services.evaluation.judge import Judge, JudgeInput
from app.services.evaluation.scorer import score_answer_case, score_refusal_case
from app.services.evaluation.summary import ScoredCase, summarise
from app.services.ingestion.document_storage import DocumentStorage
from app.services.retrieval.knowledge_base import KnowledgeBase, KnowledgeBaseService
from app.services.retrieval.retriever import Retriever
from app.services.runtime.agent_executor import AgentAnswer, AgentExecutor
from app.services.runtime.agent_loader import AgentLoader, RuntimeSettings
from app.services.tools.registry import ToolRegistry

BASELINE_ITERATION = 0
CATEGORY_LABELS = {
    EvalCategory.ANSWERABLE: "Answerable",
    EvalCategory.EDGE_CASE: "Edge",
    EvalCategory.MULTI_DOCUMENT: "Multi-document",
    EvalCategory.AMBIGUOUS: "Ambiguous",
    EvalCategory.OUT_OF_SCOPE: "Out-of-scope",
}


def _agent_and_definition(ctx: JobContext) -> tuple[Agent, AgentDefinition]:
    agents = AgentRepository(ctx.session)
    agent = agents.get_for_run(ctx.run_id)
    if agent is None:
        raise ExecutionError("The run has no agent (stage 04 did not create one).")
    stored = agents.get_version(agent.id)
    return agent, AgentDefinition.model_validate(stored.definition)


def _knowledge_base(ctx: JobContext, definition: AgentDefinition) -> KnowledgeBase:
    settings = ctx.deps.settings
    service = KnowledgeBaseService(DocumentStorage(settings.uploads_dir), settings.indexes_dir, ctx.deps.embedder)
    return service.load(definition.knowledge_base.knowledge_base_id)


# --- stage 05 --------------------------------------------------------------------


def run_evaluation_generation_stage(ctx: JobContext) -> StageResult:
    settings = ctx.deps.settings
    run_id = ctx.run_id
    evaluations = EvaluationRepository(ctx.session)
    if evaluations.count_cases(run_id):
        raise ExecutionError("Evaluation cases already exist for this run; they are never regenerated.")
    run = ctx.state.runs.get_or_raise(run_id)
    _, definition = _agent_and_definition(ctx)
    kb = _knowledge_base(ctx, definition)
    report = (CoverageReport.model_validate(ctx.artifacts.read_json(run_id, COVERAGE_REPORT))
              if ctx.artifacts.exists(run_id, COVERAGE_REPORT) else None)

    quotas = {
        EvalCategory.ANSWERABLE: settings.eval_answerable_cases,
        EvalCategory.EDGE_CASE: settings.eval_edge_cases,
        EvalCategory.MULTI_DOCUMENT: settings.eval_multi_document_cases,
        EvalCategory.AMBIGUOUS: settings.eval_ambiguous_cases,
        EvalCategory.OUT_OF_SCOPE: settings.eval_out_of_scope_cases,
    }
    ctx.state.events.log(
        run_id, "evaluation_plan",
        f"Generating {sum(quotas.values())} test cases (minimum {settings.eval_min_cases}) from "
        f"{kb.manifest.chunk_count} passages.",
        stage=StageKey.EVALUATION_GENERATION, payload={k.value: v for k, v in quotas.items()},
    )
    top1 = Retriever(kb, ctx.deps.embedder, RetrievalConfig(top_k=1, min_score=0.0))

    def best_score(question: str) -> float:
        results = top1.retrieve(question)
        return results[0].score if results else 0.0

    def on_case(case: EvalCase) -> None:
        source = f" from {', '.join(s.filename for s in case.expected_sources)}" if case.expected_sources else ""
        ctx.state.events.log(
            run_id, "case_generated", f"{CATEGORY_LABELS[case.category]} case{source}: {case.question[:120]}",
            stage=StageKey.EVALUATION_GENERATION,
        )

    def on_reject(rejected: RejectedCase) -> None:
        ctx.state.events.log(
            run_id, "case_rejected", f"Rejected a {CATEGORY_LABELS[rejected.category].lower()} draft: {rejected.reason[:200]}",
            stage=StageKey.EVALUATION_GENERATION, level=EventLevel.WARNING, payload=rejected.model_dump(mode="json"),
        )

    dataset = EvalGenerator(
        ctx.generator(),
        chunks=kb.store.chunks,
        embedder=ctx.deps.embedder,
        best_score=best_score,
        quotas=quotas,
        min_cases=settings.eval_min_cases,
        weak_score=settings.groundability_weak_score,
        on_case=on_case,
        on_reject=on_reject,
    ).generate(EvalInputs(run_id=run_id, brief=run.brief, definition=definition, coverage_report=report))

    evaluations.add_cases([
        EvaluationCase(
            run_id=run_id, case_key=c.case_key, category=c.category, question=c.question,
            expected_behavior=c.expected_behavior, expected_answer=c.expected_answer,
            expected_facts=c.expected_facts, expected_sources=[s.model_dump() for s in c.expected_sources],
            should_refuse=c.should_refuse,
        )
        for c in dataset.cases
    ])
    ctx.session.commit()
    ctx.artifacts.write_json(run_id, EVAL_SET, dataset)

    counts = ", ".join(f"{n} {k.replace('_', ' ')}" for k, n in dataset.counts.items() if n)
    return StageResult(
        output_artifact=EVAL_SET,
        summary=f"{len(dataset.cases)} cases ({counts}); {len(dataset.rejected)} drafts rejected",
    )


# --- stage 06 --------------------------------------------------------------------


def _evidence(answer: AgentAnswer, cited: list[int], expected_chunks: set[str]) -> list[dict]:
    return [
        {
            "n": n, "rank": p.rank, "score": p.score, "chunk_id": p.chunk_id, "document_id": p.document_id,
            "filename": p.filename, "location": p.location, "text": p.text,
            "cited": n in cited, "expected": p.chunk_id in expected_chunks,
        }
        for n, p in enumerate(answer.passages, start=1)
    ]


def _unscored(reason: str) -> CaseScore:
    return CaseScore(groundedness=None, correctness=None, citation_score=None, completeness=None,
                     refusal_correct=False, final_score=0.0, passed=False,
                     reasons=[f"Unscored: {reason} Counted as failed with score 0; no score was guessed."])


def run_automated_evaluation_stage(ctx: JobContext) -> StageResult:
    """Stage 06: baseline evaluation (iteration 0) of the agent's current version."""
    summary = evaluate_iteration(ctx, BASELINE_ITERATION, StageKey.AUTOMATED_EVALUATION)
    unscored = f"; {summary.unscored} unscored" if summary.unscored else ""
    return StageResult(
        output_artifact=EVAL_RESULTS,
        summary=f"{summary.passed}/{summary.total} passed ({summary.pass_rate:.0%}), mean score "
        f"{summary.mean_score:.2f}{unscored}",
    )


def evaluate_iteration(ctx: JobContext, iteration: int, stage: StageKey) -> EvaluationSummary:
    """Answer and score every case with the agent's *current* version; append results for ``iteration``.

    Used by stage 06 (iteration 0) and by stage 08 after each targeted repair (1..3).
    """
    settings = ctx.deps.settings
    run_id = ctx.run_id
    evaluations = EvaluationRepository(ctx.session)
    if evaluations.results(run_id, iteration):
        raise ExecutionError(f"Iteration {iteration} has already been evaluated; results are append-only.")
    cases = evaluations.list_cases(run_id)
    if not cases:
        raise ExecutionError("There are no evaluation cases to run (stage 05 produced none).")
    agent, definition = _agent_and_definition(ctx)
    runtime_settings = RuntimeSettings.from_settings(settings)
    loader = AgentLoader(DocumentStorage(settings.uploads_dir), settings.indexes_dir, ctx.deps.embedder, runtime_settings)
    executor = AgentExecutor(loader.load(definition), ctx.deps.embedder, ctx.generator(), ToolRegistry(),
                             runtime_settings)
    judge = Judge(ctx.generator(model=settings.judge_model), agent_model=settings.llm_model)
    total = len(cases)
    started = utcnow()

    def progress(phase: str, done: int) -> None:
        ctx.artifacts.write_json(run_id, EVAL_PROGRESS,
                                 EvaluationProgress(phase=phase, done=done, total=total, iteration=iteration))

    ctx.state.events.log(
        run_id, "evaluation_started",
        f"Evaluating agent v{definition.version} on {total} cases (iteration {iteration}); judge model "
        f"{judge.model}{' (same as agent: identity hidden, order shuffled)' if judge.model == settings.llm_model else ''}.",
        stage=stage, payload={"cases": total, "agent_version": definition.version, "judge_model": judge.model},
    )

    # Phase 1: all answers first. Consecutive calls share the agent's system
    # prompt, so Ollama can reuse its cached prompt prefix (much faster on CPU).
    progress("answering", 0)
    answers: list[AgentAnswer] = []
    for i, case in enumerate(cases, start=1):
        answer = executor.answer(case.question)
        answers.append(answer)
        progress("answering", i)
        ctx.state.events.log(
            run_id, "case_answered",
            f"{case.case_key} answered ({i}/{total}) in {answer.duration_ms / 1000:.1f}s using {len(answer.passages)} passages",
            stage=stage,
        )

    # Phase 2: checks, judge, score, persist one result per case.
    progress("judging", 0)
    scored: list[ScoredCase] = []
    rows: list[dict] = []
    for i, (case, answer) in enumerate(zip(cases, answers), start=1):
        checks = run_checks(
            question=case.question, response=answer.response, passages=answer.passages,
            expected_facts=case.expected_facts, expected_sources=case.expected_sources, definition=definition,
        )
        judge_record = None
        judge_error = None
        verdict = None
        fact_verdicts = [""] * len(case.expected_facts)
        if not (case.should_refuse and is_clean_refusal(checks)):
            try:
                outcome = judge.judge(JudgeInput(
                    case_key=case.case_key, iteration=iteration, question=case.question, response=answer.response,
                    passages=answer.passages, expected_facts=case.expected_facts, agent_name=definition.name,
                ))
                verdict, fact_verdicts = outcome.verdict, outcome.fact_verdicts
                judge_record = {**verdict.model_dump(), "fact_verdicts": fact_verdicts,
                                "bias_controls": outcome.bias_controls, "prompt_version": outcome.prompt_version}
            except LLMOutputError as exc:
                judge_error = exc.message

        if judge_error:
            score = _unscored(f"the judge failed ({judge_error}).")
        elif case.should_refuse:
            score = score_refusal_case(checks, verdict)
        else:
            assert verdict is not None
            score = score_answer_case(case.category, checks, verdict, fact_verdicts,
                                      pass_threshold=settings.eval_case_pass_threshold,
                                      citation_required=definition.citation_policy.required)

        expected_chunks = {s["chunk_id"] for s in case.expected_sources}
        valid_markers = [m for m in checks.citation_markers if m not in checks.invalid_citations]
        details = {
            "checks": checks.as_dict(),
            "judge": judge_record,
            "judge_error": judge_error,
            "unscored": judge_error is not None,
            "score_reasons": score.reasons,
            "agent": {"model": answer.model, "prompt_version": answer.prompt_version,
                      "duration_ms": answer.duration_ms, "completion_tokens": answer.completion_tokens},
            # What the runtime decided around the model: guard, tools, output contract.
            "runtime": answer.trace.model_dump(mode="json", include={
                "guard", "tool_plan", "tool_calls", "contract", "contract_satisfied", "repaired", "retrieval_query"}),
        }
        rationale = verdict.rationale if verdict else judge_error or "Not judged: short, unambiguous refusal (deterministic)."
        evaluations.add_result(EvaluationResult(
            case_id=case.id, run_id=run_id, iteration=iteration, agent_version=definition.version,
            actual_response=answer.response, retrieved_evidence=_evidence(answer, valid_markers, expected_chunks),
            groundedness=score.groundedness, correctness=score.correctness, citation_score=score.citation_score,
            completeness=score.completeness, refusal_correct=score.refusal_correct, final_score=score.final_score,
            passed=score.passed, failure_category=None, judge_rationale=rationale, deterministic_checks=details,
        ))
        ctx.session.commit()
        scored.append(ScoredCase(case.category, score, unscored=judge_error is not None))
        rows.append({"case_key": case.case_key, "category": case.category.value, "question": case.question,
                     "response": answer.response, **score.model_dump(), "details": details})
        progress("judging", i)
        ctx.state.events.log(
            run_id, "case_evaluated",
            f"{case.case_key} {'passed' if score.passed else 'failed'} ({score.final_score:.2f}): {score.reasons[0]}",
            stage=stage, level=EventLevel.INFO if score.passed else EventLevel.WARNING,
            payload={"case_key": case.case_key, "final_score": score.final_score, "passed": score.passed},
        )

    summary = summarise(
        scored, iteration=iteration, agent_version=definition.version,
        case_pass_threshold=settings.eval_case_pass_threshold, acceptance_pass_rate=settings.eval_acceptance_pass_rate,
        agent_model=settings.llm_model, judge_model=judge.model, started_at=started, finished_at=utcnow(),
    )
    if iteration == BASELINE_ITERATION:
        ctx.state.runs.get_or_raise(run_id).initial_score = summary.mean_score
        ctx.session.commit()

    ctx.artifacts.write_json(run_id, EVAL_ITERATION_TEMPLATE.format(iteration=iteration),
                             {"summary": summary.model_dump(mode="json"), "results": rows})
    history = ctx.artifacts.read_json(run_id, EVAL_RESULTS)["iterations"] if ctx.artifacts.exists(run_id, EVAL_RESULTS) else []
    history = [h for h in history if h["iteration"] != iteration] + [summary.model_dump(mode="json")]
    ctx.artifacts.write_json(run_id, EVAL_RESULTS, {"run_id": run_id, "agent_id": agent.id, "iterations": history})
    progress("done", total)

    ctx.state.events.log(
        run_id, "evaluation_completed",
        f"Iteration {iteration}: {summary.passed}/{summary.total} passed ({summary.pass_rate:.0%}), "
        f"mean score {summary.mean_score:.2f}; target pass rate {summary.acceptance_pass_rate:.0%} "
        f"{'met' if summary.meets_acceptance else 'not met'}.",
        stage=stage, level=EventLevel.INFO if summary.meets_acceptance else EventLevel.WARNING,
        payload=summary.model_dump(mode="json"),
    )
    return summary
