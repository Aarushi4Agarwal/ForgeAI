"""Tool contract shared by every registered tool.

A tool is a small, typed, side-effect-free capability the generated agent may
call. Every tool declares:

* a unique ``tool_id`` and human description,
* a Pydantic **input** model and **output** model (their JSON schemas are
  published in the agent definition and validated on every call),
* explicit **usage restrictions** (included in the agent's system prompt),
* an ``execute`` method that raises ``ToolError`` for expected failures.

The LLM never executes code: it can only *request* a registered tool with
arguments, which are validated before the tool runs (see registry.py).
"""

from __future__ import annotations

from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, ClassVar

import httpx
from pydantic import BaseModel


class ToolError(Exception):
    """Expected, user-explainable tool failure (bad input, no match, network down)."""


@dataclass
class CsvSource:
    """A CSV document the agent is allowed to query."""

    document_id: str
    filename: str
    path: Path


@dataclass
class ToolContext:
    """What a tool may access at execution time, nothing else."""

    csv_sources: list[CsvSource] = field(default_factory=list)
    timezone: str = "UTC"
    http_timeout_seconds: float = 10.0
    http_transport: httpx.BaseTransport | None = None  # injected in tests
    weather_geocoding_url: str = "https://geocoding-api.open-meteo.com/v1/search"
    weather_forecast_url: str = "https://api.open-meteo.com/v1/forecast"


class Tool:
    tool_id: ClassVar[str]
    name: ClassVar[str]
    description: ClassVar[str]
    input_model: ClassVar[type[BaseModel]]
    output_model: ClassVar[type[BaseModel]]
    usage_restrictions: ClassVar[list[str]]
    requires_network: ClassVar[bool] = False

    def execute(self, arguments: BaseModel, context: ToolContext) -> BaseModel:
        raise NotImplementedError

    @classmethod
    def spec(cls) -> dict[str, Any]:
        """Machine-readable description published in agent definitions and the API."""
        return {
            "tool_id": cls.tool_id,
            "name": cls.name,
            "description": cls.description,
            "input_schema": cls.input_model.model_json_schema(),
            "output_schema": cls.output_model.model_json_schema(),
            "usage_restrictions": list(cls.usage_restrictions),
            "requires_network": cls.requires_network,
        }
