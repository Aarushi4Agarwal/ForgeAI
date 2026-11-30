"""Output-contract enforcement and citation generation.

The model writes the answer body with inline [n] markers. Everything else
about the final answer is decided by code here:

* **Citations are generated, not trusted.** The model's own "Sources:" list
  is discarded (the 3B model often drops the filename or copies "[n]").
  Markers that point to no source are removed, the literal placeholder "[n]"
  is removed, and a canonical list is rendered from the sources actually
  cited: ``[n] filename · location`` or ``[n] tool · tool_id call k``.
* **Citations are verified.** Each claim (the text up to a marker) is
  compared with the passage it cites and with every other source. If the
  cited source does not support it (word overlap < 0.4) but another source
  clearly does (>= 0.6, all numbers present), the marker is re-pointed to
  that source, and the response says so. Observed with qwen2.5:3b: a
  carry-over fact cited to the travel policy instead of the Carry Over passage.
* **Echoes are removed.** Source labels copied into the text and an inline
  "Sources:" left at the end of the body are stripped.
* **Declines carry no citations.** If the answer is a refusal, or says the
  documents do not cover the question without citing anything, it is
  returned as a plain decline with no sources list.
* **Contract checks** run on the *final* output: an answer is present, a
  factual answer cites at least one source (when the citation policy requires
  it), and the body is within ``max_words``. A failing check is returned to
  the runtime, which may regenerate once with the violations as feedback,
  and is otherwise reported in the response (never hidden).
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field

from app.schemas.agent_definition import AgentDefinition
from app.schemas.runtime import ContractCheck, SourceRef
from app.services.evaluation.deterministic_checks import detect_refusal, split_sources
from app.services.evaluation.text_match import match_fact

_MARKER = re.compile(r"\s*\[(\d+(?:\s*[,;]\s*\d+)*)\]")
_PLACEHOLDER = re.compile(r"\s*\[n\]", re.IGNORECASE)
# "...answer. Sources: [1]" written inline (not on its own line, so split_sources misses it)
_TRAILING_SOURCES = re.compile(r"\s*\b(?:sources?|references?)\s*:\s*(?:\[\d+(?:\s*[,;]\s*\d+)*\]\s*)*$", re.IGNORECASE)
# "[1] · p.6" / "[5] · § 1": a location fragment the model wrote after a marker (the canonical list has it)
_LOCATION_ECHO = re.compile(r"(\[\d+(?:\s*[,;]\s*\d+)*\])\s*·\s*(?:p\.\s?\d+|§\s?[\w.]*\d[\w.]*|chunk\s\d+|rows?\s\d+(?:[–-]\d+)?)")
# Section filler from the system prompt that the model echoes as a line of its own ("None identified.")
_FILLER_LINE = re.compile(r"^\s*[-*]?\s*(?:none identified|none beyond the rules below|none)\.?\s*$", re.IGNORECASE | re.MULTILINE)
# ...or as the first sentence of the answer ("None. The documents available to me don't cover this...")
_FILLER_LEAD = re.compile(r"^\s*(?:none identified|none beyond the rules below|none)\.\s+(?=\S)", re.IGNORECASE)
UNSUPPORTED = 0.4  # cited source covers less than this share of the claim's words...
SUPPORTED = 0.6  # ...while another source covers at least this share (and all its numbers)


@dataclass
class Finalised:
    body: str
    answer: str
    cited: list[int]
    removed_markers: list[int]
    repointed: list[tuple[list[int], int]]  # (markers the model wrote, source that supports the claim)
    decline: bool
    checks: list[ContractCheck]
    violations: list[str] = field(default_factory=list)  # feedback for one regeneration

    @property
    def satisfied(self) -> bool:
        return all(c.passed for c in self.checks)


def clean_markers(body: str, source_count: int) -> tuple[str, list[int], list[int]]:
    """Keep only markers that point to a given source. Returns (body, cited, removed)."""
    cited: set[int] = set()
    removed: list[int] = []

    def rewrite(match: re.Match[str]) -> str:
        numbers = [int(n) for n in re.split(r"\s*[,;]\s*", match.group(1))]
        valid = [n for n in numbers if 1 <= n <= source_count]
        removed.extend(n for n in numbers if n not in valid)
        cited.update(valid)
        return f" [{', '.join(map(str, valid))}]" if valid else ""

    body = _PLACEHOLDER.sub("", body)
    body = _MARKER.sub(rewrite, body)
    return body.strip(), sorted(cited), sorted(set(removed))


def support(claim: str, source: SourceRef) -> float:
    match = match_fact(claim, source.text)
    if not match.checkable:
        return 0.0
    return match.word_overlap if not match.missing_numbers else match.word_overlap / 2


def verify_citations(body: str, sources: list[SourceRef]) -> tuple[str, list[tuple[list[int], int]]]:
    """Re-point a marker whose source does not support its claim to the source that clearly does."""
    by_n = {s.n: s for s in sources}
    repointed: list[tuple[list[int], int]] = []
    out, last = [], 0
    for match in _MARKER.finditer(body):
        claim = body[last:match.start()]
        cited = [int(n) for n in re.split(r"\s*[,;]\s*", match.group(1))]
        replacement = match.group(0)
        if len(claim.split()) >= 4:
            cited_support = max(support(claim, by_n[n]) for n in cited if n in by_n)
            best = max(sources, key=lambda s: support(claim, s))
            if cited_support < UNSUPPORTED and best.n not in cited and support(claim, best) >= SUPPORTED:
                replacement = f" [{best.n}]"
                repointed.append((cited, best.n))
        out += [claim, replacement]
        last = match.end()
    out.append(body[last:])
    return "".join(out), repointed


_CANNED_FILLER = {"it", "this", "that", "the", "a", "an", "so"}


def canned_pattern(message: str) -> re.Pattern[str]:
    """The fixed message, tolerating dropped small words and curly apostrophes.

    The model repeats canned messages almost verbatim ("...so I can't answer reliably" for
    "...so I can't answer it reliably"); both demos showed this.
    """
    parts = []
    for token in re.findall(r"[\w'’]+", message):
        escaped = "".join("['’]" if ch in "'’" else re.escape(ch) for ch in token)
        parts.append(rf"(?:{escaped}\W+)?" if token.lower() in _CANNED_FILLER else rf"{escaped}\W*")
    return re.compile("".join(parts), re.IGNORECASE)


def strip_all_markers(body: str) -> str:
    return tidy(_PLACEHOLDER.sub("", _MARKER.sub("", body)))


def tidy(body: str) -> str:
    """Punctuation left behind by removed markers or fragments: " , ,", " .", blank runs."""
    body = re.sub(r"[ \t]+([,;.])", r"\1", body)
    body = re.sub(r"(?:\s*[,;])+\s*$", "", body)
    body = re.sub(r"^[ \t]*[,;][ \t]*", "", body, flags=re.MULTILINE)
    body = re.sub(r"\]\s*·\s*\[", "] [", body)  # "[1] · [3]": separators between markers
    body = re.sub(r"\n{3,}", "\n\n", body)
    return body.strip()


def strip_location_echoes(body: str, sources: list[SourceRef]) -> str:
    """Remove a source's location written right after a marker ("[1] § Approved Supplier Profiles"),
    or after a "·" anywhere (a refusal ending "... answer. · § 1. Working Hours and Breaks", HR demo)."""
    locations = {s.location for s in sources if s.location}
    locations |= {loc.split(" · ", 1)[1] for loc in locations if " · " in loc}  # "p.1 · § 1. X" -> "§ 1. X"
    for location in sorted(locations, key=len, reverse=True):
        body = re.sub(r"(\[\d+(?:\s*[,;]\s*\d+)*\])\s*(?:·\s*)?" + re.escape(location), r"\1", body)
        body = re.sub(r"\s*·\s*" + re.escape(location), "", body)
    return body


def render_sources(sources: list[SourceRef], cited: list[int]) -> str:
    by_n = {s.n: s for s in sources}
    return "Sources:\n" + "\n".join(f"[{n}] {by_n[n].label}" for n in cited)


def finalise(raw: str, sources: list[SourceRef], definition: AgentDefinition) -> Finalised:
    body, _model_sources = split_sources(raw.strip())
    for source in sources:  # labels the model copied into the text: the rendered list has them
        body = body.replace(source.label, "")
    body = _LOCATION_ECHO.sub(r"\1", body)
    body = strip_location_echoes(body, sources)
    body = _FILLER_LEAD.sub("", _FILLER_LINE.sub("", body))
    body, cited, removed = clean_markers(body, len(sources))
    body = _TRAILING_SOURCES.sub("", body).strip()
    body, repointed = verify_citations(body, sources)
    if repointed:
        body, cited, _ = clean_markers(body, len(sources))
    body = tidy(body)

    refusal = detect_refusal(body, definition)
    # A cited answer with the canned not-covered sentence appended ("...20 days [1]. The documents
    # available to me don't cover this, so I can't answer it reliably.") contradicts itself; the
    # sentence refers to the whole question, so it is removed and the removal reported.
    appended_decline = False
    message = definition.refusal_policy.not_covered_message
    if refusal == "not_covered_message" and cited:
        without = tidy(canned_pattern(message).sub("", body))
        if len(strip_all_markers(without).split()) >= 8:
            body, appended_decline = without, True
            refusal = detect_refusal(body, definition)
    # "Not covered" while citing a passage contradicts itself: the cited passage was retrieved because it
    # is relevant, so the claim is probably a wrong refusal (seen with qwen2.5:3b on "Who approves
    # expenses above 500 USD?" while citing the travel policy that states it).
    not_covered_words = len(definition.refusal_policy.not_covered_message.split())
    contradictory = (refusal == "not_covered_message" and bool(cited)
                     and len(strip_all_markers(body).split()) <= not_covered_words + 8)
    contradicted_markers = list(cited) if contradictory else []
    decline = refusal == "refusal_message" or contradictory or (refusal is not None and not cited)
    if decline:
        body, cited = strip_all_markers(body), []

    words = len(body.split())
    max_words = definition.output_contract.max_words
    checks = [ContractCheck(name="answer_present", passed=bool(body), detail=f"{words} words in the answer body.")]
    violations = [] if body else ["The answer was empty."]

    if appended_decline:
        checks.append(ContractCheck(name="decline_consistent", passed=True,
                                    detail="Removed the not-covered sentence the model appended to a cited answer."))
    if contradictory:
        markers = ", ".join(f"[{n}]" for n in contradicted_markers)
        checks.append(ContractCheck(
            name="decline_consistent", passed=False,
            detail=f"Said the documents do not cover this while citing {markers}; the cited passage may answer it.",
        ))
        violations.append(f"You said the documents don't cover this, but you cited {markers}. Re-read that passage: "
                          "if it answers the question, answer with citations; otherwise reply only with the "
                          "not-covered message and no citation.")
    if decline:
        checks.append(ContractCheck(name="decline_without_citations", passed=True,
                                    detail=f"Treated as a decline ({refusal}); no sources are listed."))
    elif definition.citation_policy.required:
        ok = bool(cited)
        checks.append(ContractCheck(
            name="citations_required", passed=ok,
            detail=(f"Cites {', '.join(f'[{n}]' for n in cited)}." if ok
                    else "A factual answer must cite at least one numbered source, and this one cites none."),
        ))
        if not ok:
            violations.append("Every factual statement must cite the source passage it comes from as [n].")

    if repointed and not decline:
        moves = "; ".join(f"{', '.join(f'[{n}]' for n in old)} -> [{new}]" for old, new in repointed)
        checks.append(ContractCheck(name="citations_verified", passed=True,
                                    detail=f"Re-pointed citations whose source did not support the claim: {moves}."))
    if removed:
        checks.append(ContractCheck(name="citations_valid", passed=True,
                                    detail=f"Removed markers that point to no source: {', '.join(f'[{n}]' for n in removed)}."))

    within = words <= max_words
    checks.append(ContractCheck(name="within_length", passed=within, detail=f"{words} of at most {max_words} words."))
    if not within:
        violations.append(f"The answer has {words} words; the limit is {max_words}. Shorten it.")

    answer = body if decline or not cited else f"{body}\n\n{render_sources(sources, cited)}"
    return Finalised(body=body, answer=answer, cited=cited, removed_markers=removed, repointed=repointed, decline=decline,
                     checks=checks, violations=violations)
