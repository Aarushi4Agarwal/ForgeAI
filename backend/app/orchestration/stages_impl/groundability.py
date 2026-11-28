"""Stage 03: Groundability Validation."""

from app.core.exceptions import ExecutionError
from app.models.enums import EventLevel, StageKey
from app.orchestration.context import COVERAGE_REPORT, GROUNDED_SCOPE, REQUIREMENTS, JobContext
from app.orchestration.pipeline import StageResult
from app.schemas.groundability import GroundabilityThresholds, TopicCoverage
from app.schemas.requirements import RequirementsDocument
from app.services.groundability.coverage_analyzer import CoverageAnalyzer
from app.services.groundability.scope_validator import build_grounded_scope
from app.services.ingestion.document_storage import DocumentStorage
from app.services.retrieval.knowledge_base import KnowledgeBaseService
from app.services.retrieval.retriever import Retriever

_LEVEL = {"supported": EventLevel.INFO, "partially_supported": EventLevel.WARNING, "unsupported": EventLevel.WARNING}


def run_groundability_stage(ctx: JobContext) -> StageResult:
    settings = ctx.deps.settings
    run = ctx.state.runs.get_or_raise(ctx.run_id)
    requirements = RequirementsDocument.model_validate(ctx.artifacts.read_json(ctx.run_id, REQUIREMENTS))
    if not run.knowledge_base_id:
        raise ExecutionError("The run has no knowledge base (stage 01 did not record one).")

    knowledge_bases = KnowledgeBaseService(DocumentStorage(settings.uploads_dir), settings.indexes_dir, ctx.deps.embedder)
    kb = knowledge_bases.load(run.knowledge_base_id)
    thresholds = GroundabilityThresholds(
        strong_score=settings.groundability_strong_score,
        weak_score=settings.groundability_weak_score,
        top_k=settings.groundability_top_k,
        evidence_for_verifier=settings.groundability_evidence_for_verifier,
    )

    def log_topic(coverage: TopicCoverage) -> None:
        ctx.state.events.log(
            ctx.run_id, "topic_assessed",
            f"'{coverage.topic}': {coverage.status.replace('_', ' ')} (best score {coverage.best_score:.2f})",
            stage=StageKey.GROUNDABILITY_VALIDATION, level=_LEVEL[coverage.status],
            payload={"decided_by": coverage.decided_by, "documents": coverage.documents},
        )

    analyzer = CoverageAnalyzer(
        kb,
        lambda config: Retriever(kb, ctx.deps.embedder, config),
        ctx.generator(),
        thresholds,
        on_topic=log_topic,
    )
    report = analyzer.analyze(requirements.must_answer_topics)
    scope = build_grounded_scope(requirements, report)
    ctx.artifacts.write_json(ctx.run_id, COVERAGE_REPORT, report)
    ctx.artifacts.write_json(ctx.run_id, GROUNDED_SCOPE, scope)

    summary = report.summary
    if summary.supported == 0 and summary.partially_supported == 0:
        ctx.state.events.log(
            ctx.run_id, "no_grounded_topics",
            "No required topic is supported by the documents; the agent will be able to answer nothing.",
            stage=StageKey.GROUNDABILITY_VALIDATION, level=EventLevel.ERROR,
        )
    return StageResult(
        output_artifact=COVERAGE_REPORT,
        summary=f"{summary.supported} supported, {summary.partially_supported} partial, "
        f"{summary.unsupported} unsupported (coverage {summary.coverage_ratio:.0%})",
    )
