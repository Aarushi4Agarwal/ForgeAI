"""Schema-validated LLM generation with retries, budget and full call logging.

Every model call in the factory goes through ``StructuredGenerator.generate``:

1. ``recorder.before_call()``: enforce the run's execution budget.
2. Call the model with the Pydantic schema as Ollama's ``format`` (constrained
   decoding), at a fixed temperature and seed for reproducibility.
3. Validate the raw text with Pydantic, then run the optional semantic
   ``check`` (deterministic content rules, see output_checks.py).
4. On failure, append the model's output plus the validation errors to the
   conversation and retry (up to ``max_retries`` extra attempts). Small
   models usually fix their output when shown the exact error.
5. ``recorder.record(...)`` every attempt, successful or not: the prompt,
   raw response, tokens and timing. Nothing the model does is hidden.

If every attempt fails, ``LLMOutputError`` is raised. We never fall back to
a made-up default.
"""

from __future__ import annotations

from datetime import datetime, timezone
from collections.abc import Callable
from typing import Any, Protocol, TypeVar

from pydantic import BaseModel, ValidationError

from app.core.exceptions import LLMOutputError
from app.services.llm.prompts import RenderedPrompt
from app.services.llm.types import ChatMessage, LLMClient, LLMResponse

T = TypeVar("T", bound=BaseModel)
MAX_ERRORS_FED_BACK = 5


class LLMCallRecord(BaseModel):
    ts: datetime
    prompt_name: str
    prompt_version: str
    model: str
    attempt: int
    ok: bool
    error: str | None
    duration_ms: int
    prompt_tokens: int
    completion_tokens: int
    messages: list[ChatMessage]
    raw_response: str


class CallRecorder(Protocol):
    def before_call(self) -> None:
        """Raise BudgetExceededError if no further call is allowed."""

    def record(self, record: LLMCallRecord) -> None: ...


class NullRecorder:
    """For contexts without a run (no budget, no log)."""

    def before_call(self) -> None:
        return None

    def record(self, record: LLMCallRecord) -> None:
        return None


def require_all_properties(schema: dict[str, Any]) -> dict[str, Any]:
    """Return a copy of a JSON schema where every object property is required.

    Pydantic omits fields with defaults from ``required``. Under constrained
    decoding that makes them *optional to generate*, and small models then
    reliably skip them (observed: qwen2.5:3b never emitted
    ``must_refuse_topics``, so the refusal list was always empty). Forcing
    every key to be present makes the model decide explicitly, e.g. ``[]``.
    Pydantic still validates (and applies defaults) afterwards.
    """

    def visit(node: Any) -> Any:
        if isinstance(node, dict):
            node = {key: visit(value) for key, value in node.items()}
            if node.get("type") == "object" and isinstance(node.get("properties"), dict):
                node["required"] = list(node["properties"].keys())
            return node
        if isinstance(node, list):
            return [visit(item) for item in node]
        return node

    return visit(schema)


def _format_errors(exc: ValidationError) -> str:
    lines = []
    for error in exc.errors()[:MAX_ERRORS_FED_BACK]:
        location = ".".join(str(part) for part in error["loc"]) or "(root)"
        lines.append(f"- {location}: {error['msg']}")
    return "\n".join(lines)


class StructuredGenerator:
    def __init__(
        self,
        client: LLMClient,
        *,
        model: str,
        recorder: CallRecorder | None = None,
        temperature: float = 0.2,
        seed: int = 42,
        num_ctx: int = 8192,
        max_retries: int = 2,
    ) -> None:
        self.client = client
        self.model = model
        self.recorder = recorder or NullRecorder()
        self.options: dict[str, Any] = {"temperature": temperature, "seed": seed, "num_ctx": num_ctx}
        self.max_retries = max_retries

    def generate(self, prompt: RenderedPrompt, schema: type[T], *, check: Callable[[T], list[str]] | None = None) -> T:
        messages = [ChatMessage(role="system", content=prompt.system), ChatMessage(role="user", content=prompt.user)]
        json_schema = require_all_properties(schema.model_json_schema())
        last_error = ""

        for attempt in range(1, self.max_retries + 2):
            self.recorder.before_call()
            response = self.client.chat(messages, model=self.model, json_schema=json_schema, options=self.options)
            result: T | None
            try:
                result = schema.model_validate_json(response.content)
                error = None
            except ValidationError as exc:
                result, error = None, _format_errors(exc)
            if result is not None and check is not None:
                problems = check(result)
                if problems:
                    result, error = None, "\n".join(f"- {p}" for p in problems[:MAX_ERRORS_FED_BACK])

            self.recorder.record(
                LLMCallRecord(
                    ts=datetime.now(timezone.utc),
                    prompt_name=prompt.name,
                    prompt_version=prompt.version,
                    model=response.model,
                    attempt=attempt,
                    ok=error is None,
                    error=error,
                    duration_ms=response.duration_ms,
                    prompt_tokens=response.prompt_tokens,
                    completion_tokens=response.completion_tokens,
                    messages=list(messages),
                    raw_response=response.content,
                )
            )
            if result is not None:
                return result

            last_error = error or ""
            messages += [
                ChatMessage(role="assistant", content=response.content),
                ChatMessage(
                    role="user",
                    content=f"Your JSON has these problems:\n{error}\nReturn the complete corrected JSON only.",
                ),
            ]

        raise LLMOutputError(
            f"The model returned invalid '{prompt.name}' output {self.max_retries + 1} times.",
            details={"prompt": prompt.name, "last_errors": last_error},
        )

    def generate_text(self, prompt: RenderedPrompt, *, max_tokens: int) -> LLMResponse:
        """Free-text generation (agent answers), with the same budget and logging.

        ``max_tokens`` maps to Ollama's ``num_predict`` so a rambling answer
        cannot stall the run. An empty answer is an error, never a silent pass.
        """
        messages = [ChatMessage(role="system", content=prompt.system), ChatMessage(role="user", content=prompt.user)]
        self.recorder.before_call()
        response = self.client.chat(messages, model=self.model, options={**self.options, "num_predict": max_tokens})
        error = None if response.content.strip() else "empty response"
        self.recorder.record(
            LLMCallRecord(
                ts=datetime.now(timezone.utc), prompt_name=prompt.name, prompt_version=prompt.version,
                model=response.model, attempt=1, ok=error is None, error=error,
                duration_ms=response.duration_ms, prompt_tokens=response.prompt_tokens,
                completion_tokens=response.completion_tokens, messages=list(messages), raw_response=response.content,
            )
        )
        if error:
            raise LLMOutputError(f"The model returned an empty '{prompt.name}' response.", details={"prompt": prompt.name})
        return response
