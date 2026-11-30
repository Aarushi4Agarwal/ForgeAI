"""Validate the committed demonstration runs (demos/*/run/artifacts).

These tests do not re-run anything. They check that what is committed is
complete, schema-valid and internally consistent, so the demo results in the
README can be trusted:

* the committed documents are byte-identical to the ingested ones (SHA-256),
* the definition, dataset, results and report validate against the schemas,
* >= 20 cases, answerable cases carry expected facts and sources,
* every scorecard number is recomputed from the per-case results,
* at most 3 optimization iterations; every failure that was diagnosed is classified,
* the report's remaining failures are exactly the failed cases of the shipped version.

A demo without an exported run is skipped (export with ``demos/run_demo.py``).
"""

from __future__ import annotations

import hashlib
import json
from pathlib import Path

import pytest

from app.schemas.agent_definition import AgentDefinition
from app.schemas.evaluation import EvalDataset, EvaluationSummary
from app.schemas.optimization import IterationRecord, OptimizationOutcome
from app.schemas.report import FinalReport

DEMOS = Path(__file__).resolve().parents[3] / "demos"
DEMO_NAMES = ["hr_policy", "ship_spares"]


def _artifacts(name: str) -> Path:
    path = DEMOS / name / "run" / "artifacts"
    if not path.is_dir():
        pytest.skip(f"demo {name} has no exported run")
    return path


def _json(path: Path):
    return json.loads(path.read_text(encoding="utf-8"))


@pytest.fixture(params=DEMO_NAMES)
def demo(request):
    root = _artifacts(request.param)
    report = FinalReport.model_validate(_json(root / "reports/final_report.json"))
    return request.param, root, report


def test_committed_documents_are_the_ingested_documents(demo):
    name, root, _ = demo
    definition = AgentDefinition.model_validate(_json(root / "agent/agent_definition.json"))
    committed = {p.name: hashlib.sha256(p.read_bytes()).hexdigest() for p in (DEMOS / name / "documents").iterdir()}
    for doc in definition.knowledge_base.documents:
        assert committed.get(doc.filename) == doc.sha256, doc.filename
    config = _json(DEMOS / name / "demo.json")
    assert {d["output"] for d in config["documents"]} == {d.filename for d in definition.knowledge_base.documents}


def test_dataset_meets_the_specification(demo):
    _, root, _ = demo
    dataset = EvalDataset.model_validate(_json(root / "evaluations/generated_eval_set.json"))
    assert len(dataset.cases) >= 20
    for case in dataset.cases:
        if not case.should_refuse:
            assert case.expected_facts and case.expected_sources, case.case_key
    assert {c.category.value for c in dataset.cases} >= {"answerable", "out_of_scope", "ambiguous", "multi_document",
                                                         "edge_case"}


def test_scorecards_are_recomputed_from_case_results(demo):
    _, root, _ = demo
    for path in sorted((root / "evaluations").glob("iteration_*_results.json")):
        data = _json(path)
        summary = EvaluationSummary.model_validate(data["summary"])
        rows = data["results"]
        assert summary.total == len(rows)
        assert summary.passed == sum(r["passed"] for r in rows), path.name
        assert summary.mean_score == pytest.approx(sum(r["final_score"] for r in rows) / len(rows), abs=0.001)


def test_optimization_is_bounded_logged_and_classified(demo):
    _, root, _ = demo
    outcome = OptimizationOutcome.model_validate(_json(root / "optimization/outcome.json"))
    assert outcome.iterations_run <= 3
    records = [IterationRecord.model_validate(_json(p)) for p in sorted((root / "optimization").glob("iteration_*.json"))]
    assert len(records) == outcome.iterations_run
    changes = sum(len(r.changes) for r in records)
    assert len(outcome.change_log) == changes
    log_file = root / "optimization/change_log.json"
    if outcome.iterations_run:  # no iteration (no failures) -> no change log file
        assert len(_json(log_file)["changes"]) == changes
    else:
        assert changes == 0 and outcome.stop_reason == "no_failures"
    for path in (root / "optimization").glob("diagnosis_iteration_*.json"):
        for diagnosis in _json(path)["diagnoses"]:
            assert diagnosis["category"] in {"retrieval_miss", "prompt_defect", "hallucination", "wrong_refusal"}


def test_report_matches_the_shipped_evaluation(demo):
    _, root, report = demo
    rows = _json(root / report.artifacts["final_evaluation"])["results"]
    failed = sorted(r["case_key"] for r in rows if not r["passed"])
    assert sorted(f.case_key for f in report.remaining_failures) == failed
    assert report.final.passed == len(rows) - len(failed)
    assert report.certification.final_version == report.agent["version"]
    passed_all = all(c.passed for c in report.certification.checks)
    assert report.certification.status == ("certified" if passed_all else "uncertified")
    markdown = (root / "reports/final_report.md").read_text(encoding="utf-8")
    assert f"**Certification: {report.certification.status.upper()}**" in markdown
