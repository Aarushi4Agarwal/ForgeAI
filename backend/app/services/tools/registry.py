"""Tool registry: the closed set of capabilities an agent can be given.

``ToolRegistry.execute`` is the single entry point used by the runtime:
the requested tool must exist **and** be in the agent's allow-list, the
arguments are validated against the tool's input schema, and every outcome
(success or failure) is returned as a ``ToolResult``. Nothing here can run
code chosen by the model.
"""

from __future__ import annotations

import time
from typing import Any

from pydantic import BaseModel, ValidationError

from app.services.tools.base import Tool, ToolContext, ToolError
from app.services.tools.calculator import CalculatorTool
from app.services.tools.csv_lookup import CsvLookupTool
from app.services.tools.current_date import CurrentDateTool
from app.services.tools.weather import WeatherTool


class ToolResult(BaseModel):
    tool_id: str
    ok: bool
    output: dict[str, Any] | None = None
    error: str | None = None
    duration_ms: int


class ToolRegistry:
    def __init__(self, tools: list[Tool] | None = None) -> None:
        tools = tools if tools is not None else [CsvLookupTool(), CalculatorTool(), WeatherTool(), CurrentDateTool()]
        self._tools = {tool.tool_id: tool for tool in tools}

    def ids(self) -> list[str]:
        return list(self._tools)

    def get(self, tool_id: str) -> Tool:
        if tool_id not in self._tools:
            raise KeyError(tool_id)
        return self._tools[tool_id]

    def specs(self) -> list[dict[str, Any]]:
        return [tool.spec() for tool in self._tools.values()]

    def execute(self, tool_id: str, arguments: dict[str, Any], context: ToolContext, *, allowed: list[str]) -> ToolResult:
        started = time.perf_counter()

        def result(ok: bool, output: BaseModel | None = None, error: str | None = None) -> ToolResult:
            return ToolResult(
                tool_id=tool_id, ok=ok, output=output.model_dump(mode="json") if output else None, error=error,
                duration_ms=int((time.perf_counter() - started) * 1000),
            )

        if tool_id not in self._tools:
            return result(False, error=f"Unknown tool '{tool_id}'.")
        if tool_id not in allowed:
            return result(False, error=f"Tool '{tool_id}' is not enabled for this agent.")
        tool = self._tools[tool_id]
        try:
            parsed = tool.input_model.model_validate(arguments)
        except ValidationError as exc:
            problems = "; ".join(f"{'.'.join(map(str, e['loc']))}: {e['msg']}" for e in exc.errors()[:3])
            return result(False, error=f"Invalid arguments for '{tool_id}': {problems}")
        try:
            return result(True, output=tool.execute(parsed, context))
        except ToolError as exc:
            return result(False, error=str(exc))
