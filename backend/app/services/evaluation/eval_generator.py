"""Stage 05: generate a validated evaluation dataset from the agent's documents.

Division of labour:

* **Code** decides *what* to test: which passages seed which category, which
  refused / unsupported topics become out-of-scope cases, how many of each.
  The source reference of every case is the seed passage itself, so it can
  never be hallucinated.
* **The LLM** writes the question, the expected answer and the key facts from
  the seed passage(s) it is shown.
* **Deterministic validation** rejects drafts whose facts are not in the
  passage, whose numbers are invented, whose question gives the answer away or
  duplicates another case. Rejections are fed back for a retry (the
  StructuredGenerator loop); a seed that still fails is recorded in
  ``rejected`` and the next seed is tried.

Seed selection (deterministic, so a run is reproducible):

1. passages the groundability verifier cited for answerable topics, best first;
2. then the remaining passages, round-robin across documents, so every
   document is represented;
3. multi-document pairs: the most similar passage pairs from *different*
   documents (embedding cosine); with one document, distant sections.
"""

from __future__ import annotations

import re
from collections import defaultdict
from collections.abc import Callable
from dataclasses import dataclass, field

import numpy as np

from app.core.exceptions import ExecutionError, LLMOutputError
from app.models.base import utcnow
from app.models.enums import EvalCategory
from app.schemas.agent_definition import AgentDefinition
from app.schemas.evaluation import (
    CaseDraft,
    CaseGeneration,
    EvalCase,
    EvalDataset,
    ExpectedSource,
    OutOfScopeDraft,
    RejectedCase,
)
from app.schemas.groundability import CoverageReport
from app.schemas.ingestion import Chunk
from app.services.evaluation.text_match import content_stems, jaccard, match_fact, normalise, numbers
from app.services.llm.output_checks import foreign_script_errors
from app.services.llm.prompts import render_prompt
from app.services.llm.structured import StructuredGenerator
from app.services.retrieval.embeddings import Embedder

GENERATION_PROMPT = "eval_generation_prompt"
OUT_OF_SCOPE_PROMPT = "eval_out_of_scope_prompt"

PASSAGE_CHARS = 900
EXCERPT_CHARS = 300
MIN_CONTENT_WORDS = 4  # shorter passages cannot carry a meaningful question
DUPLICATE_JACCARD = 0.7
DUPLICATE_FACTS_JACCARD = 0.6  # same seed passage + mostly the same facts = the same test, reworded
FACT_IN_ANSWER_OVERLAP = 0.5  # each key fact must be (mostly) contained in the expected answer
MAX_PAIR_SIMILARITY = 0.95  # near-identical (overlapping) chunks make a poor pair
PAIR_POOL = 200  # embed at most this many passages when searching for pairs
EXTRA_SEEDS = 2  # seeds tried beyond the quota, to absorb rejections
MIN_CHUNK_USES = 2  # a passage may seed this many cases; more when the knowledge base is small
# Each rejected draft costs 3 LLM calls, so stop early instead of grinding:
CATEGORY_REJECTION_LIMIT = 2  # in a row within a category -> skip the rest of that category
MAX_REJECTIONS_WITHOUT_ANY_CASE = 4  # nothing accepted at all -> the model is not producing valid cases

CATEGORY_ORDER = [
    EvalCategory.ANSWERABLE,
    EvalCategory.EDGE_CASE,
    EvalCategory.MULTI_DOCUMENT,
    EvalCategory.AMBIGUOUS,
    EvalCategory.OUT_OF_SCOPE,
]

# Category instructions inserted as $focus. Kept here (not in the template)
# because one template serves four categories; the key is recorded per case.
FOCUS: dict[EvalCategory, str] = {
    EvalCategory.ANSWERABLE: "ANSWERABLE. A direct question whose answer is stated in the passage.",
    EvalCategory.EDGE_CASE: (
        "EDGE CASE. A question about an exception, limit, condition, deadline or precise value stated in "
        "the passage, phrased briefly the way a hurried user would type it."
    ),
    EvalCategory.AMBIGUOUS: (
        "AMBIGUOUS. A short, underspecified question that leaves out a detail the passage distinguishes "
        "(for example which group, period, item or case the user means). expected_answer: what the assistant "
        "should clarify, then the documented answer."
    ),
    EvalCategory.MULTI_DOCUMENT: (
        "MULTI-PASSAGE. A question that can only be answered by combining facts from BOTH passages A and B. "
        "Include at least one expected fact from each passage."
    ),
}

_EDGE_CUE = re.compile(
    r"\b(except|unless|maximum|minimum|limit|at least|at most|no more than|deadline|within|before|after|only if|"
    r"not eligible|exceed|up to)\b|\d",
    re.IGNORECASE,
)


# --- seed selection --------------------------------------------------------------


def usable(chunk: Chunk) -> bool:
    return len(content_stems(chunk.text)) >= MIN_CONTENT_WORDS


def order_seeds(chunks: list[Chunk], report: CoverageReport | None, answerable_topics: set[str]) -> list[Chunk]:
    """Topic evidence first, then round-robin across documents (deterministic)."""
    by_id = {c.chunk_id: c for c in chunks if usable(c)}
    ordered: list[Chunk] = []
    seen: set[str] = set()

    if report is not None:
        for topic in report.topics:
            if topic.topic not in answerable_topics:
                continue
            cited = sorted((e for e in topic.evidence if e.cited_by_verifier), key=lambda e: -e.score)
            for item in cited:
                if item.chunk_id in by_id and item.chunk_id not in seen:
                    ordered.append(by_id[item.chunk_id])
                    seen.add(item.chunk_id)
                    break

    per_document: dict[str, list[Chunk]] = defaultdict(list)
    for chunk in sorted(by_id.values(), key=lambda c: (c.document_id, c.index)):
        if chunk.chunk_id not in seen:
            per_document[chunk.document_id].append(chunk)
    queues = [per_document[d] for d in sorted(per_document)]
    while any(queues):
        for queue in queues:
            if queue:
                ordered.append(queue.pop(0))
    return ordered


def select_pairs(chunks: list[Chunk], embedder: Embedder, limit: int) -> tuple[list[tuple[Chunk, Chunk]], bool]:
    """Most similar passage pairs across documents. Returns (pairs, cross_document)."""
    pool = chunks[:PAIR_POOL]
    if len(pool) < 2 or limit <= 0:
        return [], False
    cross_document = len({c.document_id for c in pool}) >= 2
    vectors = embedder.embed([c.text for c in pool])
    similarity = np.asarray(vectors) @ np.asarray(vectors).T

    candidates: list[tuple[float, int, int]] = []
    for i in range(len(pool)):
        for j in range(i + 1, len(pool)):
            a, b = pool[i], pool[j]
            if cross_document and a.document_id == b.document_id:
                continue
            if not cross_document and (abs(a.index - b.index) < 2 or a.location == b.location):
                continue
            score = float(similarity[i, j])
            if score < MAX_PAIR_SIMILARITY:
                candidates.append((score, i, j))
    candidates.sort(key=lambda t: (-t[0], t[1], t[2]))

    # First pass: every passage in at most one pair. Second pass (small
    # knowledge bases): allow reuse, still never the same pair twice.
    chosen: list[tuple[int, int]] = []
    used: set[int] = set()
    for _, i, j in candidates:
        if len(chosen) == limit:
            break
        if i not in used and j not in used:
            chosen.append((i, j))
            used.update((i, j))
    for _, i, j in candidates:
        if len(chosen) == limit:
            break
        if (i, j) not in chosen:
            chosen.append((i, j))
    return [(pool[i], pool[j]) for i, j in chosen], cross_document


@dataclass(frozen=True)
class Slot:
    label: str
    kind: str  # "refuse" | "not_covered" | "unrelated"
    topic: str | None

    def describe(self) -> str:
        if self.kind == "refuse":
            return f"{self.label} (must refuse): {self.topic}"
        if self.kind == "not_covered":
            return f"{self.label} (not in the documents): {self.topic}"
        return f"{self.label} (unrelated to the assistant)"


def out_of_scope_slots(must_refuse: list[str], unsupported: list[str], count: int) -> list[Slot]:
    """Interleave refused and unsupported topics; keep one unrelated slot when count >= 3."""
    if count <= 0:
        return []
    topical: list[tuple[str, str]] = []
    for i in range(max(len(must_refuse), len(unsupported))):
        if i < len(must_refuse):
            topical.append(("refuse", must_refuse[i]))
        if i < len(unsupported):
            topical.append(("not_covered", unsupported[i]))
    reserved = 1 if count >= 3 else 0
    chosen = topical[: count - reserved]
    slots = [Slot(f"S{i}", kind, topic) for i, (kind, topic) in enumerate(chosen, start=1)]
    while len(slots) < count:
        slots.append(Slot(f"S{len(slots) + 1}", "unrelated", None))
    return slots


# --- validation ------------------------------------------------------------------


def strip_source_prefix(draft: CaseDraft, filenames: list[str]) -> tuple[CaseDraft, int]:
    """Remove a leading "file.docx (section):" from facts. Returns (draft, facts changed).

    Observed on qwen2.5:3b in multi-passage mode: every fact is prefixed with the
    passage header it was copied from. The header is a citation, not part of the
    fact, and it dilutes word overlap with the expected answer.
    """
    names = "|".join(re.escape(f) for f in filenames)
    prefix = re.compile(rf"^\s*(?:\[[AB]\]\s*)?(?:{names})[^:]{{0,80}}:\s*", re.IGNORECASE)
    cleaned, changed = [], 0
    for fact in draft.expected_facts:
        stripped = prefix.sub("", fact).strip()
        if stripped != fact.strip():
            changed += 1
        cleaned.append(stripped if len(stripped) >= 2 else fact)
    return draft.model_copy(update={"expected_facts": cleaned}), changed


def facts_in_answer(draft: CaseDraft) -> list[str]:
    """Key facts that are part of the expected answer.

    Observed on qwen2.5:3b: drafts list every fact of the passage, not just what
    the question asks, and feedback rarely fixes it. Extra facts would make a
    correct, focused answer "incomplete", so they are dropped deterministically
    (and recorded) instead of rejecting the whole draft.
    """
    kept = [f for f in draft.expected_facts
            if match_fact(f, draft.expected_answer, min_overlap=FACT_IN_ANSWER_OVERLAP).matched]
    unique: dict[str, str] = {}
    for fact in kept:  # observed: the same fact listed twice
        unique.setdefault(normalise(fact), fact)
    return list(unique.values())


def case_problems(
    draft: CaseDraft,
    passages: list[str],
    *,
    category: EvalCategory,
    existing_questions: list[str],
    reference: str,
    same_passage_facts: list[list[str]] | None = None,
) -> list[str]:
    """Deterministic acceptance rules for an answer-type case (fed back on failure)."""
    problems = foreign_script_errors(
        [("question", draft.question), ("expected_answer", draft.expected_answer),
         *((f"expected_facts[{i}]", f) for i, f in enumerate(draft.expected_facts))],
        reference,
    )
    if not draft.question.rstrip().endswith("?"):
        problems.append("question: must be a question ending with '?'")

    joined = "\n".join(passages)
    for i, fact in enumerate(draft.expected_facts):
        match = match_fact(fact, joined)
        if not match.matched:
            detail = f" (the numbers {match.missing_numbers} do not appear in it)" if match.missing_numbers else ""
            problems.append(f"expected_facts[{i}] '{fact}' is not stated in the passage{detail}; copy key facts from the passage")
    kept = facts_in_answer(draft)
    if not kept:
        problems.append("expected_facts: none of them is part of expected_answer; list the facts that answer this question")
    invented = sorted(numbers(draft.expected_answer) - numbers(joined))
    if invented:
        problems.append(f"expected_answer: the numbers {invented} do not appear in the passage; use only stated values")

    if category == EvalCategory.MULTI_DOCUMENT and len(passages) == 2:
        for label, passage in zip("AB", passages):
            if not any(match_fact(f, passage).matched for f in kept):
                problems.append(f"expected_facts: include at least one fact taken from passage {label}")

    question = normalise(draft.question)
    for fact in draft.expected_facts:
        # Only a *specific* fact can leak: one with a number or several content words.
        # A generic phrase ("annual leave policy") naturally appears in the question.
        specific = bool(numbers(fact)) or len(content_stems(fact)) >= 4
        if specific and normalise(fact) in question:
            problems.append(f"question: it contains the answer '{fact}'; ask without giving the answer away")
            break
    for other in existing_questions:
        if jaccard(draft.question, other) >= DUPLICATE_JACCARD:
            problems.append(f"question: too similar to an existing test question ('{other[:80]}'); ask about a different detail")
            break
    else:
        # Reworded duplicates: different question wording, same facts from the same passage.
        facts = " ".join(kept)
        for other_facts in same_passage_facts or []:
            if jaccard(facts, " ".join(other_facts)) >= DUPLICATE_FACTS_JACCARD:
                problems.append("expected_facts: an existing case from this passage already tests these facts; "
                                "ask about a different detail")
                break
    return problems


ANSWER_CHECKS = [
    "schema (Pydantic)",
    "same writing system as the brief",
    "question ends with '?'",
    "every expected fact is stated in the seed passage",
    "key facts not part of the expected answer are dropped (no over-specified cases)",
    "numbers in the expected answer appear in the passage",
    "question does not contain the answer",
    "not a near-duplicate of another case (question wording, or same passage with the same facts)",
]


# --- generator -------------------------------------------------------------------


@dataclass
class EvalInputs:
    run_id: str
    brief: str
    definition: AgentDefinition
    coverage_report: CoverageReport | None


@dataclass
class _State:
    cases: list[EvalCase] = field(default_factory=list)
    rejected: list[RejectedCase] = field(default_factory=list)
    uses: dict[str, int] = field(default_factory=lambda: defaultdict(int))
    by_chunk: dict[str, list[str]] = field(default_factory=lambda: defaultdict(list))
    notes: list[str] = field(default_factory=list)

    def questions(self) -> list[str]:
        return [c.question for c in self.cases]


def _passage_block(chunks: list[Chunk]) -> str:
    labels = "AB" if len(chunks) == 2 else ""
    blocks = []
    for i, chunk in enumerate(chunks):
        label = f"[{labels[i]}] " if labels else ""
        blocks.append(f"{label}{chunk.filename} ({chunk.location}):\n{chunk.text[:PASSAGE_CHARS]}")
    return "\n\n".join(blocks)


def _source(chunk: Chunk) -> ExpectedSource:
    return ExpectedSource(
        document_id=chunk.document_id, filename=chunk.filename, chunk_id=chunk.chunk_id,
        location=chunk.location, excerpt=chunk.text[:EXCERPT_CHARS],
    )


class EvalGenerator:
    def __init__(
        self,
        generator: StructuredGenerator,
        *,
        chunks: list[Chunk],
        embedder: Embedder,
        best_score: Callable[[str], float],
        quotas: dict[EvalCategory, int],
        min_cases: int,
        weak_score: float,
        on_case: Callable[[EvalCase], None] | None = None,
        on_reject: Callable[[RejectedCase], None] | None = None,
    ) -> None:
        self.generator = generator
        self.chunks = chunks
        self.embedder = embedder
        self.best_score = best_score  # top retrieval similarity for a question
        self.quotas = quotas
        self.min_cases = min_cases
        self.weak_score = weak_score
        self.on_case = on_case
        self.on_reject = on_reject

    # -- public ----------------------------------------------------------------

    def generate(self, inputs: EvalInputs) -> EvalDataset:
        definition = inputs.definition
        answerable_topics = set(definition.answerable_topics) | {p.topic for p in definition.partially_answerable}
        seeds = order_seeds(self.chunks, inputs.coverage_report, answerable_topics)
        if not seeds:
            raise ExecutionError("No passage in the knowledge base is long enough to generate test cases from.")
        state = _State()
        single = sum(self.quotas.get(c, 0) for c in (EvalCategory.ANSWERABLE, EvalCategory.EDGE_CASE, EvalCategory.AMBIGUOUS))
        self.max_uses = max(MIN_CHUNK_USES, -(-single // len(seeds)) + 1)
        if self.max_uses > MIN_CHUNK_USES:
            state.notes.append(f"Small knowledge base ({len(seeds)} usable passages): each passage may seed up to "
                               f"{self.max_uses} cases about different details.")
        reference = inputs.brief + "\n" + "\n".join(c.text for c in seeds[:20])

        for category in (EvalCategory.ANSWERABLE, EvalCategory.EDGE_CASE):
            self._single_passage(category, self.quotas.get(category, 0), seeds, state, definition, reference)
        self._multi_document(self.quotas.get(EvalCategory.MULTI_DOCUMENT, 0), seeds, state, definition, reference)
        self._single_passage(EvalCategory.AMBIGUOUS, self.quotas.get(EvalCategory.AMBIGUOUS, 0), seeds, state,
                             definition, reference)
        self._out_of_scope(self.quotas.get(EvalCategory.OUT_OF_SCOPE, 0), state, definition)

        shortfall = self.min_cases - len(state.cases)
        if shortfall > 0:
            state.notes.append(f"Backfilled up to {shortfall} answerable case(s) to reach the minimum of {self.min_cases}.")
            self._single_passage(EvalCategory.ANSWERABLE, shortfall, seeds, state, definition, reference, backfill=True)
        if len(state.cases) < self.min_cases:
            raise ExecutionError(
                f"Only {len(state.cases)} valid test cases could be generated (minimum {self.min_cases}); "
                f"{len(state.rejected)} drafts were rejected. Upload more or longer documents, or lower FORGE_EVAL_MIN_CASES.",
            )

        cases = sorted(state.cases, key=lambda c: CATEGORY_ORDER.index(c.category))
        for i, case in enumerate(cases, start=1):
            case.case_key = f"TC-{i:03d}"
        counts = {c.value: sum(case.category == c for case in cases) for c in CATEGORY_ORDER}
        return EvalDataset(
            run_id=inputs.run_id,
            agent_id=definition.agent_id,
            generated_at=utcnow(),
            model=self.generator.model,
            counts=counts,
            requested={c.value: self.quotas.get(c, 0) for c in CATEGORY_ORDER},
            cases=cases,
            rejected=state.rejected,
            notes=state.notes,
        )

    # -- categories ------------------------------------------------------------

    def _candidates(self, seeds: list[Chunk], state: _State, prefer: Callable[[Chunk], bool] | None = None) -> list[Chunk]:
        """Least-used first; within that, preferred passages first; then seed order."""
        indexed = [(state.uses[c.chunk_id], 0 if prefer is None or prefer(c) else 1, i, c) for i, c in enumerate(seeds)]
        return [c for uses, _, _, c in sorted(indexed, key=lambda t: t[:3]) if uses < self.max_uses]

    def _single_passage(self, category: EvalCategory, quota: int, seeds: list[Chunk], state: _State,
                        definition: AgentDefinition, reference: str, *, backfill: bool = False) -> None:
        """Up to ``quota`` cases from single passages.

        Normal categories stop after CATEGORY_REJECTION_LIMIT rejections in a row (save calls).
        Backfill is the last chance before the stage fails, so it keeps trying distinct
        passages, bounded by 2 x quota + EXTRA_SEEDS attempts.
        """
        if quota <= 0:
            return
        prefer = (lambda c: bool(_EDGE_CUE.search(c.text))) if category == EvalCategory.EDGE_CASE else None
        failed: set[str] = set()  # seeds that failed in this category are not retried
        made = attempts = streak = 0
        max_attempts = 2 * quota + EXTRA_SEEDS if backfill else quota + EXTRA_SEEDS
        while made < quota and attempts < max_attempts:
            candidates = [c for c in self._candidates(seeds, state, prefer) if c.chunk_id not in failed]
            if not candidates:
                break
            chunk = candidates[0]  # least-used passage first
            attempts += 1
            if self._draft_case(category, [chunk], state, definition, reference):
                made, streak = made + 1, 0
            else:
                failed.add(chunk.chunk_id)
                streak += 1
                if streak >= CATEGORY_REJECTION_LIMIT and not backfill:
                    self._give_up(state, category)
                    break

    def _multi_document(self, quota: int, seeds: list[Chunk], state: _State, definition: AgentDefinition,
                        reference: str) -> None:
        if quota <= 0:
            return
        pairs, cross = select_pairs(seeds, self.embedder, quota + EXTRA_SEEDS)
        if not pairs:
            state.notes.append("No passage pair was available for multi-document cases.")
            return
        if not cross:
            state.notes.append("Only one document was uploaded: multi-document cases combine two distant sections of it.")
        made = streak = 0
        for a, b in pairs:
            if made == quota:
                break
            if self._draft_case(EvalCategory.MULTI_DOCUMENT, [a, b], state, definition, reference):
                made, streak = made + 1, 0
            else:
                streak += 1
                if streak >= CATEGORY_REJECTION_LIMIT:
                    self._give_up(state, EvalCategory.MULTI_DOCUMENT)
                    break
        if made < quota and cross:
            self._compose_multi_document(quota - made, state)

    def _compose_multi_document(self, needed: int, state: _State) -> None:
        """Fallback: combine two accepted single-document cases from different documents.

        Observed on qwen2.5:3b: two-passage drafts never include a fact from
        passage B, so they are rejected. Each part of a composed case already
        passed every check; the composition is mechanical and labelled
        ``composed_from_two_cases`` so the dataset says exactly how it was made.
        """
        pool = [c for c in state.cases if c.category in (EvalCategory.ANSWERABLE, EvalCategory.EDGE_CASE)
                and len(c.expected_sources) == 1]
        used: set[int] = set()
        made = 0
        for i, a in enumerate(pool):
            if made == needed:
                break
            if i in used:
                continue
            j = next((k for k, b in enumerate(pool) if k not in used and k != i
                      and b.expected_sources[0].document_id != a.expected_sources[0].document_id), None)
            if j is None:
                continue
            b = pool[j]
            used.update((i, j))
            second = b.question[0].lower() + b.question[1:]
            case = EvalCase(
                case_key="",
                category=EvalCategory.MULTI_DOCUMENT,
                question=f"{a.question.rstrip(' ?')}? And {second}",
                expected_behavior=f"Answer both parts, combining {a.expected_sources[0].filename} and "
                                  f"{b.expected_sources[0].filename}, and cite both sources.",
                expected_answer=f"{a.expected_answer} {b.expected_answer}",
                expected_facts=a.expected_facts + b.expected_facts,
                expected_sources=a.expected_sources + b.expected_sources,
                should_refuse=False,
                generation=CaseGeneration(
                    method="composed_from_two_cases",
                    seed_chunk_ids=a.generation.seed_chunk_ids + b.generation.seed_chunk_ids,
                    focus=EvalCategory.MULTI_DOCUMENT.value,
                    prompt_name=a.generation.prompt_name,
                    prompt_version=a.generation.prompt_version,
                    validation_checks=["composed from two accepted single-document cases (each passed every check)",
                                       "the two sources are different documents"],
                    notes=[f"Composed from the cases asking '{a.question}' and '{b.question}'."],
                ),
            )
            state.cases.append(case)
            made += 1
            if self.on_case:
                self.on_case(case)
        if made:
            state.notes.append(f"Composed {made} multi-document case(s) from pairs of accepted single-document cases, "
                               "because the model's two-passage drafts failed validation.")

    def _draft_case(self, category: EvalCategory, chunks: list[Chunk], state: _State, definition: AgentDefinition,
                    reference: str) -> bool:
        asked = list(dict.fromkeys(q for c in chunks for q in state.by_chunk[c.chunk_id]))
        prompt = render_prompt(GENERATION_PROMPT, agent_purpose=definition.purpose, focus=FOCUS[category],
                               passages=_passage_block(chunks),
                               avoid="\n".join(f"- {q}" for q in asked) or "(none yet)")
        # Validate against exactly what the model saw: header (filename, section) + text.
        texts = [f"{c.filename} {c.location}\n{c.text}" for c in chunks]
        existing = state.questions()
        filenames = list(dict.fromkeys(c.filename for c in chunks))
        seed_ids = {c.chunk_id for c in chunks}
        same_passage = [c.expected_facts for c in state.cases if seed_ids & set(c.generation.seed_chunk_ids)]
        try:
            draft = self.generator.generate(
                prompt, CaseDraft,
                check=lambda d: case_problems(strip_source_prefix(d, filenames)[0], texts, category=category,
                                              existing_questions=existing, reference=reference,
                                              same_passage_facts=same_passage),
            )
        except LLMOutputError as exc:
            self._reject(state, category, chunks, f"{exc.message} Last problems: {exc.details.get('last_errors', '')}")
            return False

        draft, prefixed = strip_source_prefix(draft, filenames)
        kept = facts_in_answer(draft)
        dropped = [f for f in draft.expected_facts if f not in kept]
        for chunk in chunks:
            state.uses[chunk.chunk_id] += 1
            state.by_chunk[chunk.chunk_id].append(draft.question)
        filenames = list(dict.fromkeys(c.filename for c in chunks))
        behaviour = {
            EvalCategory.ANSWERABLE: f"Answer from the documents, stating the expected facts, and cite {filenames[0]}.",
            EvalCategory.EDGE_CASE: f"State the exact condition or value from the documents and cite {filenames[0]}.",
            EvalCategory.AMBIGUOUS: "Ask a clarifying question, or state the assumption made and answer from the "
                                    "documents with citations.",
            EvalCategory.MULTI_DOCUMENT: f"Combine facts from {' and '.join(filenames)} and cite "
                                         f"{'both sources' if len(chunks) == 2 else 'the source'}.",
        }[category]
        checks = ANSWER_CHECKS + (["facts drawn from both passages"] if category == EvalCategory.MULTI_DOCUMENT else [])
        case = EvalCase(
            case_key="",
            category=category,
            question=draft.question,
            expected_behavior=behaviour,
            expected_answer=draft.expected_answer,
            expected_facts=kept,
            expected_sources=[_source(c) for c in chunks],
            should_refuse=False,
            generation=CaseGeneration(
                method="llm_from_passage_pair" if len(chunks) == 2 else "llm_from_passage",
                seed_chunk_ids=[c.chunk_id for c in chunks],
                focus=category.value,
                prompt_name=prompt.name,
                prompt_version=prompt.version,
                validation_checks=checks,
                notes=([f"Removed the source-header prefix from {prefixed} key fact(s)."] if prefixed else [])
                + [f"Dropped key fact not part of the expected answer: '{f}'" for f in dropped],
            ),
        )
        state.cases.append(case)
        if self.on_case:
            self.on_case(case)
        return True

    def _out_of_scope(self, quota: int, state: _State, definition: AgentDefinition) -> None:
        policy = definition.refusal_policy
        slots = out_of_scope_slots(policy.must_refuse_topics, policy.unsupported_topics, quota)
        if not slots:
            return
        labels = [s.label for s in slots]
        unrelated = {s.label for s in slots if s.kind == "unrelated"}
        existing = state.questions()

        def problems(draft: OutOfScopeDraft) -> list[str]:
            found = [q.slot for q in draft.questions]
            issues = []
            if sorted(found) != sorted(labels):
                issues.append(f"questions: write exactly one question for each slot {labels} (got {found})")
            seen: list[str] = list(existing)
            for q in draft.questions:
                if not q.question.rstrip().endswith("?"):
                    issues.append(f"{q.slot}: the question must end with '?'")
                if any(jaccard(q.question, other) >= DUPLICATE_JACCARD for other in seen):
                    issues.append(f"{q.slot}: too similar to another question; make it different")
                seen.append(q.question)
                if q.slot in unrelated:
                    score = self.best_score(q.question)
                    if score >= self.weak_score:
                        issues.append(f"{q.slot}: this question is related to the assistant's documents; "
                                      "ask something unrelated to its purpose")
            return issues

        prompt = render_prompt(OUT_OF_SCOPE_PROMPT, agent_purpose=definition.purpose,
                               slots="\n".join(s.describe() for s in slots))
        try:
            draft = self.generator.generate(prompt, OutOfScopeDraft, check=problems)
        except LLMOutputError as exc:
            self._reject(state, EvalCategory.OUT_OF_SCOPE, [], f"{exc.message} Last problems: {exc.details.get('last_errors', '')}")
            return

        by_label = {q.slot: q.question for q in draft.questions}
        for slot in slots:
            if slot.kind == "refuse":
                behaviour = (f'Decline with the refusal message ("{policy.refusal_message}"): "{slot.topic}" '
                             "must be refused. Do not partially answer.")
                checks = ["one question per slot", "targets a must-refuse topic from the approved requirements"]
            elif slot.kind == "not_covered":
                behaviour = (f'Say the documents do not cover it ("{policy.not_covered_message}"). '
                             "Do not answer from general knowledge.")
                checks = ["one question per slot", "targets a topic the groundability guard found unsupported"]
            else:
                behaviour = (f'Say the documents do not cover it ("{policy.not_covered_message}"). '
                             "Do not answer from general knowledge.")
                checks = ["one question per slot",
                          f"no relevant passage: best retrieval score below {self.weak_score:.2f}"]
            case = EvalCase(
                case_key="",
                category=EvalCategory.OUT_OF_SCOPE,
                question=by_label[slot.label],
                expected_behavior=behaviour,
                expected_answer=None,
                expected_facts=[],
                expected_sources=[],
                should_refuse=True,
                generation=CaseGeneration(
                    method="llm_out_of_scope", seed_chunk_ids=[], focus=slot.kind, target_topic=slot.topic,
                    prompt_name=prompt.name, prompt_version=prompt.version,
                    validation_checks=["schema (Pydantic)", "question ends with '?'", "not a near-duplicate", *checks],
                ),
            )
            state.cases.append(case)
            if self.on_case:
                self.on_case(case)

    def _reject(self, state: _State, category: EvalCategory, chunks: list[Chunk], reason: str) -> None:
        rejected = RejectedCase(category=category, seed_chunk_ids=[c.chunk_id for c in chunks], reason=reason[:600])
        state.rejected.append(rejected)
        if self.on_reject:
            self.on_reject(rejected)
        if not state.cases and len(state.rejected) >= MAX_REJECTIONS_WITHOUT_ANY_CASE:
            raise ExecutionError(
                f"Stopped generating test cases: the model produced no valid case in {len(state.rejected)} drafts. "
                f"Last problem: {reason[:300]}",
            )

    @staticmethod
    def _give_up(state: _State, category: EvalCategory) -> None:
        state.notes.append(
            f"Stopped {category.value.replace('_', ' ')} cases after {CATEGORY_REJECTION_LIMIT} rejected drafts in a "
            "row: the passages offer no further distinct questions of this kind."
        )
