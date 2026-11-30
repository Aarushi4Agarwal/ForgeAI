"""Tool use in the runtime: the model plans calls, code executes them.

Flow for an agent that has tools (an agent without tools skips this, so it
costs nothing):

1. **Plan.** One structured LLM call returns a ``ToolPlan``: zero to
   ``max_tool_calls`` calls. The JSON schema is built *per agent* from its
   allowed tools only: ``tool_id`` is a literal of an allowed tool and
   ``arguments`` is that tool's own input model. Under constrained decoding
   the model physically cannot name a tool the agent was not given, and
   Pydantic validates the arguments (with error feedback and retries).
2. **Execute.** Every call goes through ``ToolRegistry.execute`` with the
   agent's allow-list. The registry checks the allow-list again and validates
   the arguments again (defence in depth), and returns failures as data.
3. **Cite.** Each successful result becomes a numbered source, after the
   retrieved passages, so the answer can cite a tool result like a passage.

If the planner's output is unusable after its retries, the turn continues
without tools and the trace says so. A planner failure never fails the
whole answer, and no tool result is ever invented.
"""

from __future__ import annotations

import json
from typing import Annotated, Any, Literal, Optional, Union

from pydantic import BaseModel, Field, create_model

from app.core.exceptions import LLMOutputError
from app.schemas.runtime import ChatTurn, ToolCallTrace, ToolPlanTrace
from app.services.llm.prompts import render_prompt
from app.services.llm.structured import StructuredGenerator
from app.services.tools.base import ToolContext
from app.services.tools.csv_lookup import CsvLookupInput, load_csv
from app.services.tools.registry import ToolRegistry

PLANNER_PROMPT = "tool_planner_prompt"
MAX_RESULT_CHARS = 1500  # a tool result is given to the model as a source; keep it bounded


def csv_input_model(context: ToolContext) -> type[BaseModel]:
    """``CsvLookupInput`` whose ``column`` and ``filename`` can only name the agent's real CSV columns/files.

    In the ship-spares demo the planner invented columns ('unit_price_usd, criticality',
    'max_order_amount'), so 6 lookups failed. With these literals in the JSON schema,
    constrained decoding cannot produce a column that does not exist.
    """
    columns: list[str] = []
    for source in context.csv_sources:
        try:
            columns += [c for c in load_csv(source.path).columns if c not in columns]
        except Exception:  # unreadable CSV: keep the free-text field, the tool reports the error
            return CsvLookupInput
    files = [s.filename for s in context.csv_sources]
    if not columns or not files:
        return CsvLookupInput
    return create_model(
        "CsvLookupPlanInput", __base__=CsvLookupInput,
        column=(Optional[Literal[tuple(columns)]], Field(None, description="Column to search in (optional).")),  # type: ignore[valid-type]
        filename=(Optional[Literal[tuple(files)]], Field(None, description="CSV file to search (optional).")),  # type: ignore[valid-type]
    )


def plan_schema(registry: ToolRegistry, allowed: list[str], max_calls: int,
                context: ToolContext | None = None) -> type[BaseModel]:
    """A ToolPlan model whose calls can only be the allowed tools, with their own argument models."""
    variants = []
    for tool_id in allowed:
        tool = registry.get(tool_id)
        arguments = csv_input_model(context) if tool_id == "csv_lookup" and context else tool.input_model
        variants.append(create_model(
            f"Call_{tool_id}",
            tool_id=(Literal[tool_id], ...),  # type: ignore[valid-type]
            arguments=(arguments, ...),
        ))
    call_type: Any = variants[0] if len(variants) == 1 else Annotated[Union[tuple(variants)], Field(discriminator="tool_id")]
    return create_model(
        "ToolPlan",
        reason=(str, Field(description="One sentence: why these calls are needed, or why none are.")),
        calls=(list[call_type], Field(default_factory=list, max_length=max_calls)),
    )


def describe_tools(registry: ToolRegistry, allowed: list[str], context: ToolContext) -> str:
    lines = []
    for tool_id in allowed:
        tool = registry.get(tool_id)
        lines.append(f"- {tool_id}: {tool.description} Restrictions: {' '.join(tool.usage_restrictions)}")
        if tool_id == "csv_lookup":
            for source in context.csv_sources:
                try:
                    columns = ", ".join(load_csv(source.path).columns)
                except Exception:  # an unreadable CSV just isn't described; the tool will report the error
                    columns = "unknown"
                lines.append(f"    CSV file '{source.filename}' with columns: {columns}")
    return "\n".join(lines)


def format_history(history: list[ChatTurn], limit: int = 6) -> str:
    if not history:
        return "(This is the first message.)"
    return "\n".join(f"{t.role.upper()}: {t.content[:600]}" for t in history[-limit:])


def result_text(output: dict[str, Any] | None) -> str:
    text = json.dumps(output, ensure_ascii=False)
    return text if len(text) <= MAX_RESULT_CHARS else text[:MAX_RESULT_CHARS] + " …(truncated)"


class ToolExecutor:
    def __init__(self, registry: ToolRegistry, allowed: list[str], context: ToolContext, *, max_calls: int) -> None:
        self.registry = registry
        self.allowed = [t for t in allowed if t in registry.ids()]
        self.context = context
        self.max_calls = max_calls

    def plan(self, generator: StructuredGenerator, *, purpose: str, question: str,
             history: list[ChatTurn]) -> tuple[ToolPlanTrace, list[tuple[str, dict[str, Any]]]]:
        if not self.allowed:
            return ToolPlanTrace(planned=False, reason="This agent has no tools."), []
        schema = plan_schema(self.registry, self.allowed, self.max_calls, self.context)
        prompt = render_prompt(
            PLANNER_PROMPT, purpose=purpose, tools=describe_tools(self.registry, self.allowed, self.context),
            history=format_history(history), question=question, max_calls=str(self.max_calls),
        )
        try:
            plan = generator.generate(prompt, schema)
        except LLMOutputError as exc:
            return ToolPlanTrace(planned=True, reason="The tool planner's output was unusable.", error=exc.message), []
        calls = [(c.tool_id, c.arguments.model_dump(mode="json")) for c in plan.calls]  # type: ignore[attr-defined]
        return ToolPlanTrace(planned=True, reason=plan.reason.strip() or "(no reason given)"), calls  # type: ignore[attr-defined]

    def execute(self, calls: list[tuple[str, dict[str, Any]]]) -> list[ToolCallTrace]:
        traces = []
        for tool_id, arguments in calls[: self.max_calls]:
            result = self.registry.execute(tool_id, arguments, self.context, allowed=self.allowed)
            traces.append(ToolCallTrace(tool_id=tool_id, arguments=arguments, ok=result.ok, output=result.output,
                                        error=result.error, duration_ms=result.duration_ms))
        return traces
