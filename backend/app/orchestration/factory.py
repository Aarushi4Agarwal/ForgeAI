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
    AWAITING_APPROVAL --approve--> RUNNING

``run.active_job`` is set while a job owns the run, so the UI can show real
progress and concurrent jobs on the same run are rejected (run isolation).
Any failure inside a job fails the running stage and the run with a
readable reason. Nothing is retried silently or skipped.
"""

from __future__ import annotations

import shutil
from collections.abc import Callable, Iterator
from contextlib import contextmanager
from dataclasses import dataclass, field
from pathlib import PurePath

from sqlalchemy.orm import Session

from app.core.config import Settings
from app.core.exceptions import ConflictError, ForgeError, ValidationFailedError
from app.core.logging import get_logger
from app.models.base import utcnow
from app.models.enums import DocumentStatus, EventLevel, RunStatus, StageKey, StageStatus
from app.models.factory_run import FactoryRun
from app.orchestration.jobs import JobRunner
from app.orchestration.llm_recorder import RunCallRecorder
from app.orchestration.state_manager import RunStateManager
from app.repositories.document_repository import DocumentRepository
from app.schemas.ingestion import ChunkingConfig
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
from app.services.llm.structured import StructuredGenerator
from app.services.llm.types import LLMClient
from app.services.reporting.artifact_manager import ArtifactManager
from app.services.retrieval.embeddings import Embedder
from app.services.retrieval.knowledge_base import KnowledgeBaseService

logger = get_logger(__name__)

# Artifact paths (relative to the run directory)
DOCUMENT_MANIFEST = "input/documents/manifest.json"
DOCUMENT_DIGEST = "requirements/document_digest.txt"
INTERVIEW = "requirements/interview.json"
REQUIREMENTS_DRAFT = "requirements/requirements_draft.json"
REQUIREMENTS = "requirements/requirements.json"
APPROVAL = "requirements/approval.json"

JOB_INTAKE = "intake"
JOB_REQUIREMENTS = "requirements"


@dataclass
class FactoryDeps:
    """Long-lived collaborators shared by request handlers and background jobs."""

    settings: Settings
    session_factory: Callable[[], Session]
    llm: LLMClient
    embedder: Embedder

    def chunking(self) -> ChunkingConfig:
        s = self.settings
        return ChunkingConfig(
            chunk_size=s.default_chunk_size,
            chunk_overlap=s.default_chunk_overlap,
            csv_rows_per_chunk=s.default_csv_rows_per_chunk,
        )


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
        # Stages 03-09 are added from Milestone 06 onwards. Say so explicitly
        # instead of pretending the pipeline continues.
        self.state.events.log(
            run_id, "pipeline_paused",
            "Pipeline paused: stage 03 Groundability Validation is not implemented in this build yet.",
            level=EventLevel.WARNING,
        )
        return run


# =============================================================================
# Worker side
# =============================================================================


@dataclass
class JobContext:
    deps: FactoryDeps
    session: Session
    run_id: str
    artifacts: ArtifactManager
    state: RunStateManager
    stage: StageKey | None = None
    extra: dict = field(default_factory=dict)

    def generator(self) -> StructuredGenerator:
        s = self.deps.settings
        recorder = RunCallRecorder(self.state, self.run_id, stage=self.stage, max_calls=s.max_llm_calls_per_run)
        return StructuredGenerator(
            self.deps.llm, model=s.llm_model, recorder=recorder, temperature=s.llm_temperature,
            seed=s.llm_seed, num_ctx=s.llm_num_ctx, max_retries=s.llm_max_retries,
        )


@contextmanager
def job_context(deps: FactoryDeps, run_id: str, job_name: str) -> Iterator[JobContext]:
    session = deps.session_factory()
    artifacts = ArtifactManager(deps.settings.runs_dir)
    ctx = JobContext(deps, session, run_id, artifacts, RunStateManager(session, artifacts))
    try:
        yield ctx
    except ForgeError as exc:
        action = exc.details.get("action") if isinstance(exc.details, dict) else None
        _fail(ctx, exc.message + (f" {action}" if action else ""))
    except Exception as exc:  # never let a worker thread die silently
        logger.exception("Factory job crashed", extra={"context": {"run_id": run_id, "job": job_name}})
        _fail(ctx, f"Unexpected internal error ({type(exc).__name__}). See server logs.")
    finally:
        try:
            run = ctx.state.runs.get(run_id)
            if run is not None and run.active_job == job_name:
                run.active_job = None
                session.commit()
        finally:
            session.close()


def _fail(ctx: JobContext, reason: str) -> None:
    ctx.session.rollback()
    run = ctx.state.runs.get_or_raise(ctx.run_id)
    if run.status.is_terminal:
        return
    if ctx.stage is not None and ctx.state.runs.get_stage(ctx.run_id, ctx.stage).status == StageStatus.RUNNING:
        ctx.state.fail_stage(ctx.run_id, ctx.stage, reason)
    else:
        ctx.state.transition_run(ctx.run_id, RunStatus.FAILED, error=reason)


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
