"""CSV lookup: exact/contains search over the agent's own CSV documents.

Semantic retrieval is good at prose but weak at structured lookups (part
numbers, exact supplier names). This tool filters rows deterministically and
returns them with the same 1-based row numbers used in chunk citations
("catalogue.csv · row 14"), so tool results and retrieved evidence agree.

The tool can only read CSV files attached to the agent's knowledge base.
"""

from __future__ import annotations

import io
from pathlib import Path
from typing import Annotated, Literal

import pandas as pd
from pydantic import BaseModel, Field, StringConstraints

from app.services.ingestion.text_utils import decode_text
from app.services.tools.base import Tool, ToolContext, ToolError

MAX_ROWS = 20


class CsvLookupInput(BaseModel):
    query: Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=200)] = Field(
        description="Text to find, e.g. a part number or supplier name."
    )
    column: str | None = Field(None, description="Restrict the search to this column (optional).")
    match: Literal["contains", "equals"] = "contains"
    filename: str | None = Field(None, description="Restrict to one CSV document (optional).")
    max_rows: int = Field(5, ge=1, le=MAX_ROWS)


class CsvRow(BaseModel):
    filename: str
    row: int  # 1-based data row, matches chunk citations
    values: dict[str, str]


class CsvLookupOutput(BaseModel):
    query: str
    total_matches: int
    rows: list[CsvRow]
    truncated: bool


def load_csv(path: Path) -> pd.DataFrame:
    # Same parsing and decoding rules as ingestion (dtype=str keeps "00731" intact).
    text, _ = decode_text(path.read_bytes())
    frame = pd.read_csv(io.StringIO(text), dtype=str, keep_default_na=False, skipinitialspace=True)
    frame.columns = [str(c).strip() for c in frame.columns]
    return frame


class CsvLookupTool(Tool):
    tool_id = "csv_lookup"
    name = "CSV Lookup"
    description = "Finds rows in the agent's CSV documents by exact or partial match (e.g. part numbers, suppliers)."
    input_model = CsvLookupInput
    output_model = CsvLookupOutput
    usage_restrictions = [
        "Searches only the CSV documents in this agent's knowledge base.",
        "Cite every row used as 'filename · row N'.",
        "If no row matches, say so. Do not guess values.",
    ]

    def execute(self, arguments: CsvLookupInput, context: ToolContext) -> CsvLookupOutput:  # type: ignore[override]
        sources = [s for s in context.csv_sources if arguments.filename in (None, s.filename)]
        if not sources:
            raise ToolError(
                f"No CSV document named '{arguments.filename}'." if arguments.filename else "This agent has no CSV documents."
            )

        needle = arguments.query.casefold()
        matches: list[CsvRow] = []
        for source in sources:
            frame = load_csv(source.path)
            if arguments.column is not None and arguments.column not in frame.columns:
                raise ToolError(f"Column '{arguments.column}' not in {source.filename}. Columns: {', '.join(frame.columns)}.")
            columns = [arguments.column] if arguments.column else list(frame.columns)
            for index, record in frame.iterrows():
                cells = [str(record[c]).strip().casefold() for c in columns]
                hit = any(c == needle for c in cells) if arguments.match == "equals" else any(needle in c for c in cells)
                if hit:
                    matches.append(CsvRow(filename=source.filename, row=int(index) + 1, values={k: str(v) for k, v in record.items()}))

        return CsvLookupOutput(
            query=arguments.query,
            total_matches=len(matches),
            rows=matches[: arguments.max_rows],
            truncated=len(matches) > arguments.max_rows,
        )
