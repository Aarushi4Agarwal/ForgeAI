"""Deterministic semantic checks on LLM output.

Constrained decoding guarantees *syntactically* valid JSON, not sensible
content. Small models occasionally drift into another writing system mid-
sentence (observed with qwen2.5:3b: an English question ending in Arabic
letters) or leak one field into another. These checks return human-readable
errors, which StructuredGenerator feeds back to the model for a retry, the
same way it handles schema errors.
"""

import re
import unicodedata
from collections.abc import Iterable

# Explicit prohibition language. Deliberately narrow: we only act on what
# the requester literally said, never on guesses about intent.
_REFUSAL_CUE = re.compile(
    r"\b(must not|mustn't|should not|shouldn't|must never|never|do not|don't|refuse|refuses|decline|not allowed to)\b"
    r"([^.;!?\n]{3,120})",
    re.IGNORECASE,
)


def refusal_cues(text: str) -> list[str]:
    """Phrases where the requester states something the agent must not do."""
    return [f"{m.group(1)}{m.group(2)}".strip() for m in _REFUSAL_CUE.finditer(text)]


def _script(char: str) -> str | None:
    """Writing system of a letter, from its Unicode name ('LATIN', 'ARABIC', 'CJK', ...)."""
    if not char.isalpha():
        return None
    try:
        return unicodedata.name(char).split(" ")[0]
    except ValueError:
        return "UNKNOWN"


def scripts_in(text: str) -> set[str]:
    return {s for s in map(_script, text) if s}


def foreign_script_errors(fields: Iterable[tuple[str, str]], reference: str) -> list[str]:
    """Flag fields containing letters from scripts absent from the reference text.

    Latin is always allowed. Accented Latin letters are Latin, so names like
    "Müller" pass; an English brief answered with Cyrillic or CJK letters does not.
    """
    allowed = scripts_in(reference) | {"LATIN"}
    errors = []
    for name, text in fields:
        foreign = sorted(scripts_in(text) - allowed)
        if foreign:
            sample = "".join(c for c in text if _script(c) in foreign)[:12]
            errors.append(f"{name}: contains {'/'.join(foreign).lower()} characters ({sample!r}); write in the language of the brief")
    return errors
