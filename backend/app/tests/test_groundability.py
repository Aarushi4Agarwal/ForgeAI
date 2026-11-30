"""Groundability guard: decision table, verifier checks, analyzer and grounded scope."""

import pytest

from app.models.base import utcnow
from app.schemas.groundability import (
    CoverageReport,
    CoverageSummary,
    GroundabilityThresholds,
    TopicCoverage,
    VerifierDraft,
)
from app.schemas.ingestion import ChunkingConfig, ExtractedDocument, Segment
from app.schemas.requirements import RequirementsDocument
from app.schemas.retrieval import KnowledgeBaseManifest
from app.services.groundability.coverage_analyzer import CoverageAnalyzer, decide, recommend, verifier_problems
from app.services.groundability.scope_validator import build_grounded_scope
from app.services.ingestion.chunker import chunk_document
from app.services.llm.structured import StructuredGenerator
from app.services.retrieval.embeddings import embedding_text
from app.services.retrieval.knowledge_base import KnowledgeBase
from app.services.retrieval.retriever import Retriever
from app.services.retrieval.vector_store import FaissVectorStore
from app.tests.fakes import GROUNDABILITY, REQUIREMENTS_DOC, HashingEmbedder, ScriptedLLM

T = GroundabilityThresholds(strong_score=0.45, weak_score=0.30, top_k=5, evidence_for_verifier=3)


# --- decision table (one test per row) ---------------------------------------------


@pytest.mark.parametrize("best,verdict,expected", [
    (0.20, None, "unsupported"),              # no evidence worth verifying
    (0.20, "covered", "unsupported"),         # LLM alone cannot make it supported
    (0.80, "not_covered", "unsupported"),     # similarity alone cannot either
    (0.80, "partial", "partially_supported"),
    (0.35, "covered", "partially_supported"), # covered but weak retrieval
    (0.50, "covered", "supported"),
])
def test_decision_table(best, verdict, expected):
    status, rule = decide(best, verdict, T)
    assert status == expected and rule


def test_verifier_may_not_cite_passages_that_were_not_shown():
    draft = VerifierDraft(verdict="covered", supporting_evidence=["E1", "E7"], missing_aspects=[], rationale="Stated in E1.")
    assert "E7" in verifier_problems(draft, {"E1", "E2"})[0]


def test_covered_verdict_must_cite_evidence():
    draft = VerifierDraft(verdict="covered", supporting_evidence=[], missing_aspects=[], rationale="Looks fine.")
    assert verifier_problems(draft, {"E1"})


def test_recommendations_are_actionable():
    assert "Remove 'Payroll'" in recommend("Payroll", "unsupported", [])
    assert "carry-over" in recommend("Leave", "partially_supported", ["carry-over"])


# --- analyzer over a real (hashed) index ---------------------------------------------


@pytest.fixture
def knowledge_base():
    embedder = HashingEmbedder()
    extracted = ExtractedDocument(segments=[
        Segment(text="Annual leave entitlement is 24 days per calendar year for shore staff.", kind="section", section="Annual Leave"),
        Segment(text="Escalation procedure: unresolved disputes go to the HR Business Partner.", kind="section", section="Escalation"),
    ])
    chunks = chunk_document("doc_aaaaaaaaaaaa", "hr.docx", extracted, ChunkingConfig())
    store = FaissVectorStore.build(chunks, embedder.embed([embedding_text(c) for c in chunks]))
    manifest = KnowledgeBaseManifest(kb_id="kb_test", embedding_model=embedder.model_name, dimension=256,
                                     chunking=ChunkingConfig(), documents=[], chunk_count=len(chunks),
                                     created_at=utcnow(), build_seconds=0)
    return KnowledgeBase(manifest, store), embedder


def _analyzer(kb_and_embedder, responses, thresholds=T):
    kb, embedder = kb_and_embedder
    llm = ScriptedLLM({GROUNDABILITY: responses})
    analyzer = CoverageAnalyzer(kb, lambda cfg: Retriever(kb, embedder, cfg), StructuredGenerator(llm, model="m"), thresholds)
    return analyzer, llm


def test_topic_without_evidence_is_unsupported_and_costs_no_llm_call(knowledge_base):
    analyzer, llm = _analyzer(knowledge_base, [])
    coverage = analyzer.analyze_topic("Pension contribution matching")
    assert coverage.status == "unsupported" and coverage.verifier_verdict is None
    assert llm.calls == []
    assert "weak threshold" in coverage.decided_by


def test_verified_topic_records_cited_evidence(knowledge_base):
    verdict = {"verdict": "covered", "supporting_evidence": ["E1"], "missing_aspects": [], "rationale": "E1 states 24 days."}
    loose = GroundabilityThresholds(strong_score=0.10, weak_score=0.05, top_k=5, evidence_for_verifier=2)
    analyzer, llm = _analyzer(knowledge_base, [verdict], loose)
    coverage = analyzer.analyze_topic("Annual leave entitlement")

    assert coverage.status == "supported"
    assert coverage.evidence[0].location == "§ Annual Leave" and coverage.evidence[0].cited_by_verifier
    assert not any(e.cited_by_verifier for e in coverage.evidence[1:])
    prompt = llm.calls[0]["messages"][1].content
    assert "TOPIC: Annual leave entitlement" in prompt and "[E1] hr.docx (§ Annual Leave)" in prompt
    assert "[E3]" not in prompt  # only evidence_for_verifier passages are shown


def test_invented_evidence_labels_are_retried(knowledge_base):
    bad = {"verdict": "covered", "supporting_evidence": ["E9"], "missing_aspects": [], "rationale": "Trust me."}
    good = {"verdict": "partial", "supporting_evidence": ["E1"], "missing_aspects": ["carry-over rules"], "rationale": "Only days."}
    loose = GroundabilityThresholds(strong_score=0.10, weak_score=0.05, top_k=5, evidence_for_verifier=2)
    analyzer, llm = _analyzer(knowledge_base, [bad, good], loose)
    coverage = analyzer.analyze_topic("Annual leave entitlement")
    assert coverage.status == "partially_supported" and coverage.missing_aspects == ["carry-over rules"]
    assert "E9" in llm.calls[1]["messages"][-1].content


def test_report_summary_counts_and_ratio(knowledge_base):
    loose = GroundabilityThresholds(strong_score=0.10, weak_score=0.05, top_k=5, evidence_for_verifier=2)
    analyzer, _ = _analyzer(knowledge_base, [
        {"verdict": "covered", "supporting_evidence": ["E1"], "missing_aspects": [], "rationale": "Stated."},
        {"verdict": "not_covered", "supporting_evidence": [], "missing_aspects": ["everything"], "rationale": "Not in the passages."},
    ], loose)
    report = analyzer.analyze(["Annual leave entitlement", "Escalation procedure"])
    assert (report.summary.supported, report.summary.unsupported) == (1, 1)
    assert report.summary.coverage_ratio == 0.5


# --- grounded scope ----------------------------------------------------------------


def _coverage(topic, status, missing=()):
    return TopicCoverage(topic=topic, status=status, best_score=0.5, documents=[], evidence=[], verifier_verdict=None,
                         missing_aspects=list(missing), rationale="r", decided_by="d", recommendation="x")


def test_unsupported_topics_leave_the_answerable_scope_and_become_restrictions():
    report = CoverageReport(
        knowledge_base_id="kb", embedding_model="m", thresholds=T, prompt_version="v", generated_at=utcnow(),
        topics=[_coverage("Annual leave", "supported"), _coverage("Sick leave", "partially_supported", ["pay rates"]),
                _coverage("Benefits", "unsupported")],
        summary=CoverageSummary(supported=1, partially_supported=1, unsupported=1, coverage_ratio=0.5),
    )
    scope = build_grounded_scope(RequirementsDocument(**REQUIREMENTS_DOC), report)

    assert scope.answerable_topics == ["Annual leave"]
    assert scope.partially_answerable[0].topic == "Sick leave" and "pay rates" in scope.partially_answerable[0].caveat
    assert scope.unsupported_topics == ["Benefits"]
    assert "Benefits" not in scope.answerable_topics
    assert any("do not cover 'Benefits'" in r for r in scope.restrictions)
    assert scope.restrictions[0] == REQUIREMENTS_DOC["groundability_constraints"][0]  # requester rules kept first


# --- Milestone 12: table rule (CSV columns) ------------------------------------------------


def test_topics_naming_a_csv_column_match_it_and_others_do_not():
    from app.schemas.ingestion import Chunk
    from app.services.groundability.table_columns import match_column, table_columns

    rows = ("part_number: ND-FI-4410; supplier: Baltic Marine Supply AS; unit_price_usd: 412.50; lead_time_days: 21; "
            "min_order_qty: 4; criticality: critical; oem: yes; equipment: Main engine")
    columns = table_columns([Chunk(chunk_id="doc_0123456789ab:0000", document_id="doc_0123456789ab", index=0,
                                   filename="parts.csv", text=f"{rows}\n{rows}", kind="row", row_start=1, row_end=2)])
    assert columns[("parts.csv", "lead_time_days")] == 2
    expected = {  # topics phrased by the requirements model in the real ship-spares demo
        "Lead times in days": "lead_time_days", "Unit prices in USD": "unit_price_usd",
        "Minimum order quantities": "min_order_qty", "Criticality levels": "criticality", "OEM status": "oem",
        "Supplier names": "supplier", "Part numbers": "part_number",
        "Price": "unit_price_usd", "Lead time": "lead_time_days", "Criticality": "criticality",
    }
    for topic, column in expected.items():
        match = match_column(topic, columns)
        assert match is not None and match.column == column, topic
    for topic in ["Equipment maintenance intervals", "Catalogue specifications", "Supplier lead times and warranty",
                  "Approval thresholds", "USD", "Days", "Price comparison between suppliers"]:
        assert match_column(topic, columns) is None, topic
