"""Tool Fit Audit: decide which registry tools an agent receives, and explain why.

Selection is rule-based on purpose. Each rule looks for explicit evidence
in the *requester's* words (brief + approved requirements) or in the
knowledge base itself, and the evidence is recorded for every tool,
including the excluded ones. Rules are easy to audit and test, and a
small LLM cannot "decide" to hand an HR assistant a weather API.

Rules:
  csv_lookup    a CSV document is in the knowledge base
  calculator    numeric/comparison language in the requirements AND numeric data
                exists (a CSV with a numeric column, or numbers in the documents)
  weather       weather language in the brief or requirements
  current_date  date-dependent language in the brief or requirements
"""

from __future__ import annotations

import re
from dataclasses import dataclass

from app.schemas.agent_definition import ToolDecision
from app.services.tools.registry import ToolRegistry

CALCULATION_CUES = (
    "calculate", "calculation", "compare", "comparison", "total", "sum", "cost", "price", "pricing",
    "budget", "quantity", "quantities", "percentage", "percent", "average", "pro-rata", "pro rata",
    "how much", "how many", "difference", "cheapest", "cheaper", "most expensive",
)
WEATHER_CUES = ("weather", "forecast", "temperature", "wind speed", "sea state", "storm", "rainfall")
DATE_CUES = (
    "today", "current date", "deadline", "days until", "days remaining", "days left", "expiry",
    "expires", "due date", "how long until", "this week", "this month", "date-dependent",
)


@dataclass(frozen=True)
class SelectionInput:
    requester_text: str  # brief + approved requirements, as the requester wrote/approved them
    csv_documents: list[tuple[str, list[str], bool]]  # (filename, columns, has_numeric_column)
    documents_contain_numbers: bool


def _cues(text: str, cues: tuple[str, ...]) -> list[str]:
    lowered = text.lower()
    return [cue for cue in cues if re.search(rf"\b{re.escape(cue)}\b", lowered)]


def audit_tools(selection: SelectionInput, registry: ToolRegistry) -> list[ToolDecision]:
    decisions: list[ToolDecision] = []

    def decide(tool_id: str, selected: bool, rationale: str, evidence: list[str]) -> None:
        decisions.append(
            ToolDecision(tool_id=tool_id, name=registry.get(tool_id).name, selected=selected, rationale=rationale, evidence=evidence)
        )

    # csv_lookup
    if selection.csv_documents:
        names = [f"{name} (columns: {', '.join(cols[:8])})" for name, cols, _ in selection.csv_documents]
        decide("csv_lookup", True, "The knowledge base contains structured CSV data that needs exact row lookups.", names)
    else:
        decide("csv_lookup", False, "No CSV document was uploaded, so there is no structured data to look up.", [])

    # calculator
    calc_cues = _cues(selection.requester_text, CALCULATION_CUES)
    numeric_csv = [name for name, _, numeric in selection.csv_documents if numeric]
    has_numbers = bool(numeric_csv) or selection.documents_contain_numbers
    if calc_cues and has_numbers:
        evidence = [f"requirement wording: {', '.join(repr(c) for c in calc_cues)}"]
        evidence += [f"numeric columns in {n}" for n in numeric_csv] or ["documents contain numeric values"]
        decide("calculator", True, "The requirements ask for numeric comparison or calculation over document figures.", evidence)
    elif calc_cues:
        decide("calculator", False, "Calculation wording appears, but the documents contain no numeric data to compute with.",
               [f"requirement wording: {', '.join(repr(c) for c in calc_cues)}"])
    else:
        decide("calculator", False, "Nothing in the brief or requirements asks for calculations or numeric comparison.", [])

    # weather
    weather_cues = _cues(selection.requester_text, WEATHER_CUES)
    if weather_cues:
        decide("weather", True, "The requester explicitly needs current weather information.",
               [f"requirement wording: {', '.join(repr(c) for c in weather_cues)}"])
    else:
        decide("weather", False, "No requirement involves weather; giving the agent a live weather API would widen its scope for no benefit.", [])

    # current_date
    date_cues = _cues(selection.requester_text, DATE_CUES)
    if date_cues:
        decide("current_date", True, "Some answers depend on today's date.",
               [f"requirement wording: {', '.join(repr(c) for c in date_cues)}"])
    else:
        decide("current_date", False, "No requirement depends on today's date.", [])

    return decisions
