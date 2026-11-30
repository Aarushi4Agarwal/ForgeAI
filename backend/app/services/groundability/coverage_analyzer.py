"""Groundability guard: is each required topic actually answerable from the documents?

Two independent signals are combined with explicit rules:

1. Retrieval (deterministic): the best cosine similarity between the topic
   and any chunk, and which documents contribute evidence.
2. Verification (LLM): a strict auditor reads the top passages and says
   whether they contain the facts needed (covered / partial / not_covered).

Decision table (``decided_by`` records which row fired):

    topic names a CSV column                -> supported    (table rule, see table_columns.py; LLM not called)
    best_score < weak                       -> unsupported  (no evidence; LLM not called)
    verifier = not_covered                  -> unsupported  (similar words, no answer)
    verifier = partial                      -> partially_supported
    verifier = covered and best < strong    -> partially_supported (weak retrieval)
    verifier = covered and best >= strong   -> supported

Similarity alone can never mark a topic supported (it would accept text
that merely mentions the topic), and the LLM alone can never mark a topic
supported without strong retrieved evidence (it might rely on world knowledge).
"""

from __future__ import annotations

from collections.abc import Callable

from app.models.base import utcnow
from app.schemas.groundability import (
    CoverageReport,
    CoverageStatus,
    CoverageSummary,
    EvidenceItem,
    GroundabilityThresholds,
    TopicCoverage,
    VerifierDraft,
)
from app.schemas.retrieval import RetrievalConfig, RetrievedChunk
from app.services.groundability.table_columns import match_column, table_columns
from app.services.llm.prompts import render_prompt
from app.services.llm.structured import StructuredGenerator
from app.services.retrieval.knowledge_base import KnowledgeBase
from app.services.retrieval.retriever import Retriever

GROUNDABILITY_PROMPT = "groundability_prompt"
SNIPPET_CHARS = 320
PASSAGE_CHARS = 700  # per passage shown to the verifier (prompt budget on CPU)


def verifier_problems(draft: VerifierDraft, labels: set[str]) -> list[str]:
    """Deterministic checks: no invented evidence, consistent verdict."""
    problems = []
    unknown = [label for label in draft.supporting_evidence if label not in labels]
    if unknown:
        problems.append(f"supporting_evidence: {unknown} are not passage labels; use only {sorted(labels)}")
    if draft.verdict in ("covered", "partial") and not draft.supporting_evidence:
        problems.append("supporting_evidence: must cite at least one passage when the verdict is covered or partial")
    return problems


def decide(best_score: float, verdict: str | None, thresholds: GroundabilityThresholds) -> tuple[CoverageStatus, str]:
    """The decision table above. Pure function, unit-tested row by row."""
    if verdict is None or best_score < thresholds.weak_score:
        return "unsupported", f"best retrieval score {best_score:.2f} < weak threshold {thresholds.weak_score:.2f}"
    if verdict == "not_covered":
        return "unsupported", "verifier: passages do not contain the needed information"
    if verdict == "partial":
        return "partially_supported", "verifier: passages cover only part of the topic"
    if best_score < thresholds.strong_score:
        return "partially_supported", (
            f"verifier: covered, but best score {best_score:.2f} < strong threshold {thresholds.strong_score:.2f}"
        )
    return "supported", f"verifier: covered, best score {best_score:.2f} ≥ strong threshold {thresholds.strong_score:.2f}"


def recommend(topic: str, status: CoverageStatus, missing: list[str]) -> str:
    if status == "supported":
        return "Keep in scope; answer with citations."
    if status == "partially_supported":
        gap = f" ({', '.join(missing)})" if missing else ""
        return f"Keep in scope with a caveat: answer only the documented aspects and say what is not covered{gap}."
    return (
        f"Remove '{topic}' from the answerable scope: the agent must say the documents do not cover it, "
        "or upload a document that does."
    )


def _evidence(results: list[RetrievedChunk]) -> list[EvidenceItem]:
    return [
        EvidenceItem(
            label=f"E{i}", chunk_id=r.chunk_id, document_id=r.document_id, filename=r.filename,
            location=r.location, score=r.score, snippet=r.text[:SNIPPET_CHARS],
        )
        for i, r in enumerate(results, start=1)
    ]


class CoverageAnalyzer:
    def __init__(
        self,
        knowledge_base: KnowledgeBase,
        retriever_factory: Callable[[RetrievalConfig], Retriever],
        generator: StructuredGenerator,
        thresholds: GroundabilityThresholds,
        on_topic: Callable[[TopicCoverage], None] | None = None,
    ) -> None:
        self.knowledge_base = knowledge_base
        # min_score=0 here: we want to *see* weak evidence, then judge it.
        self.retriever = retriever_factory(RetrievalConfig(top_k=thresholds.top_k, min_score=0.0))
        self.generator = generator
        self.thresholds = thresholds
        self.on_topic = on_topic
        self.prompt_version = ""
        self._chunk_text = {c.chunk_id: c.text for c in knowledge_base.store.chunks}
        self._columns = table_columns(knowledge_base.store.chunks)

    def analyze_topic(self, topic: str) -> TopicCoverage:
        evidence = _evidence(self.retriever.retrieve(topic))
        best = max((e.score for e in evidence), default=0.0)
        documents = sorted({e.filename for e in evidence if e.score >= self.thresholds.weak_score})

        column = match_column(topic, self._columns)
        if column is not None:
            coverage = TopicCoverage(
                topic=topic, status="supported", best_score=round(best, 4),
                documents=sorted(set(documents) | {column.filename}), evidence=evidence, verifier_verdict=None,
                missing_aspects=[], rationale=column.rationale(),
                decided_by=f"table rule: topic names column '{column.column}' of {column.filename} ({column.rows} rows)",
                recommendation=recommend(topic, "supported", []),
            )
            if self.on_topic:
                self.on_topic(coverage)
            return coverage

        verdict: VerifierDraft | None = None
        if best >= self.thresholds.weak_score:
            shown = evidence[: self.thresholds.evidence_for_verifier]
            passages = "\n\n".join(f"[{e.label}] {e.filename} ({e.location}):\n{self._chunk_text[e.chunk_id][:PASSAGE_CHARS]}" for e in shown)
            prompt = render_prompt(GROUNDABILITY_PROMPT, topic=topic, passages=passages)
            self.prompt_version = prompt.version
            labels = {e.label for e in shown}
            verdict = self.generator.generate(prompt, VerifierDraft, check=lambda d: verifier_problems(d, labels))
            cited = set(verdict.supporting_evidence)
            for item in evidence:
                item.cited_by_verifier = item.label in cited

        status, rule = decide(best, verdict.verdict if verdict else None, self.thresholds)
        missing = verdict.missing_aspects if verdict else []
        coverage = TopicCoverage(
            topic=topic,
            status=status,
            best_score=round(best, 4),
            documents=documents,
            evidence=evidence,
            verifier_verdict=verdict.verdict if verdict else None,
            missing_aspects=missing,
            rationale=verdict.rationale if verdict else "No passage was similar enough to be worth verifying.",
            decided_by=rule,
            recommendation=recommend(topic, status, missing),
        )
        if self.on_topic:
            self.on_topic(coverage)
        return coverage

    def analyze(self, topics: list[str]) -> CoverageReport:
        results = [self.analyze_topic(topic) for topic in topics]
        counts = {s: sum(r.status == s for r in results) for s in ("supported", "partially_supported", "unsupported")}
        ratio = (counts["supported"] + 0.5 * counts["partially_supported"]) / len(results) if results else 0.0
        return CoverageReport(
            knowledge_base_id=self.knowledge_base.kb_id,
            embedding_model=self.knowledge_base.manifest.embedding_model,
            thresholds=self.thresholds,
            topics=results,
            summary=CoverageSummary(**counts, coverage_ratio=round(ratio, 3)),
            prompt_version=self.prompt_version or "not-called",
            generated_at=utcnow(),
        )

