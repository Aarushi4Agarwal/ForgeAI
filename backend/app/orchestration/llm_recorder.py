"""Run-scoped LLM call accounting: budget enforcement + transparent logging.

For every model call made on behalf of a run:
* the execution budget is checked *before* the call;
* token usage is added to the run;
* the full call (prompt messages, raw response, timing, validation result)
  is appended to ``logs/llm_calls.jsonl`` so a reviewer can audit exactly
  what the model was asked and what it said;
* a short ``llm_call`` event appears in the live execution log.
"""

from app.core.exceptions import BudgetExceededError
from app.models.enums import EventLevel, StageKey
from app.orchestration.state_manager import RunStateManager
from app.services.llm.structured import LLMCallRecord

LLM_CALL_LOG = "logs/llm_calls.jsonl"


class RunCallRecorder:
    def __init__(self, state: RunStateManager, run_id: str, *, stage: StageKey | None, max_calls: int) -> None:
        self.state = state
        self.run_id = run_id
        self.stage = stage
        self.max_calls = max_calls

    def before_call(self) -> None:
        run = self.state.runs.get_or_raise(self.run_id)
        if run.llm_calls >= self.max_calls:
            raise BudgetExceededError(
                f"The run used its budget of {self.max_calls} LLM calls.",
                details={"llm_calls": run.llm_calls, "action": "Raise FORGE_MAX_LLM_CALLS_PER_RUN to allow more."},
            )

    def record(self, record: LLMCallRecord) -> None:
        self.state.record_llm_usage(
            self.run_id, prompt_tokens=record.prompt_tokens, completion_tokens=record.completion_tokens
        )
        self.state.artifacts.append_jsonl(
            self.run_id, LLM_CALL_LOG, {"stage": self.stage.value if self.stage else None, **record.model_dump(mode="json")}
        )
        outcome = "valid output" if record.ok else f"rejected output ({(record.error or '').splitlines()[0][:120]})"
        self.state.events.log(
            self.run_id,
            "llm_call",
            f"LLM {record.prompt_name} (attempt {record.attempt}): {outcome} "
            f"in {record.duration_ms / 1000:.1f}s, {record.completion_tokens} tokens",
            stage=self.stage,
            level=EventLevel.INFO if record.ok else EventLevel.WARNING,
            payload={
                "prompt": record.prompt_name,
                "prompt_version": record.prompt_version,
                "model": record.model,
                "attempt": record.attempt,
                "ok": record.ok,
                "error": record.error,
                "duration_ms": record.duration_ms,
                "prompt_tokens": record.prompt_tokens,
                "completion_tokens": record.completion_tokens,
            },
        )
