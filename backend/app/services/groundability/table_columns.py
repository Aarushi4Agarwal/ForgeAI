"""Table rule for the groundability guard: a topic that names a CSV column is grounded by it.

Semantic retrieval is weak at this. A requirement topic such as "Lead times in
days" scores only ~0.19 against a catalogue row rendered as
``part_number: ND-FI-4410; ...; lead_time_days: 21`` (observed in the
ship-spares demo), so the guard marked lead times *unsupported* and the agent
would have refused the catalogue's core questions. Yet a column with a value
in every row answers exactly that topic for every part.

The rule is deliberately strict (deterministic, no LLM):

* either the column's words (``lead_time_days`` -> lead, time, day; abbreviations
  such as ``min``/``qty`` expanded) **all** appear in the topic and cover at least
  half of the topic's own content words (generic attribute words such as level,
  status or name ignored): "Criticality levels" matches ``criticality``, but
  "Equipment maintenance intervals" does not match ``equipment``;
* or the topic's content words all appear in the column name and are not just a
  unit: "Price" matches ``unit_price_usd`` (seen in the final demo run), "USD" alone
  matches nothing.
"""

from __future__ import annotations

import math
import re
from dataclasses import dataclass

from app.schemas.ingestion import Chunk

ABBREVIATIONS = {"min": "minimum", "max": "maximum", "qty": "quantity", "no": "number", "num": "number",
                 "desc": "description", "pn": "part number", "id": "identifier"}
STOP_WORDS = {"in", "of", "the", "and", "for", "per", "a", "an", "by", "to", "or", "with"}
GENERIC = {"level", "statu", "name", "value", "detai", "infor", "list", "data", "recor", "type"}
UNITS = {"usd", "eur", "day", "hour", "week", "kg"}  # a unit alone never names a column
_WORD = re.compile(r"[a-z0-9]+")


def stem(word: str) -> str:
    if word.endswith("ies") and len(word) > 4:
        word = word[:-3] + "y"
    elif word.endswith("s") and len(word) > 3:
        word = word[:-1]
    return word[:5]


def words(text: str, *, expand: bool = False) -> set[str]:
    tokens = _WORD.findall(text.lower().replace("_", " "))
    if expand:
        tokens = [w for t in tokens for w in ABBREVIATIONS.get(t, t).split()]
    return {stem(t) for t in tokens if t not in STOP_WORDS}


@dataclass(frozen=True)
class ColumnMatch:
    filename: str
    column: str
    rows: int  # rows that have a value in this column

    def rationale(self) -> str:
        return (f"Column '{self.column}' of {self.filename} has a value in {self.rows} rows, so every row answers "
                "this topic (deterministic table rule: the topic names the column).")


def table_columns(chunks: list[Chunk]) -> dict[tuple[str, str], int]:
    """(filename, column) -> number of rows with a value, read from CSV row chunks."""
    counts: dict[tuple[str, str], int] = {}
    for chunk in chunks:
        if chunk.kind != "row":
            continue
        for line in chunk.text.splitlines():
            for part in line.split("; "):
                if ":" in part:
                    key = (chunk.filename, part.split(":", 1)[0].strip())
                    counts[key] = counts.get(key, 0) + 1
    return counts


def match_column(topic: str, columns: dict[tuple[str, str], int]) -> ColumnMatch | None:
    topic_words = words(topic, expand=True)
    core = topic_words - GENERIC
    best: tuple[int, ColumnMatch] | None = None
    for (filename, column), rows in columns.items():
        column_words = words(column, expand=True)
        if not column_words:
            continue
        if column_words <= topic_words:  # "Lead times in days" names lead_time_days
            overlap = len(column_words & core)
            if overlap < max(1, math.ceil(len(core) / 2)):
                continue
        elif core - UNITS and core <= column_words:  # "Price" is part of unit_price_usd
            overlap = len(core)
        else:
            continue
        if best is None or overlap > best[0]:
            best = (overlap, ColumnMatch(filename, column, rows))
    return best[1] if best else None
