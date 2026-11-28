"""CSV extraction with pandas: one segment per data row.

Each row is rendered as ``column: value; column: value`` so that the row is
self-describing when retrieved on its own (a chunk containing just
"MX-220, 14, 3" would be meaningless to the LLM).
"""

import csv
import io

import pandas as pd

from app.core.exceptions import DocumentProcessingError
from app.schemas.ingestion import ExtractedDocument, Segment
from app.services.ingestion.text_utils import decode_text


def _row_text(columns: list[str], values: list[str]) -> str:
    return "; ".join(f"{col}: {val.strip()}" for col, val in zip(columns, values) if val.strip())


def parse_csv(data: bytes) -> ExtractedDocument:
    try:
        text, encoding = decode_text(data)
    except UnicodeDecodeError as exc:
        raise DocumentProcessingError("The CSV file is not valid text.") from exc

    try:
        # dtype=str keeps part numbers like "00731" intact; no NaN coercion.
        frame = pd.read_csv(io.StringIO(text), dtype=str, keep_default_na=False, skipinitialspace=True)
    except pd.errors.EmptyDataError as exc:
        raise DocumentProcessingError("The CSV file is empty.") from exc
    except (pd.errors.ParserError, csv.Error) as exc:
        raise DocumentProcessingError(f"The CSV file is malformed ({exc}).") from exc

    columns = [str(c).strip() for c in frame.columns]
    if frame.empty:
        raise DocumentProcessingError("The CSV file has a header row but no data rows.")

    segments = []
    for row_number, values in enumerate(frame.itertuples(index=False, name=None), start=1):
        row_text = _row_text(columns, [str(v) for v in values])
        if row_text:
            segments.append(Segment(text=row_text, kind="row", row=row_number))

    if not segments:
        raise DocumentProcessingError("Every row in the CSV file is empty.")
    return ExtractedDocument(
        segments=segments,
        metadata={"row_count": len(frame), "columns": columns, "encoding": encoding},
    )
