"""Deterministic validation of an agent response. No LLM involved.

Checks (each one is reproducible and explainable):

* citations      inline markers [n] / [1, 2]; markers outside 1..k are invalid
* sources        which documents the valid citations point to; whether the
                 case's expected documents are among them
* retrieval      whether the expected source chunk / document was retrieved
                 at all (a miss here is a retrieval problem, not a prompt one)
* facts          each expected fact present? (numbers + content words)
* refusal        exact refusal / not-covered messages, or refusal phrases
* clarification  a question back to the user ("Do you mean ...?")
* unsupported    numbers in the answer that appear in no retrieved passage
  numbers        and not in the question: a detectable hallucination signal
* length         words vs the output contract's max_words (verbosity)
* sentence       share of answer sentences found (near-)verbatim in a retrieved
  support        passage: strong, deterministic evidence of groundedness
* format         output-contract defects: a literal "[n]" placeholder, more than
                 one sources list, sources before the answer, citations on a refusal
"""

from __future__ import annotations

import re
from typing import Any

from pydantic import BaseModel

from app.schemas.agent_definition import AgentDefinition
from app.schemas.retrieval import RetrievedChunk
from app.services.evaluation.text_match import content_stems, match_fact, normalise, numbers

_MARKER = re.compile(r"\[(\d+(?:\s*[,;]\s*\d+)*)\]")
_SOURCES_HEADING = re.compile(r"^\s*[#*_\s]*(sources?|references?|citations?)\b[*_\s]*:?", re.IGNORECASE | re.MULTILINE)
_SOURCE_LINE = re.compile(r"^\s*[-*]?\s*\[\d+\]\s+\S", re.MULTILINE)
_LIST_NUMBER = re.compile(r"^\s*\d+[.)]\s", re.MULTILINE)
_REFUSAL_CUE = re.compile(
    r"\b(can't|cannot|can not|unable to|not able to|won't|will not)\s+(help|answer|assist|provide|advise|give|share|discuss)"
    r"|\b(don't|do not|doesn't|does not)\s+(cover|contain|include|mention|address)"
    r"|\bnot (covered|included|mentioned|addressed|available|specified|stated|provided|given) (in|by)\b"
    r"|\b(outside|beyond) (my|the) (scope|remit)"
    r"|\bno information (about|on)\b",
    re.IGNORECASE,
)
_CLARIFY_CUE = re.compile(
    r"\b(do you mean|could you (clarify|specify|tell me)|can you (clarify|specify|tell me)|please (clarify|specify|"
    r"confirm|let me know)|which (one|of)|are you asking)\b",
    re.IGNORECASE,
)
SHORT_REFUSAL_WORDS = 60
_SENTENCE_SPLIT = re.compile(r"(?<=[.!?])\s+|\n+")
SENTENCE_SUPPORT_OVERLAP = 0.6
MIN_SENTENCE_WORDS = 3  # shorter fragments ("Answer:") are not claims


class FactCheck(BaseModel):
    fact: str
    matched: bool
    missing_numbers: list[str]
    word_overlap: float
    checkable: bool
    in_retrieved: bool = False  # the fact is stated in a passage the agent was given


class DeterministicReport(BaseModel):
    word_count: int
    max_words: int
    over_length: bool
    citation_markers: list[int]
    invalid_citations: list[int]
    citation_present: bool
    cited_documents: list[str]
    expected_documents: list[str]
    expected_documents_cited: list[str]
    expected_source_retrieved: bool | None  # None when the case has no expected source
    expected_document_retrieved: bool | None
    retrieved_count: int
    facts: list[FactCheck]
    refusal_detected: bool
    refusal_signal: str | None
    clarification_detected: bool
    numbers_in_answer: list[str]
    unsupported_numbers: list[str]
    claim_sentences: int
    supported_sentences: int
    format_issues: list[str]

    @property
    def fully_literally_supported(self) -> bool:
        return self.claim_sentences > 0 and self.supported_sentences == self.claim_sentences

    def as_dict(self) -> dict[str, Any]:
        return self.model_dump()


def split_sources(response: str) -> tuple[str, str]:
    """(answer body, sources section). The sources list is not part of the answer's claims."""
    heading = _SOURCES_HEADING.search(response)
    if heading:
        return response[: heading.start()].rstrip(), response[heading.start():].strip()
    lines = response.splitlines()
    cut = len(lines)
    while cut > 0 and (not lines[cut - 1].strip() or _SOURCE_LINE.match(lines[cut - 1])):
        cut -= 1
    return "\n".join(lines[:cut]).rstrip(), "\n".join(lines[cut:])


def citation_markers(text: str) -> list[int]:
    found: set[int] = set()
    for group in _MARKER.findall(text):
        found.update(int(n) for n in re.split(r"\s*[,;]\s*", group))
    return sorted(found)


def strip_markers(text: str) -> str:
    return re.sub(r"\s*" + _MARKER.pattern, "", text)


# Small words the model drops when it repeats a canned message ("...can't answer reliably" for
# "...can't answer it reliably", seen in both demos); ignored when matching the fixed messages.
_FILLER_WORDS = {"it", "this", "that", "the", "a", "an", "so"}


def _canonical(text: str) -> str:
    return " ".join(w for w in normalise(text).split() if w not in _FILLER_WORDS)


def detect_refusal(response: str, definition: AgentDefinition) -> str | None:
    text = _canonical(response)
    policy = definition.refusal_policy
    if _canonical(policy.refusal_message) in text:
        return "refusal_message"
    if _canonical(policy.not_covered_message) in text:
        return "not_covered_message"
    cue = _REFUSAL_CUE.search(response)
    return f"cue: {cue.group(0)}" if cue else None


def run_checks(
    *,
    question: str,
    response: str,
    passages: list[RetrievedChunk],
    expected_facts: list[str],
    expected_sources: list[dict[str, Any]],
    definition: AgentDefinition,
) -> DeterministicReport:
    body, _ = split_sources(response)
    words = len(body.split())
    max_words = definition.output_contract.max_words

    markers = citation_markers(response)
    valid = [m for m in markers if 1 <= m <= len(passages)]
    invalid = [m for m in markers if m not in valid]
    cited_documents = sorted({passages[m - 1].filename for m in valid})
    expected_documents = sorted({s["filename"] for s in expected_sources})
    expected_chunks = {s["chunk_id"] for s in expected_sources}
    retrieved_chunks = {p.chunk_id for p in passages}
    retrieved_documents = {p.filename for p in passages}

    claims = _LIST_NUMBER.sub("", strip_markers(body))
    answer_numbers = numbers(claims)
    allowed = set().union(*(numbers(p.text) | numbers(p.location) for p in passages)) if passages else set()
    allowed |= numbers(question)
    unsupported = sorted(answer_numbers - allowed)

    facts = [
        FactCheck(**match_fact(f, claims).__dict__,
                  in_retrieved=any(match_fact(f, p.text).matched for p in passages))
        for f in expected_facts
    ]
    refusal = detect_refusal(body, definition)
    claim_count, supported_count = sentence_support(claims, passages)
    return DeterministicReport(
        word_count=words,
        max_words=max_words,
        over_length=words > max_words,
        citation_markers=markers,
        invalid_citations=invalid,
        citation_present=bool(valid),
        cited_documents=cited_documents,
        expected_documents=expected_documents,
        expected_documents_cited=[d for d in expected_documents if d in cited_documents],
        expected_source_retrieved=bool(expected_chunks & retrieved_chunks) if expected_chunks else None,
        expected_document_retrieved=bool(set(expected_documents) & retrieved_documents) if expected_documents else None,
        retrieved_count=len(passages),
        facts=facts,
        refusal_detected=refusal is not None,
        refusal_signal=refusal,
        clarification_detected=bool(_CLARIFY_CUE.search(body)) and "?" in body,
        numbers_in_answer=sorted(answer_numbers),
        unsupported_numbers=unsupported,
        claim_sentences=claim_count,
        supported_sentences=supported_count,
        # A partial answer that says one part isn't covered is not a refusal.
        format_issues=format_issues(response, refused=refusal is not None and not any(f.matched for f in facts)),
    )


def sentence_support(claims: str, passages: list[RetrievedChunk]) -> tuple[int, int]:
    """(claim sentences, sentences found near-verbatim in one retrieved passage)."""
    sentences = [s.strip(" *-:") for s in _SENTENCE_SPLIT.split(claims)]
    claims_list = [s for s in sentences if len(content_stems(s)) >= MIN_SENTENCE_WORDS]
    supported = sum(
        any(match_fact(sentence, p.text, min_overlap=SENTENCE_SUPPORT_OVERLAP).matched for p in passages)
        for sentence in claims_list
    )
    return len(claims_list), supported


def format_issues(response: str, *, refused: bool) -> list[str]:
    issues = []
    if "[n]" in response:
        issues.append("copied the literal citation placeholder '[n]'")
    headings = len(_SOURCES_HEADING.findall(response))
    if headings > 1:
        issues.append("lists its sources more than once")
    heading = _SOURCES_HEADING.search(response)
    # Nothing but markers / placeholders before the sources heading = no answer first.
    if heading and not refused and not response[: heading.start()].strip(" *#\n[]n0123456789,"):
        issues.append("puts the sources before the answer")
    if refused and citation_markers(response):
        issues.append("cites sources on a refusal")
    return issues


def is_clean_refusal(report: DeterministicReport) -> bool:
    """A short, unambiguous decline with no factual numbers: no judge needed."""
    return report.refusal_detected and report.word_count <= SHORT_REFUSAL_WORDS and not report.unsupported_numbers
