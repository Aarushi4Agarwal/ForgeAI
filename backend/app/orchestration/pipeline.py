"""Post-approval pipeline: stages 03-09 as a registry of stage handlers.

The ``pipeline`` job walks the nine stages in order, skipping finished ones.
For each pending stage it looks up a handler in ``STAGE_HANDLERS``:

* found     -> start stage, run handler, complete stage with its artifact/summary
* not found -> stop and log ``pipeline_paused`` (the run stays RUNNING and can
               be resumed once a build implements that stage)

Handlers are plain functions ``(JobContext) -> StageResult``. They never
change stage status themselves; the pipeline does, so status handling is
identical for every stage. Exceptions propagate to ``job_context``, which
fails the running stage with a readable reason.
"""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass

from app.models.enums import EventLevel, RunStatus, StageKey, StageStatus
from app.models.factory_run import FactoryRun
from app.orchestration.context import JOB_PIPELINE, FactoryDeps, JobContext, job_context
from app.orchestration.stages import STAGE_BY_KEY, STAGES

_DONE = {StageStatus.COMPLETED, StageStatus.SKIPPED}


@dataclass(frozen=True)
class StageResult:
    output_artifact: str | None
    summary: str


StageHandler = Callable[[JobContext], StageResult]


def _handlers() -> dict[StageKey, StageHandler]:
    # Imported lazily so stage modules can import orchestration helpers freely.
    from app.orchestration.stages_impl.agent_generation import run_agent_generation_stage
    from app.orchestration.stages_impl.certification import run_final_certification_stage
    from app.orchestration.stages_impl.evaluation import (
        run_automated_evaluation_stage,
        run_evaluation_generation_stage,
    )
    from app.orchestration.stages_impl.groundability import run_groundability_stage
    from app.orchestration.stages_impl.optimization import (
        run_failure_diagnosis_stage,
        run_targeted_optimization_stage,
    )

    return {
        StageKey.GROUNDABILITY_VALIDATION: run_groundability_stage,
        StageKey.AGENT_GENERATION: run_agent_generation_stage,
        StageKey.EVALUATION_GENERATION: run_evaluation_generation_stage,
        StageKey.AUTOMATED_EVALUATION: run_automated_evaluation_stage,
        StageKey.FAILURE_DIAGNOSIS: run_failure_diagnosis_stage,
        StageKey.TARGETED_OPTIMIZATION: run_targeted_optimization_stage,
        StageKey.FINAL_CERTIFICATION: run_final_certification_stage,
    }


def next_pending_stage(run: FactoryRun) -> StageKey | None:
    for stage in run.stages:
        if stage.status not in _DONE:
            return stage.key
    return None


def next_stage_with_handler(run: FactoryRun) -> StageKey | None:
    key = next_pending_stage(run)
    return key if key is not None and key in _handlers() else None


def run_pipeline_job(deps: FactoryDeps, run_id: str) -> None:
    handlers = _handlers()
    with job_context(deps, run_id, JOB_PIPELINE) as ctx:
        for definition in STAGES:
            stage = ctx.state.runs.get_stage(run_id, definition.key)
            if stage.status in _DONE:
                continue
            handler = handlers.get(definition.key)
            if handler is None:
                ctx.state.events.log(
                    run_id, "pipeline_paused",
                    f"Pipeline paused before {definition.number:02d} {definition.title}: "
                    "this stage is not implemented in this build yet.",
                    stage=definition.key, level=EventLevel.WARNING,
                )
                return
            ctx.stage = definition.key
            ctx.state.start_stage(run_id, definition.key)
            result = handler(ctx)
            ctx.state.complete_stage(
                run_id, definition.key, output_artifact=result.output_artifact, summary=result.summary
            )
            ctx.stage = None
        # All nine stages done: the run is complete (stage 09 recorded the certification decision).
        ctx.state.transition_run(run_id, RunStatus.COMPLETED)


def stage_title(key: StageKey) -> str:
    definition = STAGE_BY_KEY[key]
    return f"{definition.number:02d} {definition.title}"
