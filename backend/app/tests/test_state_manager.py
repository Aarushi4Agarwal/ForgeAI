"""Run/stage state machine and event logging."""

import pytest

from app.core.exceptions import InvalidStateTransitionError, ValidationFailedError
from app.core.ids import is_valid_run_id
from app.models.enums import RunStatus, StageKey, StageStatus
from app.orchestration.stages import STAGES
from app.orchestration.state_manager import derive_title
from app.services.reporting.artifact_manager import EXECUTION_LOG, RUN_SUBDIRECTORIES

BRIEF = "Build an assistant that answers HR policy questions for shore staff."


def test_create_run_initialises_stages_artifacts_and_log(state_manager, artifacts):
    run = state_manager.create_run(BRIEF)

    assert is_valid_run_id(run.id)
    assert run.status == RunStatus.CREATED
    assert [s.key for s in run.stages] == [s.key for s in STAGES]
    assert all(s.status == StageStatus.PENDING for s in run.stages)

    run_dir = artifacts.run_dir(run.id)
    assert all((run_dir / sub).is_dir() for sub in RUN_SUBDIRECTORIES)
    assert artifacts.read_text(run.id, "input/brief.txt").strip() == BRIEF
    assert artifacts.read_jsonl(run.id, EXECUTION_LOG)[0]["event"] == "run_created"


def test_empty_brief_is_rejected(state_manager):
    with pytest.raises(ValidationFailedError):
        state_manager.create_run("   ")


def test_long_titles_are_truncated_on_a_word_boundary():
    title = derive_title("word " * 40)
    assert len(title) <= 80 and title.endswith("…")


def test_stages_cannot_start_out_of_order(state_manager):
    run = state_manager.create_run(BRIEF)
    with pytest.raises(InvalidStateTransitionError) as exc:
        state_manager.start_stage(run.id, StageKey.AGENT_GENERATION)
    assert "document_inspection" in exc.value.details["unfinished_stages"]


def test_stage_lifecycle_records_timing_and_artifact(state_manager):
    run = state_manager.create_run(BRIEF)
    state_manager.start_stage(run.id, StageKey.DOCUMENT_INSPECTION)
    assert run.current_stage == StageKey.DOCUMENT_INSPECTION

    stage = state_manager.complete_stage(
        run.id, StageKey.DOCUMENT_INSPECTION, output_artifact="input/documents", summary="3 documents"
    )
    assert stage.status == StageStatus.COMPLETED
    assert stage.duration_ms is not None and stage.duration_ms >= 0
    assert stage.output_artifact == "input/documents"
    # The next stage is now allowed to start.
    state_manager.start_stage(run.id, StageKey.REQUIREMENTS_ANALYSIS)


def test_a_stage_cannot_complete_without_starting(state_manager):
    run = state_manager.create_run(BRIEF)
    with pytest.raises(InvalidStateTransitionError):
        state_manager.complete_stage(run.id, StageKey.DOCUMENT_INSPECTION)


def test_failed_stage_fails_the_run_and_freezes_it(state_manager):
    run = state_manager.create_run(BRIEF)
    state_manager.start_stage(run.id, StageKey.DOCUMENT_INSPECTION)
    state_manager.fail_stage(run.id, StageKey.DOCUMENT_INSPECTION, "PDF is encrypted")

    assert run.status == RunStatus.FAILED
    assert "PDF is encrypted" in run.error_message
    assert run.completed_at is not None
    with pytest.raises(InvalidStateTransitionError):
        state_manager.start_stage(run.id, StageKey.REQUIREMENTS_ANALYSIS)


def test_skipped_stage_unblocks_the_next_one(state_manager):
    run = state_manager.create_run(BRIEF)
    for key in [s.key for s in STAGES][:7]:
        state_manager.start_stage(run.id, key)
        state_manager.complete_stage(run.id, key)
    state_manager.skip_stage(run.id, StageKey.TARGETED_OPTIMIZATION, "No failed cases to optimize")
    stage = state_manager.start_stage(run.id, StageKey.FINAL_CERTIFICATION)
    assert stage.status == StageStatus.RUNNING


@pytest.mark.parametrize("target", [RunStatus.COMPLETED, RunStatus.RUNNING, RunStatus.AWAITING_APPROVAL])
def test_illegal_run_transitions_are_rejected(state_manager, target):
    run = state_manager.create_run(BRIEF)
    with pytest.raises(InvalidStateTransitionError):
        state_manager.transition_run(run.id, target)


def test_legal_run_lifecycle(state_manager):
    run = state_manager.create_run(BRIEF)
    for status in (RunStatus.INTERVIEWING, RunStatus.AWAITING_APPROVAL, RunStatus.RUNNING, RunStatus.COMPLETED):
        state_manager.transition_run(run.id, status)
    assert run.status == RunStatus.COMPLETED and run.completed_at is not None


def test_llm_usage_accumulates(state_manager):
    run = state_manager.create_run(BRIEF)
    state_manager.record_llm_usage(run.id, prompt_tokens=100, completion_tokens=20)
    state_manager.record_llm_usage(run.id, prompt_tokens=50, completion_tokens=5)
    assert (run.llm_calls, run.prompt_tokens, run.completion_tokens) == (2, 150, 25)


def test_every_event_is_mirrored_to_the_jsonl_log(state_manager, artifacts):
    run = state_manager.create_run(BRIEF)
    state_manager.start_stage(run.id, StageKey.DOCUMENT_INSPECTION)
    state_manager.complete_stage(run.id, StageKey.DOCUMENT_INSPECTION)

    db_events = [e.event_type for e in state_manager.runs.list_events(run.id)]
    file_events = [line["event"] for line in artifacts.read_jsonl(run.id, EXECUTION_LOG)]
    assert db_events == file_events == ["run_created", "stage_started", "stage_completed"]
