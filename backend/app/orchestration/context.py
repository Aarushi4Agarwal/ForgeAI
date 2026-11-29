"""Shared infrastructure for background factory jobs.

``FactoryDeps``  long-lived collaborators (settings, DB session factory, LLM, embedder)
``JobContext``   everything one job needs, with its own DB session
``job_context``  runs a job body and turns *any* failure into a failed stage/run
                 with a readable reason, then always releases ``run.active_job``

Kept separate from factory.py (intake) and pipeline.py (stages 03+) so
both can use it without importing each other.
"""

from __future__ import annotations

from collections.abc import Callable, Iterator
from contextlib import contextmanager
from dataclasses import dataclass, field

from sqlalchemy.orm import Session

from app.core.config import Settings
from app.core.exceptions import ForgeError
from app.core.logging import get_logger
from app.models.enums import RunStatus, StageKey, StageStatus
from app.orchestration.llm_recorder import RunCallRecorder
from app.orchestration.state_manager import RunStateManager
from app.schemas.ingestion import ChunkingConfig
from app.services.llm.structured import StructuredGenerator
from app.services.llm.types import LLMClient
from app.services.reporting.artifact_manager import ArtifactManager
from app.services.retrieval.embeddings import Embedder

logger = get_logger(__name__)

# --- artifact paths (relative to the run directory) ---------------------------
DOCUMENT_MANIFEST = "input/documents/manifest.json"
DOCUMENT_DIGEST = "requirements/document_digest.txt"
INTERVIEW = "requirements/interview.json"
REQUIREMENTS_DRAFT = "requirements/requirements_draft.json"
REQUIREMENTS = "requirements/requirements.json"
APPROVAL = "requirements/approval.json"
COVERAGE_REPORT = "groundability/coverage_report.json"
GROUNDED_SCOPE = "groundability/grounded_scope.json"
AGENT_DEFINITION = "agent/agent_definition.json"  # always the current version
AGENT_SYSTEM_PROMPT = "agent/system_prompt.txt"
AGENT_VERSION_TEMPLATE = "agent/versions/v{version}.json"  # immutable history
EVAL_SET = "evaluations/generated_eval_set.json"
EVAL_RESULTS = "evaluations/evaluation_results.json"  # summaries of every iteration
EVAL_ITERATION_TEMPLATE = "evaluations/iteration_{iteration}_results.json"  # immutable per iteration
EVAL_PROGRESS = "evaluations/progress.json"  # live progress of the running evaluation

# --- job names (stored in run.active_job) --------------------------------------
JOB_INTAKE = "intake"
JOB_REQUIREMENTS = "requirements"
JOB_PIPELINE = "pipeline"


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


@dataclass
class JobContext:
    deps: FactoryDeps
    session: Session
    run_id: str
    artifacts: ArtifactManager
    state: RunStateManager
    stage: StageKey | None = None
    extra: dict = field(default_factory=dict)

    def generator(self, model: str | None = None) -> StructuredGenerator:
        """Run-scoped generator; ``model`` overrides the agent model (e.g. the judge model)."""
        s = self.deps.settings
        recorder = RunCallRecorder(self.state, self.run_id, stage=self.stage, max_calls=s.max_llm_calls_per_run)
        return StructuredGenerator(
            self.deps.llm, model=model or s.llm_model, recorder=recorder, temperature=s.llm_temperature,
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
        fail_run(ctx, exc.message + (f" {action}" if action else ""))
    except Exception as exc:  # never let a worker thread die silently
        logger.exception("Factory job crashed", extra={"context": {"run_id": run_id, "job": job_name}})
        fail_run(ctx, f"Unexpected internal error ({type(exc).__name__}). See server logs.")
    finally:
        try:
            run = ctx.state.runs.get(run_id)
            if run is not None and run.active_job == job_name:
                run.active_job = None
                session.commit()
        finally:
            session.close()


def fail_run(ctx: JobContext, reason: str) -> None:
    """Fail the running stage (and thereby the run), or the run if no stage is running."""
    ctx.session.rollback()
    run = ctx.state.runs.get_or_raise(ctx.run_id)
    if run.status.is_terminal:
        return
    if ctx.stage is not None and ctx.state.runs.get_stage(ctx.run_id, ctx.stage).status == StageStatus.RUNNING:
        ctx.state.fail_stage(ctx.run_id, ctx.stage, reason)
    else:
        ctx.state.transition_run(ctx.run_id, RunStatus.FAILED, error=reason)
