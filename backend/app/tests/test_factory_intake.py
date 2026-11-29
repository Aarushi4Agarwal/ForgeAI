"""End-to-end intake flow through the API: start -> interview -> requirements -> approval.

Jobs run inline, the LLM is scripted and embeddings are hashed, so the whole
flow is deterministic. The real model is exercised separately (see README).
"""

import copy
import json

import pytest

from app.core.config import Settings, get_settings
from app.main import app
from app.services.llm.ollama_client import OllamaHealth
from app.tests.fakes import AGENT_GENERATION, GROUNDABILITY, INTAKE, PERSONA, QUESTIONS, REQUIREMENTS, REQUIREMENTS_DOC
from app.tests.sample_files import CATALOGUE_CSV, make_pdf

BRIEF = ("Build an assistant that answers HR policy questions for shore staff, explains leave policies "
         "and escalation procedures. It must not invent policies.")
ANSWERS = {"answers": [
    {"question_id": "Q1", "answer": "Shore staff and their line managers"},
    {"question_id": "Q2", "skipped": True},
    {"question_id": "Q3", "answer": "Professional"},
]}


@pytest.fixture
def settings(tmp_path):
    # Low thresholds: hashed test embeddings score lower than real ones, and we
    # want every topic to reach the (scripted) verifier.
    return Settings(artifacts_dir=tmp_path / "artifacts", max_llm_calls_per_run=20,
                    groundability_weak_score=0.01, groundability_strong_score=0.05)


@pytest.fixture
def client(make_client, settings):
    app.dependency_overrides[get_settings] = lambda: settings
    with make_client() as test_client:
        yield test_client


@pytest.fixture
def documents(client):
    pdf = make_pdf(["Annual leave is 24 days per year.", "Escalate disputes to the HR Business Partner."])
    return [
        client.post("/api/documents/upload", files={"file": ("leave.pdf", pdf)}).json()["id"],
        client.post("/api/documents/upload", files={"file": ("parts.csv", CATALOGUE_CSV)}).json()["id"],
    ]


VERDICTS = [  # one per must-answer topic in REQUIREMENTS_DOC
    {"verdict": "covered", "supporting_evidence": ["E1"], "missing_aspects": [], "rationale": "E1 states 24 days."},
    {"verdict": "not_covered", "supporting_evidence": [], "missing_aspects": ["sick leave rules"], "rationale": "Not in passages."},
    {"verdict": "partial", "supporting_evidence": ["E1"], "missing_aspects": ["timelines"], "rationale": "Names the contact only."},
]


def _script(llm, intake=None, requirements=None, verdicts=None, persona=None):
    llm.responses = {INTAKE: list(intake or [QUESTIONS]), REQUIREMENTS: list(requirements or [REQUIREMENTS_DOC]),
                     GROUNDABILITY: list(verdicts if verdicts is not None else VERDICTS),
                     AGENT_GENERATION: list(persona or [PERSONA])}


def _start(client, documents):
    return client.post("/api/factory/start", json={"brief": BRIEF, "document_ids": documents})


def _stage(body, key):
    return next(s for s in body["stages"] if s["key"] == key)


def _run_dir(settings, run_id):
    return settings.runs_dir / run_id


def test_full_intake_flow(client, documents, scripted_llm, settings):
    _script(scripted_llm)

    # 1. start -> stage 01 complete, stage 02 running, interview ready
    started = _start(client, documents)
    assert started.status_code == 202
    run = started.json()
    run_id = run["id"]
    assert run["status"] == "interviewing" and run["active_job"] is None
    assert _stage(run, "document_inspection")["status"] == "completed"
    assert "2 documents" in _stage(run, "document_inspection")["summary"]
    assert _stage(run, "requirements_analysis")["status"] == "running"
    assert run["knowledge_base_id"].startswith("kb_") and run["document_count"] == 2

    interview = client.get(f"/api/factory/{run_id}/interview").json()
    assert interview["status"] == "awaiting_answers"
    assert [q["id"] for q in interview["interview"]["questions"]] == ["Q1", "Q2", "Q3"]

    # 2. answer -> requirements drafted, awaiting approval
    answered = client.post(f"/api/factory/{run_id}/answer", json=ANSWERS)
    assert answered.status_code == 202 and answered.json()["status"] == "awaiting_approval"
    requirements = client.get(f"/api/factory/{run_id}/requirements").json()
    assert requirements["status"] == "draft"
    draft = requirements["draft"]["requirements"]

    # 3. approve with an edit -> stage 02 complete, run RUNNING, edit recorded
    edited = dict(draft, tone="Warm and precise")
    approved = client.post(f"/api/factory/{run_id}/approve", json={"requirements": edited})
    assert approved.status_code == 200
    body = approved.json()
    assert body["status"] == "running"
    assert _stage(body, "requirements_analysis")["status"] == "completed"
    assert _stage(body, "requirements_analysis")["output_artifact"] == "requirements/requirements.json"
    # 4. approval starts the pipeline: stages 03 and 04 run, then it pauses at 05
    assert _stage(body, "groundability_validation")["status"] == "completed"
    assert _stage(body, "groundability_validation")["summary"].startswith("1 supported, 1 partial, 1 unsupported")
    assert _stage(body, "agent_generation")["status"] == "completed"
    assert _stage(body, "agent_generation")["output_artifact"] == "agent/agent_definition.json"
    assert _stage(body, "evaluation_generation")["status"] == "pending"
    assert body["active_job"] is None and body["agent_id"].startswith("agt_")

    ground = client.get(f"/api/factory/{run_id}/groundability").json()
    assert ground["status"] == "ready"
    statuses = {t["topic"]: t["status"] for t in ground["report"]["topics"]}
    assert statuses == {"Annual leave entitlement": "supported", "Sick leave": "unsupported",
                        "Escalation procedure": "partially_supported"}
    assert ground["scope"]["unsupported_topics"] == ["Sick leave"]
    assert "Sick leave" not in ground["scope"]["answerable_topics"]

    final = client.get(f"/api/factory/{run_id}/requirements").json()
    assert final["status"] == "approved"
    assert final["approved"]["tone"] == "Warm and precise"
    assert final["approval"] == {**final["approval"], "edited": True, "changed_fields": ["tone"]}

    # 4. artifacts and logs
    run_dir = _run_dir(settings, run_id)
    for relative in ["input/brief.txt", "input/documents/leave.pdf", "input/documents/parts.csv",
                     "input/documents/manifest.json", "requirements/document_digest.txt",
                     "requirements/interview.json", "requirements/requirements_draft.json",
                     "requirements/requirements.json", "requirements/approval.json",
                     "groundability/coverage_report.json", "groundability/grounded_scope.json",
                     "agent/agent_definition.json", "agent/system_prompt.txt", "agent/versions/v1.json"]:
        assert (run_dir / relative).is_file(), relative
    llm_calls = [json.loads(line) for line in (run_dir / "logs/llm_calls.jsonl").read_text().splitlines()]
    assert [c["prompt_name"] for c in llm_calls] == ["intake_prompt", "requirements_prompt"] + ["groundability_prompt"] * 3 + ["agent_generation_prompt"]
    assert llm_calls[0]["messages"][1]["content"].startswith("BRIEF:")
    usage = client.get(f"/api/factory/{run_id}/status").json()["usage"]
    assert usage == {"llm_calls": 6, "prompt_tokens": 600, "completion_tokens": 300}

    events = [e["event_type"] for e in client.get(f"/api/factory/{run_id}/events").json()["items"]]
    for expected in ["run_created", "documents_attached", "stage_started", "llm_call", "interview_ready",
                     "interview_answered", "requirements_drafted", "requirements_approved", "topic_assessed",
                     "tool_decision", "pipeline_paused"]:
        assert expected in events


def test_start_refuses_when_ollama_is_down_and_creates_nothing(client, documents, scripted_llm):
    scripted_llm._health = OllamaHealth(reachable=False, error="refused")
    response = _start(client, documents)
    assert response.status_code == 503
    assert response.json()["error"]["code"] == "llm_unavailable"
    assert "ollama serve" in response.json()["error"]["details"]["action"]
    assert client.get("/api/factory/runs").json()["total"] == 0


def test_failed_documents_cannot_start_a_run(client):
    failed = client.post("/api/documents/upload", files={"file": ("scan.pdf", make_pdf(["", ""]))}).json()["id"]
    assert _start(client, [failed]).status_code == 422


@pytest.mark.parametrize("payload", [
    {"brief": "too short", "document_ids": ["doc_000000000000"]},
    {"brief": BRIEF, "document_ids": []},
], ids=["short-brief", "no-documents"])
def test_start_validates_input(client, payload):
    assert client.post("/api/factory/start", json=payload).status_code == 422


def test_essential_question_cannot_be_skipped(client, documents, scripted_llm):
    _script(scripted_llm)
    run_id = _start(client, documents).json()["id"]
    bad = {"answers": [{"question_id": "Q1", "skipped": True}, {"question_id": "Q2", "skipped": True},
                       {"question_id": "Q3", "skipped": True}]}
    response = client.post(f"/api/factory/{run_id}/answer", json=bad)
    assert response.status_code == 422
    assert client.get(f"/api/factory/{run_id}/status").json()["status"] == "interviewing"


def test_answers_cannot_be_submitted_twice(client, documents, scripted_llm):
    _script(scripted_llm)
    run_id = _start(client, documents).json()["id"]
    client.post(f"/api/factory/{run_id}/answer", json=ANSWERS)
    assert client.post(f"/api/factory/{run_id}/answer", json=ANSWERS).status_code == 409


def test_approval_requires_a_draft(client, documents, scripted_llm):
    _script(scripted_llm)
    run_id = _start(client, documents).json()["id"]
    response = client.post(f"/api/factory/{run_id}/approve", json={"requirements": REQUIREMENTS_DOC})
    assert response.status_code == 409


def test_persistently_invalid_llm_output_fails_the_run_visibly(client, documents, scripted_llm):
    _script(scripted_llm, intake=["nonsense", '{"questions": "no"}', "{}"])
    body = _start(client, documents).json()
    assert body["status"] == "failed" and body["active_job"] is None
    stage = _stage(body, "requirements_analysis")
    assert stage["status"] == "failed"
    assert "invalid 'intake_prompt' output 3 times" in stage["error_message"]
    assert body["usage"]["llm_calls"] == 3  # failed attempts are still counted


def test_budget_exhaustion_fails_the_run(client, documents, scripted_llm, settings):
    settings.max_llm_calls_per_run = 1
    _script(scripted_llm, requirements=["bad", "bad", "bad"])
    run_id = _start(client, documents).json()["id"]
    body = client.post(f"/api/factory/{run_id}/answer", json=ANSWERS).json()
    assert body["status"] == "failed"
    assert "budget of 1 LLM calls" in body["error_message"]


def test_no_questions_goes_straight_to_approval(client, documents, scripted_llm):
    _script(scripted_llm, intake=[{"questions": []}])
    body = _start(client, documents).json()
    assert body["status"] == "awaiting_approval"
    assert client.get(f"/api/factory/{body['id']}/interview").json()["status"] == "answered"


def test_documents_can_be_reused_after_a_failed_run(client, documents, scripted_llm):
    _script(scripted_llm, intake=["x", "x", "x", QUESTIONS])
    assert _start(client, documents).json()["status"] == "failed"
    second = _start(client, documents).json()
    assert second["status"] == "interviewing"
    library = client.get("/api/documents").json()["items"]
    assert all(len(d["run_ids"]) == 2 for d in library if d["id"] in documents)


def test_reviewer_edits_are_normalised_too(client, documents, scripted_llm):
    _script(scripted_llm)
    run_id = _start(client, documents).json()["id"]
    client.post(f"/api/factory/{run_id}/answer", json=ANSWERS)
    edited = copy.deepcopy(REQUIREMENTS_DOC)
    edited["groundability_constraints"] = ["Be polite"]  # reviewer removed the grounding rule
    client.post(f"/api/factory/{run_id}/approve", json={"requirements": edited})
    approved = client.get(f"/api/factory/{run_id}/requirements").json()["approved"]
    assert approved["groundability_constraints"][0] == "Answer only from the provided documents and cite them."


def _approve(client, run_id):
    client.post(f"/api/factory/{run_id}/answer", json=ANSWERS)
    draft = client.get(f"/api/factory/{run_id}/requirements").json()["draft"]["requirements"]
    return client.post(f"/api/factory/{run_id}/approve", json={"requirements": draft}).json()


def test_resume_requires_an_implemented_pending_stage(client, documents, scripted_llm):
    _script(scripted_llm)
    run_id = _start(client, documents).json()["id"]
    _approve(client, run_id)
    # Paused before stage 05, which has no handler yet: nothing to resume.
    assert client.post(f"/api/factory/{run_id}/resume").status_code == 409


def test_run_paused_before_stage_04_resumes_into_agent_generation(client, documents, scripted_llm, monkeypatch):
    """A run created by an older build (no stage 04 handler) continues after an upgrade."""
    import app.orchestration.pipeline as pipeline
    from app.models.enums import StageKey

    real_handlers = pipeline._handlers
    monkeypatch.setattr(pipeline, "_handlers",
                        lambda: {k: v for k, v in real_handlers().items() if k != StageKey.AGENT_GENERATION})
    _script(scripted_llm)
    run_id = _start(client, documents).json()["id"]
    paused = _approve(client, run_id)
    assert _stage(paused, "agent_generation")["status"] == "pending" and paused["agent_id"] is None

    monkeypatch.setattr(pipeline, "_handlers", real_handlers)  # "upgrade" the build
    resumed = client.post(f"/api/factory/{run_id}/resume")
    assert resumed.status_code == 202
    body = resumed.json()
    assert _stage(body, "agent_generation")["status"] == "completed"
    assert _stage(body, "groundability_validation")["status"] == "completed"  # not re-run
    assert body["agent_id"].startswith("agt_") and body["active_job"] is None
    assert client.post(f"/api/factory/{run_id}/resume").status_code == 409  # now paused before 05


def test_agent_generation_failure_fails_stage_04_visibly(client, documents, scripted_llm):
    _script(scripted_llm, persona=["junk", "junk", "junk"])
    run_id = _start(client, documents).json()["id"]
    body = _approve(client, run_id)
    assert body["status"] == "failed"
    assert _stage(body, "agent_generation")["status"] == "failed"
    assert "agent_generation_prompt" in _stage(body, "agent_generation")["error_message"]
    assert client.get("/api/agents").json()["items"] == []  # nothing half-persisted


def test_groundability_failure_fails_stage_03_visibly(client, documents, scripted_llm):
    _script(scripted_llm, verdicts=["junk", "junk", "junk"])
    run_id = _start(client, documents).json()["id"]
    client.post(f"/api/factory/{run_id}/answer", json=ANSWERS)
    draft = client.get(f"/api/factory/{run_id}/requirements").json()["draft"]["requirements"]
    body = client.post(f"/api/factory/{run_id}/approve", json={"requirements": draft}).json()
    assert body["status"] == "failed"
    assert _stage(body, "groundability_validation")["status"] == "failed"
    assert "groundability_prompt" in _stage(body, "groundability_validation")["error_message"]


def test_interrupted_jobs_are_failed_on_startup(client, documents, scripted_llm, db_session, settings):
    from app.core.database import SessionLocal
    from app.models.factory_run import FactoryRun
    from app.orchestration.recovery import recover_interrupted_runs
    from app.services.reporting.artifact_manager import ArtifactManager

    _script(scripted_llm)
    run_id = _start(client, documents).json()["id"]
    run = db_session.get(FactoryRun, run_id)
    run.active_job = "requirements"  # simulate a job that died with the server
    db_session.commit()

    assert recover_interrupted_runs(SessionLocal, ArtifactManager(settings.runs_dir)) == [run_id]
    body = client.get(f"/api/factory/{run_id}/status").json()
    assert body["status"] == "failed" and body["active_job"] is None
    assert "server stopped" in _stage(body, "requirements_analysis")["error_message"]
