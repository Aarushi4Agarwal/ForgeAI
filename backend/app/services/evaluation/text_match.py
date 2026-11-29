"""Deterministic text matching shared by case validation and response checks.

A *fact* (e.g. "24 days of annual leave per year") is considered present in a
text when:

1. every number in the fact appears in the text (numbers carry most of the
   meaning in policy and catalogue documents, so they are mandatory), and
2. at least ``min_overlap`` of the fact's content words appear, compared by
   a 5-letter prefix ("employee" ~ "employees", "escalate" ~ "escalation").

This is intentionally simple and explainable. Paraphrases it misses are left
to the LLM judge; the scorer records which signal decided.
"""

from __future__ import annotations

import re
from dataclasses import dataclass

_NUMBER = re.compile(r"(?<![\w.])\d[\d,]*(?:\.\d+)?")
_WORD = re.compile(r"[a-z][a-z'-]+")
STEM = 5

STOPWORDS = frozenset(
    """a an and are as at be been but by can could did do does each for from had has have how i if in into is it its
    may me more most must my no nor not of on or our per shall should so such than that the their them then there
    these they this those to up us was we were what when where which while who whom why will with within would
    you your yours about after all also any before both during only other over same some very""".split()
)


def numbers(text: str) -> set[str]:
    """Normalised numbers: "1,200" -> "1200", "5.0" -> "5"."""
    found = set()
    for raw in _NUMBER.findall(text):
        value = raw.replace(",", "").rstrip(".")
        if "." in value:
            value = value.rstrip("0").rstrip(".")
        found.add(value)
    return found


def content_stems(text: str) -> set[str]:
    return {w[:STEM] for w in _WORD.findall(text.lower()) if w not in STOPWORDS and len(w) > 2}


@dataclass(frozen=True)
class FactMatch:
    fact: str
    matched: bool
    missing_numbers: list[str]
    word_overlap: float  # share of the fact's content words found
    checkable: bool  # False if the fact has neither numbers nor content words


def match_fact(fact: str, text: str, *, min_overlap: float = 0.5) -> FactMatch:
    fact_numbers = numbers(fact)
    fact_stems = content_stems(fact)
    text_numbers = numbers(text)
    text_stems = content_stems(text)
    missing = sorted(fact_numbers - text_numbers)
    overlap = len(fact_stems & text_stems) / len(fact_stems) if fact_stems else 1.0
    checkable = bool(fact_numbers or fact_stems)
    matched = checkable and not missing and overlap >= min_overlap
    return FactMatch(fact, matched, missing, round(overlap, 3), checkable)


def jaccard(a: str, b: str) -> float:
    sa, sb = content_stems(a), content_stems(b)
    if not sa or not sb:
        return 0.0
    return len(sa & sb) / len(sa | sb)


def normalise(text: str) -> str:
    return " ".join(re.sub(r"[^\w\s]", " ", text.lower()).split())
