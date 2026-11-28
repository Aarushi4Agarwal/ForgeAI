"""Factory orchestration: intake phase (stages 01-02) with a human checkpoint.

Request side (``FactoryService``, fast, runs inside an HTTP request):
    start           validate -> create run -> reference documents -> job "intake"
    submit_answers  validate answers -> job "requirements"
    approve         human checkpoint: approve (optionally edited) requirements

Worker side (``run_intake_job`` / ``run_requirements_job``, slow, background):
    intake          01 Document Inspection -> 02 Requirements Analysis (questions)
    requirements    02 (continued): requirements draft -> AWAITING_APPROVAL

Run status during intake:
    CREATED --intake--> INTERVIEWING --answers--> (requirements job) -->
    AWAITING_APPROVAL --approve--> RUNNING --> job "pipeline" (stages 03+, see pipeline.py)

``run.active_job`` is set while a job owns the run, so the UI can show real
progress and concurrent jobs on the same run are rejected (run isolation).
Any failure inside a job fails the running stage and the run with a
readable reason. Nothing is retried silently or skipped.
"""

from __future__ import annotations

import shutil
from pathlib import PurePath

from sqlalchemy.orm import Session

from app.core.exceptions import ConflictError, ValidationFailedError
from app.core.logging import get_logger
from app.models.base import utcnow
from app.models.enums import DocumentStatus, RunStatus, StageKey
from app.models.factory_run import FactoryRun
from app.orchestration.context import (
    APPROVAL,
    COVERAGE_REPORT,
    DOCUMENT_DIGEST,
    GROUNDED_SCOPE,
    DOCUMENT_MANIFEST,
    INTERVIEW,
    JOB_INTAKE,
    JOB_PIPELINE,
    JOB_REQUIREMENTS,
    REQUIREMENTS,
    REQUIREMENTS_DRAFT,
    FactoryDeps,
    JobContext,
    job_context,
)
from app.orchestration.jobs import JobRunner
from app.orchestration.pipeline import next_stage_with_handler, run_pipeline_job
from app.orchestration.state_manager import RunStateManager
from app.repositories.document_repository import DocumentRepository
from app.schemas.groundability import CoverageReport, GroundabilityState, GroundedScope
from app.schemas.requirements import (
    AnswerSubmission,
    ApprovalRecord,
    ApprovalRequest,
    Interview,
    InterviewState,
    RequirementsDocument,
    RequirementsDraft,
    RequirementsState,
    StartFactoryRequest,
)
from app.services.ingestion.document_storage import DocumentStorage
from app.services.interview.document_digest import DigestInput, build_document_digest
from app.services.interview.interviewer import Interviewer, validate_answers
from app.services.interview.requirements_builder import RequirementsBuilder, changed_fields, normalize_requirements
from app.services.llm.readiness import ensure_llm_ready
from app.services.reporting.artifact_manager import ArtifactManager
from app.services.retrieval.knowledge_base import KnowledgeBaseService

logger = get_logger(__name__)

# =============================================================================
# Request side
# =============================================================================


class FactoryService:
    def __init__(self, session: Session, deps: FactoryDeps, runner: JobRunner) -> None:
        self.session = session
        self.deps = deps
        self.runner = runner
        self.artifacts = ArtifactManager(deps.settings.runs_dir)
        self.state = RunStateManager(session, self.artifacts)
        self.documents = DocumentRepository(session)

    def _run(self, run_id: str) -> FactoryRun:
        return self.state.runs.get_or_raise(run_id)

    def _claim(self, run: FactoryRun, job: str) -> None:
        if run.active_job:
            raise ConflictError(f"Run is busy with '{run.active_job}'. Wait for it to finish.")
        run.active_job = job
        self.session.commit()

    # --- start ---------------------------------------------------------------

    def start(self, request: StartFactoryRequest) -> FactoryRun:
        ensure_llm_ready(self.deps.llm, self.deps.settings.llm_model)
        document_ids = list(dict.fromkeys(request.document_ids))
        documents = [self.documents.get_or_raise(doc_id) for doc_id in document_ids]
        unusable = [d.filename for d in documents if d.status != DocumentStatus.PROCESSED]
        if unusable:
            raise ValidationFailedError(
                "Only successfully processed documents can be used.", details={"documents": unusable}
            )

        run = self.state.create_run(request.brief, request.title)
        self.documents.attach_to_run(document_ids, run)
        self._claim(run, JOB_INTAKE)
        self.state.events.log(
            run.id, "documents_attached", f"{len(documents)} document(s) attached",
            payload={"documents": [d.filename for d in documents]},
        )
        self.runner.submit(run.id, JOB_INTAKE, lambda: run_intake_job(self.deps, run.id))
        return run

    # --- interview -----------------------------------------------------------

    def interview_state(self, run_id: str) -> InterviewState:
        run = self._run(run_id)
        if self.artifacts.exists(run_id, INTERVIEW):
            interview = Interview.model_validate(self.artifacts.read_json(run_id, INTERVIEW))
            return InterviewState(status="answered" if interview.answered_at else "awaiting_answers", interview=interview)
        return InterviewState(status="generating" if run.active_job == JOB_INTAKE else "not_started")

    def submit_answers(self, run_id: str, submission: AnswerSubmission) -> FactoryRun:
        run = self._run(run_id)
        state = self.interview_state(run_id)
        if run.status != RunStatus.INTERVIEWING or state.status != "awaiting_answers" or run.active_job:
            raise ConflictError("This run is not waiting for interview answers.", details={"status": run.status.value})
        ensure_llm_ready(self.deps.llm, self.deps.settings.llm_model)

        interview = state.interview
        assert interview is not None
        interview.answers = validate_answers(interview, submission)
        interview.answered_at = utcnow()
        self.artifacts.write_json(run_id, INTERVIEW, interview)
        skipped = sum(a.skipped for a in interview.answers)
        self.state.events.log(
            run_id, "interview_answered",
            f"Interview completed: {len(interview.answers) - skipped} answered, {skipped} skipped",
            stage=StageKey.REQUIREMENTS_ANALYSIS,
        )
        self._claim(run, JOB_REQUIREMENTS)
        self.runner.submit(run_id, JOB_REQUIREMENTS, lambda: run_requirements_job(self.deps, run_id))
        return run

    # --- requirements & approval ---------------------------------------------

    def requirements_state(self, run_id: str) -> RequirementsState:
        run = self._run(run_id)
        draft = (
            RequirementsDraft.model_validate(self.artifacts.read_json(run_id, REQUIREMENTS_DRAFT))
            if self.artifacts.exists(run_id, REQUIREMENTS_DRAFT) else None
        )
        if self.artifacts.exists(run_id, REQUIREMENTS):
            return RequirementsState(
                status="approved", draft=draft,
                approved=RequirementsDocument.model_validate(self.artifacts.read_json(run_id, REQUIREMENTS)),
                approval=ApprovalRecord.model_validate(self.artifacts.read_json(run_id, APPROVAL)),
            )
        if draft is not None:
            return RequirementsState(status="draft", draft=draft)
        return RequirementsState(status="generating" if run.active_job == JOB_REQUIREMENTS else "not_started")

    def approve(self, run_id: str, request: ApprovalRequest) -> FactoryRun:
        """Human approval checkpoint: nothing downstream runs without it."""
        run = self._run(run_id)
        if run.status != RunStatus.AWAITING_APPROVAL or run.active_job:
            raise ConflictError("This run is not awaiting requirements approval.", details={"status": run.status.value})
        draft = RequirementsDraft.model_validate(self.artifacts.read_json(run_id, REQUIREMENTS_DRAFT))

        # Reviewer edits go through the same normalisation rules as LLM output.
        approved, notes = normalize_requirements(request.requirements)
        changes = changed_fields(draft.requirements, approved)
        record = ApprovalRecord(approved_at=utcnow(), edited=bool(changes), changed_fields=changes)
        self.artifacts.write_json(run_id, REQUIREMENTS, approved)
        self.artifacts.write_json(run_id, APPROVAL, record)

        stage = StageKey.REQUIREMENTS_ANALYSIS
        for note in notes:
            self.state.events.log(run_id, "requirements_normalized", note, stage=stage)
        self.state.events.log(
            run_id, "requirements_approved",
            "Requirements approved" + (f" with edits to: {', '.join(changes)}" if changes else " without edits"),
            stage=stage, payload=record.model_dump(mode="json"),
        )
        self.state.complete_stage(
            run_id, stage, output_artifact=REQUIREMENTS,
            summary=f"{approved.agent_name}: {len(approved.must_answer_topics)} answer topics, "
            f"{len(approved.must_refuse_topics)} refusal topics",
        )
        self.state.transition_run(run_id, RunStatus.RUNNING)
        self._start_pipeline(run)
        return run

    def groundability_state(self, run_id: str) -> GroundabilityState:
        run = self._run(run_id)
        if self.artifacts.exists(run_id, COVERAGE_REPORT):
            return GroundabilityState(
                status="ready",
                report=CoverageReport.model_validate(self.artifacts.read_json(run_id, COVERAGE_REPORT)),
                scope=GroundedScope.model_validate(self.artifacts.read_json(run_id, GROUNDED_SCOPE)),
            )
        running = run.current_stage == StageKey.GROUNDABILITY_VALIDATION and run.active_job == JOB_PIPELINE
        return GroundabilityState(status="running" if running else "not_started")

    def resume(self, run_id: str) -> FactoryRun:
        """Continue a RUNNING run whose pipeline paused (e.g. after an upgrade)."""
        run = self._run(run_id)
        if run.status != RunStatus.RUNNING or run.active_job:
            raise ConflictError("Only an idle, running pipeline can be resumed.", details={"status": run.status.value})
        if next_stage_with_handler(run) is None:
            raise ConflictError("No pending stage is implemented in this build; nothing to resume.")
        self._start_pipeline(run)
        return run

    def _start_pipeline(self, run: FactoryRun) -> None:
        self._claim(run, JOB_PIPELINE)
        self.runner.submit(run.id, JOB_PIPELINE, lambda: run_pipeline_job(self.deps, run.id))


# =============================================================================
# Worker side
# =============================================================================


def _unique_name(name: str, used: set[str]) -> str:
    stem, suffix = PurePath(name).stem, PurePath(name).suffix
    candidate, counter = name, 2
    while candidate.lower() in used:
        candidate, counter = f"{stem} ({counter}){suffix}", counter + 1
    used.add(candidate.lower())
    return candidate


def _inspect_documents(ctx: JobContext) -> None:
    """Stage 01: snapshot documents into the run and build the knowledge base."""
    run_id, settings = ctx.run_id, ctx.deps.settings
    documents = DocumentRepository(ctx.session).list_for_run(run_id)
    if not documents:
        raise ValidationFailedError("The run has no documents.")

    used: set[str] = set()
    manifest = []
    for document in documents:
        stored_as = _unique_name(document.filename, used)
        shutil.copyfile(document.storage_path, ctx.artifacts.path(run_id, f"input/documents/{stored_as}"))
        manifest.append({
            "document_id": document.id, "filename": document.filename, "stored_as": stored_as,
            "file_type": document.file_type.value, "sha256": document.sha256, "size_bytes": document.size_bytes,
            "chunk_count": document.chunk_count, "extraction_meta": document.extraction_meta,
        })

    storage = DocumentStorage(settings.uploads_dir)
    knowledge_bases = KnowledgeBaseService(storage, settings.indexes_dir, ctx.deps.embedder)
    kb, reused = knowledge_bases.get_or_build(documents, ctx.deps.chunking())
    ctx.artifacts.write_json(run_id, DOCUMENT_MANIFEST, {"knowledge_base": kb.manifest, "documents": manifest})

    run = ctx.state.runs.get_or_raise(run_id)
    run.knowledge_base_id = kb.kb_id
    ctx.session.commit()
    ctx.state.complete_stage(
        run_id, StageKey.DOCUMENT_INSPECTION, output_artifact=DOCUMENT_MANIFEST,
        summary=f"{len(documents)} documents, {kb.manifest.chunk_count} chunks indexed "
        f"({kb.kb_id}, {'reused' if reused else 'built'})",
    )

    digest_inputs = [
        DigestInput(d.filename, d.file_type.value, d.extraction_meta, storage.load_extraction(d.id)) for d in documents
    ]
    digest = build_document_digest(
        digest_inputs, per_document_chars=settings.digest_chars_per_document, max_chars=settings.digest_max_chars
    )
    ctx.artifacts.write_text(run_id, DOCUMENT_DIGEST, digest)
    ctx.extra["document_count"] = len(documents)


def run_intake_job(deps: FactoryDeps, run_id: str) -> None:
    with job_context(deps, run_id, JOB_INTAKE) as ctx:
        ctx.stage = StageKey.DOCUMENT_INSPECTION
        ctx.state.start_stage(run_id, ctx.stage)
        _inspect_documents(ctx)

        ctx.state.transition_run(run_id, RunStatus.INTERVIEWING)
        ctx.stage = StageKey.REQUIREMENTS_ANALYSIS
        ctx.state.start_stage(run_id, ctx.stage)
        run = ctx.state.runs.get_or_raise(run_id)
        interviewer = Interviewer(ctx.generator(), max_questions=deps.settings.max_interview_questions)
        interview = interviewer.generate(
            run.brief, ctx.artifacts.read_text(run_id, DOCUMENT_DIGEST), ctx.extra["document_count"]
        )
        ctx.artifacts.write_json(run_id, INTERVIEW, interview)
        ctx.state.events.log(
            run_id, "interview_ready", f"Interviewer asked {len(interview.questions)} clarification question(s)",
            stage=ctx.stage, payload={"essential": sum(q.essential for q in interview.questions)},
        )

        if not interview.questions:  # nothing to clarify: go straight to requirements
            interview.answered_at = utcnow()
            ctx.artifacts.write_json(run_id, INTERVIEW, interview)
            _build_requirements(ctx)


def run_requirements_job(deps: FactoryDeps, run_id: str) -> None:
    with job_context(deps, run_id, JOB_REQUIREMENTS) as ctx:
        ctx.stage = StageKey.REQUIREMENTS_ANALYSIS
        _build_requirements(ctx)


def _build_requirements(ctx: JobContext) -> None:
    run_id = ctx.run_id
    run = ctx.state.runs.get_or_raise(run_id)
    interview = Interview.model_validate(ctx.artifacts.read_json(run_id, INTERVIEW))
    document_count = len(DocumentRepository(ctx.session).list_for_run(run_id))
    draft = RequirementsBuilder(ctx.generator()).build(
        run.brief, ctx.artifacts.read_text(run_id, DOCUMENT_DIGEST), document_count, interview
    )
    ctx.artifacts.write_json(run_id, REQUIREMENTS_DRAFT, draft)
    ctx.state.events.log(
        run_id, "requirements_drafted",
        f"Requirements drafted for '{draft.requirements.agent_name}'. Awaiting human approval.",
        stage=StageKey.REQUIREMENTS_ANALYSIS,
        payload={"normalization_notes": draft.normalization_notes},
    )
    ctx.state.transition_run(run_id, RunStatus.AWAITING_APPROVAL)
