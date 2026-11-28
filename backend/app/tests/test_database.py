"""ORM models: schema, constraints and timezone handling."""

from datetime import datetime

import pytest
from sqlalchemy import inspect
from sqlalchemy.exc import IntegrityError, StatementError

from app.core.database import engine
from app.models import (
    Agent,
    AgentVersion,
    Document,
    EvaluationCase,
    EvaluationResult,
    FactoryRun,
    OptimizationIteration,
    RunEvent,
    RunStage,
)
from app.models.enums import DocumentType, EvalCategory
from app.repositories.document_repository import DocumentRepository


def _run(db_session, run_id: str = "run_20260101_000000_aaaaaa") -> FactoryRun:
    run = FactoryRun(id=run_id, title="t", brief="b")
    db_session.add(run)
    db_session.commit()
    return run


def _case(db_session, run: FactoryRun) -> EvaluationCase:
    case = EvaluationCase(
        run_id=run.id, case_key="TC-001", category=EvalCategory.ANSWERABLE,
        question="q", expected_behavior="answer",
    )
    db_session.add(case)
    db_session.commit()
    return case


def test_all_tables_are_created():
    tables = set(inspect(engine).get_table_names())
    assert {
        "factory_runs", "run_stages", "run_events", "documents", "agents",
        "agent_versions", "evaluation_cases", "evaluation_results", "optimization_iterations",
    } <= tables


def test_timestamps_round_trip_as_timezone_aware_utc(db_session):
    run = _run(db_session)
    db_session.expire_all()
    reloaded = db_session.get(FactoryRun, run.id)
    assert reloaded.created_at.tzinfo is not None
    assert reloaded.created_at.utcoffset().total_seconds() == 0


def test_naive_datetimes_are_rejected(db_session):
    run = FactoryRun(id="run_20260101_000000_bbbbbb", title="t", brief="b", completed_at=datetime(2026, 1, 1))
    db_session.add(run)
    with pytest.raises(StatementError):
        db_session.commit()


def test_database_rejects_a_fourth_optimization_iteration(db_session):
    run = _run(db_session)
    db_session.add(OptimizationIteration(run_id=run.id, number=4, agent_version_before=1, score_before=0.5))
    with pytest.raises(IntegrityError):
        db_session.commit()


def test_database_rejects_duplicate_iteration_numbers(db_session):
    run = _run(db_session)
    for _ in range(2):
        db_session.add(OptimizationIteration(run_id=run.id, number=1, agent_version_before=1, score_before=0.5))
    with pytest.raises(IntegrityError):
        db_session.commit()


@pytest.mark.parametrize("field,value", [("final_score", 1.4), ("groundedness", -0.1), ("iteration", 4)])
def test_database_rejects_out_of_range_result_values(db_session, field, value):
    run = _run(db_session)
    case = _case(db_session, run)
    values = dict(case_id=case.id, run_id=run.id, iteration=0, agent_version=1,
                  actual_response="a", final_score=0.5, passed=False)
    values[field] = value
    db_session.add(EvaluationResult(**values))
    with pytest.raises(IntegrityError):
        db_session.commit()


def test_deleting_a_run_cascades_to_children(db_session):
    run = _run(db_session)
    db_session.add_all([
        RunStage(run_id=run.id, key="document_inspection", position=1),
        RunEvent(run_id=run.id, event_type="x", message="m"),
    ])
    db_session.commit()
    db_session.delete(run)
    db_session.commit()
    assert db_session.query(RunStage).count() == 0
    assert db_session.query(RunEvent).count() == 0


def test_agent_versions_are_unique_per_agent(db_session):
    run = _run(db_session)
    agent = Agent(id="agt_1", run_id=run.id, name="HR")
    agent.versions = [
        AgentVersion(version=1, definition={}, system_prompt="p"),
        AgentVersion(version=1, definition={}, system_prompt="p2"),
    ]
    db_session.add(agent)
    with pytest.raises(IntegrityError):
        db_session.commit()


def _document(doc_id: str) -> Document:
    return Document(id=doc_id, filename="a.txt", file_type=DocumentType.TXT,
                    size_bytes=1, sha256="0" * 64, storage_path="x")


def test_documents_can_be_referenced_by_several_runs(db_session):
    first = _run(db_session, "run_20260101_000000_aaaaaa")
    second = _run(db_session, "run_20260101_000000_cccccc")
    repo = DocumentRepository(db_session)
    repo.add(_document("doc_1"))
    repo.attach_to_run(["doc_1"], first)
    repo.attach_to_run(["doc_1", "doc_1"], second)  # duplicates ignored
    db_session.commit()

    assert [d.id for d in repo.list_for_run(first.id)] == ["doc_1"]
    assert [d.id for d in repo.list_for_run(second.id)] == ["doc_1"]
    assert {r.id for r in repo.get("doc_1").runs} == {first.id, second.id}


def test_deleting_a_run_keeps_its_documents(db_session):
    run = _run(db_session)
    repo = DocumentRepository(db_session)
    repo.add(_document("doc_1"))
    repo.attach_to_run(["doc_1"], run)
    db_session.commit()
    db_session.delete(run)
    db_session.commit()
    assert repo.get("doc_1") is not None and repo.get("doc_1").runs == []
