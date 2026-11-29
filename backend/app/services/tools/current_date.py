"""Current date and time in a named IANA timezone."""

from __future__ import annotations

from collections.abc import Callable
from datetime import datetime, timezone
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from pydantic import BaseModel, Field

from app.services.tools.base import Tool, ToolContext, ToolError


class CurrentDateInput(BaseModel):
    timezone: str | None = Field(None, description="IANA timezone, e.g. 'Asia/Kolkata'. Defaults to the agent's timezone.")


class CurrentDateOutput(BaseModel):
    iso_datetime: str
    date: str
    weekday: str
    timezone: str


class CurrentDateTool(Tool):
    tool_id = "current_date"
    name = "Current Date"
    description = "Returns today's date, weekday and time, for deadline and 'days until' questions."
    input_model = CurrentDateInput
    output_model = CurrentDateOutput
    usage_restrictions = [
        "Use only when an answer depends on today's date (deadlines, notice periods, days remaining).",
        "Combine with document rules. Never invent dates that the documents do not imply.",
    ]

    def __init__(self, clock: Callable[[], datetime] | None = None) -> None:
        self._clock = clock or (lambda: datetime.now(timezone.utc))

    def execute(self, arguments: CurrentDateInput, context: ToolContext) -> CurrentDateOutput:  # type: ignore[override]
        name = arguments.timezone or context.timezone
        try:
            zone = ZoneInfo(name)
        except (ZoneInfoNotFoundError, ValueError) as exc:
            raise ToolError(f"Unknown timezone '{name}'. Use an IANA name such as 'Europe/London'.") from exc
        now = self._clock().astimezone(zone)
        return CurrentDateOutput(
            iso_datetime=now.isoformat(timespec="seconds"),
            date=now.date().isoformat(),
            weekday=now.strftime("%A"),
            timezone=name,
        )
