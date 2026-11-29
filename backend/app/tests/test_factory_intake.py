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
from app.tests.fakes import (
    AGENT_GENERATION,
    AGENT_RUNTIME,
    CRITIC,
    EVAL_GENERATION,
    GROUNDABILITY,
    INTAKE,
    JUDGE,
    OUT_OF_SCOPE,
    PERSONA,
    QUESTIONS,
    REQUIREMENTS,
    REQUIREMENTS_DOC,
    TOOL_PLANNER,
    no_tool_planner,
    agent_answerer,
    critic_writer,
    eval_case_writer,
    judge_grader,
    out_of_scope_writer,
)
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
    # A small evaluation set keeps the flow fast; production requires >= 20 cases.
    return Settings(artifacts_dir=tmp_path / "artifacts", max_llm_calls_per_run=60,
                    groundability_weak_score=0.01, groundability_strong_score=0.05,
                    eval_answerable_cases=2, eval_edge_cases=1, eval_multi_document_cases=1,
                    eval_ambiguous_cases=1, eval_out_of_scope_cases=2, eval_min_cases=7,
                    eval_acceptance_pass_rate=1.0)  # every failure must be worked on, so stage 08 iterates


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


def _script(llm, intake=None, requirements=None, verdicts=None, persona=None, eval_writer=None):
    llm.responses = {INTAKE: list(intake or [QUESTIONS]), REQUIREMENTS: list(requirements or [REQUIREMENTS_DOC]),
                     GROUNDABILITY: list(verdicts if verdicts is not None else VERDICTS),
                     AGENT_GENERATION: list(persona or [PERSONA]),
                     EVAL_GENERATION: eval_writer or eval_case_writer(), OUT_OF_SCOPE: out_of_scope_writer,
                     AGENT_RUNTIME: agent_answerer, JUDGE: judge_grader, CRITIC: critic_writer,
                     TOOL_PLANNER: no_tool_planner}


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
    assert body["status"] == "completed" and body["completed_at"]  # all nine stages ran (inline job runner)
    assert _stage(body, "requirements_analysis")["status"] == "completed"
    assert _stage(body, "requirements_analysis")["output_artifact"] == "requirements/requirements.json"
    # 4. approval starts the pipeline: stages 03-09 run and the run completes
    assert _stage(body, "groundability_validation")["status"] == "completed"
    assert _stage(body, "groundability_validation")["summary"].startswith("1 supported, 1 partial, 1 unsupported")
    assert _stage(body, "agent_generation")["status"] == "completed"
    assert _stage(body, "agent_generation")["output_artifact"] == "agent/agent_definition.json"
    assert _stage(body, "evaluation_generation")["status"] == "completed"
    assert _stage(body, "evaluation_generation")["summary"].startswith("7 cases (2 answerable, 1 edge case, 1 multi document")
    assert _stage(body, "automated_evaluation")["status"] == "completed"
    assert _stage(body, "automated_evaluation")["output_artifact"] == "evaluations/evaluation_results.json"
    assert _stage(body, "failure_diagnosis")["status"] == "completed"
    assert _stage(body, "failure_diagnosis")["summary"] == "1 failed case(s): 1 retrieval miss"
    assert _stage(body, "targeted_optimization")["status"] == "completed"
    assert _stage(body, "targeted_optimization")["summary"].startswith("1 iteration(s), stopped: no improvement; v1")
    certification = _stage(body, "final_certification")
    assert certification["status"] == "completed" and certification["output_artifact"] == "reports/final_report.json"
    assert certification["summary"] == "Uncertified: v1, 6/7 passed, score 0.88"  # TC-003 still fails
    assert body["active_job"] is None and body["agent_id"].startswith("agt_")
    assert body["initial_score"] is not None  # written from real results only
    assert body["final_score"] == pytest.approx(0.879, abs=0.001)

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
                     "agent/agent_definition.json", "agent/system_prompt.txt", "agent/versions/v1.json",
                     "evaluations/generated_eval_set.json", "evaluations/evaluation_results.json",
                     "evaluations/iteration_0_results.json", "evaluations/progress.json",
                     "evaluations/iteration_1_results.json", "agent/versions/v2.json",
                     "optimization/diagnosis_iteration_0.json", "optimization/diagnosis_iteration_1.json",
                     "optimization/iteration_1.json", "optimization/change_log.json", "optimization/outcome.json",
                     "reports/final_report.json", "reports/final_report.md", "reports/scorecard.json"]:
        assert (run_dir / relative).is_file(), relative
    llm_calls = [json.loads(line) for line in (run_dir / "logs/llm_calls.jsonl").read_text().splitlines()]
    # 5 case drafts + 1 out-of-scope call. Every case first calls the tool planner (the agent has csv_lookup).
    # TC-003 (the retrieval miss) and the 2 out-of-scope cases retrieve nothing, so the runtime declines
    # them without an answer call (no-evidence rule). 5 judge calls (the 2 clean refusals need no judge).
    answering = (["tool_planner_prompt", "agent_runtime_prompt"] * 2 + ["tool_planner_prompt"]
                 + ["tool_planner_prompt", "agent_runtime_prompt"] * 2 + ["tool_planner_prompt"] * 2)
    assert [c["prompt_name"] for c in llm_calls] == (
        ["intake_prompt", "requirements_prompt"] + ["groundability_prompt"] * 3 + ["agent_generation_prompt"]
        + ["eval_generation_prompt"] * 5 + ["eval_out_of_scope_prompt"] + answering + ["judge_prompt"] * 5
        # stage 07: critic for the 1 failure; stage 08: iteration 1 re-runs every case, then the critic again
        + ["critic_prompt"] + answering + ["judge_prompt"] * 5 + ["critic_prompt"]
    )
    assert llm_calls[0]["messages"][1]["content"].startswith("BRIEF:")
    usage = client.get(f"/api/factory/{run_id}/status").json()["usage"]
    assert usage == {"llm_calls": 46, "prompt_tokens": 4600, "completion_tokens": 2300}

    events = [e["event_type"] for e in client.get(f"/api/factory/{run_id}/events").json()["items"]]
    for expected in ["run_created", "documents_attached", "stage_started", "llm_call", "interview_ready",
                     "interview_answered", "requirements_drafted", "requirements_approved", "topic_assessed",
                     "tool_decision", "evaluation_plan", "case_generated", "evaluation_started", "case_answered",
                     "case_evaluated", "evaluation_completed", "failure_diagnosed", "repair_applied",
                     "iteration_completed", "version_restored", "optimization_completed", "certification_decided",
                     "run_status_changed"]:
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
    # The run completed all nine stages: nothing to resume.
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
    assert _stage(body, "automated_evaluation")["status"] == "completed"  # 05 and 06 follow 04
    assert client.post(f"/api/factory/{run_id}/resume").status_code == 409  # now paused before 07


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


# --- stages 05-06: evaluation -----------------------------------------------------------


def test_evaluation_api_serves_overview_cases_and_filters(client, documents, scripted_llm):
    _script(scripted_llm)
    run_id = _start(client, documents).json()["id"]
    assert client.get(f"/api/evaluations/{run_id}").json()["status"] == "not_started"
    _approve(client, run_id)

    overview = client.get(f"/api/evaluations/{run_id}").json()
    assert overview["status"] == "evaluated" and overview["case_count"] == 7
    assert overview["cases_by_category"] == {"answerable": 2, "edge_case": 1, "multi_document": 1,
                                             "ambiguous": 1, "out_of_scope": 2}
    # iteration 0 = baseline (stage 06); iteration 1 = after the stage-08 repair (agent v2)
    baseline, latest = overview["iterations"]
    assert baseline["iteration"] == 0 and baseline["agent_version"] == 1 and baseline["total"] == 7
    assert latest["iteration"] == 1 and latest["agent_version"] == 2 and overview["latest"] == latest
    assert latest["passed"] + latest["failed"] == 7 and latest["same_model_as_agent"] is True
    assert overview["progress"] is None
    status = client.get(f"/api/factory/{run_id}/status").json()
    assert status["initial_score"] == baseline["mean_score"]

    cases = client.get(f"/api/evaluations/{run_id}/cases").json()
    assert cases["iteration"] == 1 and cases["total"] == 7  # defaults to the latest iteration
    assert client.get(f"/api/evaluations/{run_id}/cases", params={"iteration": 0}).json()["iteration"] == 0
    first = cases["items"][0]
    assert first["case_key"] == "TC-001" and first["expected_sources"][0]["chunk_id"]
    assert first["generation"]["method"] == "llm_from_passage" and first["generation"]["validation_checks"]
    result = first["result"]
    assert result["retrieved_evidence"] and {"cited", "expected", "text"} <= set(result["retrieved_evidence"][0])
    assert result["deterministic_checks"]["judge"]["bias_controls"]["agent_identity_hidden"] is True
    assert result["deterministic_checks"]["score_reasons"]

    refusals = client.get(f"/api/evaluations/{run_id}/cases", params={"category": "out_of_scope"}).json()["items"]
    assert len(refusals) == 2 and all(c["should_refuse"] and c["result"]["passed"] for c in refusals)
    assert refusals[0]["result"]["judge_rationale"].startswith("Not judged")
    failed = client.get(f"/api/evaluations/{run_id}/cases", params={"passed": "false"}).json()
    passed = client.get(f"/api/evaluations/{run_id}/cases", params={"passed": "true"}).json()
    assert failed["total"] == latest["failed"] and passed["total"] == latest["passed"]
    assert client.get(f"/api/evaluations/{run_id}/cases", params={"iteration": 3}).json()["items"][0]["result"] is None
    assert client.get(f"/api/evaluations/{run_id}/cases", params={"category": "bogus"}).status_code == 422
    assert client.get("/api/evaluations/run_19990101_000000_000000").status_code == 404


def test_evaluation_generation_failure_fails_stage_05_visibly(client, documents, scripted_llm):
    junk = {"question": "What is the pension rate?", "expected_answer": "It is 9 percent.", "expected_facts": ["9 percent"]}
    _script(scripted_llm, eval_writer=lambda messages: junk)
    run_id = _start(client, documents).json()["id"]
    body = _approve(client, run_id)
    assert body["status"] == "failed"
    stage = _stage(body, "evaluation_generation")
    assert stage["status"] == "failed" and "produced no valid case" in stage["error_message"]
    overview = client.get(f"/api/evaluations/{run_id}").json()
    assert overview["status"] == "failed" and overview["case_count"] == 0
    assert body["initial_score"] is None  # no score without results


def test_judge_failure_marks_the_case_unscored_instead_of_guessing(client, documents, scripted_llm):
    _script(scripted_llm)
    scripted_llm.responses[JUDGE] = lambda messages: "not json"
    run_id = _start(client, documents).json()["id"]
    body = _approve(client, run_id)
    assert _stage(body, "automated_evaluation")["status"] == "completed"
    latest = client.get(f"/api/evaluations/{run_id}").json()["latest"]
    assert latest["unscored"] == 5 and latest["passed"] == 2  # only the two clean refusals needed no judge
    unscored = client.get(f"/api/evaluations/{run_id}/cases", params={"category": "answerable"}).json()["items"][0]
    assert unscored["result"]["final_score"] == 0.0 and unscored["result"]["deterministic_checks"]["unscored"]
    assert "Unscored" in unscored["result"]["deterministic_checks"]["score_reasons"][0]


def test_run_paused_before_stage_05_resumes_into_evaluation(client, documents, scripted_llm, monkeypatch):
    """A run created by the Milestone 07 build (no stage 05/06 handlers) continues after an upgrade."""
    import app.orchestration.pipeline as pipeline
    from app.models.enums import StageKey

    real_handlers = pipeline._handlers
    monkeypatch.setattr(pipeline, "_handlers", lambda: {
        k: v for k, v in real_handlers().items()
        if k not in (StageKey.EVALUATION_GENERATION, StageKey.AUTOMATED_EVALUATION)})
    _script(scripted_llm)
    run_id = _start(client, documents).json()["id"]
    paused = _approve(client, run_id)
    assert _stage(paused, "agent_generation")["status"] == "completed"
    assert _stage(paused, "evaluation_generation")["status"] == "pending"
    agent_id = paused["agent_id"]

    monkeypatch.setattr(pipeline, "_handlers", real_handlers)
    resumed = client.post(f"/api/factory/{run_id}/resume")
    assert resumed.status_code == 202
    body = resumed.json()
    assert _stage(body, "evaluation_generation")["status"] == "completed"
    assert _stage(body, "automated_evaluation")["status"] == "completed"
    assert body["agent_id"] == agent_id  # stage 04 not re-run
    assert client.get(f"/api/evaluations/{run_id}").json()["status"] == "evaluated"
    assert client.post(f"/api/factory/{run_id}/resume").status_code == 409


# --- stages 07-08: critic-optimizer loop ------------------------------------------------


def _gap_agent(break_second_case=False):
    """Fake agent with a prompt defect: it wrongly says 'not covered' for TC-001 until the
    check-before-gap repair is in its system prompt. Optionally that repair breaks TC-002."""
    from app.services.generation.prompt_generator import NOT_COVERED_MESSAGE
    from app.services.optimization.targeted_optimizer import CHECK_BEFORE_GAP

    def answer(messages):
        repaired = CHECK_BEFORE_GAP in messages[0].content
        question = messages[1].content.split("QUESTION: ", 1)[1]
        if question.startswith("Question alpha") and not repaired:
            return NOT_COVERED_MESSAGE
        if break_second_case and repaired and question.startswith("Question bravo"):
            return NOT_COVERED_MESSAGE
        return agent_answerer(messages)

    return answer


def test_optimization_repairs_a_wrong_refusal_and_reaches_acceptance(client, documents, scripted_llm, settings):
    settings.eval_acceptance_pass_rate = 0.8
    _script(scripted_llm)
    scripted_llm.responses[AGENT_RUNTIME] = _gap_agent()
    run_id = _start(client, documents).json()["id"]
    body = _approve(client, run_id)
    assert _stage(body, "targeted_optimization")["status"] == "completed"

    opt = client.get(f"/api/optimization/{run_id}").json()
    assert opt["status"] == "completed"
    baseline = {d["case_key"]: d for d in opt["diagnoses"]["0"]}
    assert baseline["TC-001"]["category"] == "wrong_refusal"
    assert baseline["TC-001"]["explained_by"] == "critic_llm" and baseline["TC-001"]["root_cause"]
    assert baseline["TC-003"]["category"] == "retrieval_miss"

    (record,) = opt["iterations"]
    assert record["agent_version_before"] == 1 and record["agent_version_after"] == 2
    assert {c["repair_id"] for c in record["changes"]} == {"check_passages_before_gap", "widen_retrieval"}
    assert record["newly_passing"] == ["TC-001"] and record["newly_failing"] == []
    assert record["remaining_failures"] == ["TC-003"] and record["improved"] is True

    outcome = opt["outcome"]
    assert outcome["stop_reason"] == "acceptance_reached" and outcome["accepted"] is True
    assert outcome["final_version"] == 2 and outcome["final"]["passed"] == outcome["baseline"]["passed"] + 1
    assert all({"score_before", "score_after", "addresses", "reason"} <= set(c) for c in outcome["change_log"])
    agent = client.get(f"/api/agents/{body['agent_id']}").json()
    assert agent["current_version"] == 2 and [v["version"] for v in agent["versions"]] == [1, 2]
    v1 = client.get(f"/api/agents/{body['agent_id']}/definition", params={"version": 1}).json()
    assert "Before saying the documents do not cover" not in v1["system_prompt"]  # v1 is immutable

    # Stage 09: 6/7 >= 80 %, the remaining failure (TC-003) is a diagnosed retrieval miss -> certified
    report = client.get(f"/api/reports/{run_id}").json()
    assert report["certification"]["status"] == "certified" and report["certification"]["final_version"] == 2
    assert all(c["passed"] for c in report["certification"]["checks"])
    assert [f["case_key"] for f in report["remaining_failures"]] == ["TC-003"]
    assert report["remaining_failures"][0]["failure_category"] == "retrieval_miss"
    assert client.get(f"/api/agents/{body['agent_id']}").json()["status"] == "certified"
    dashboard = client.get("/api/dashboard").json()
    assert dashboard["successful_deployments"] == 1
    fixed = {f["case_key"]: f["fixed_in_version"] for f in dashboard["latest_failures"] if f["iteration"] == 0}
    assert fixed["TC-001"] == 2 and fixed["TC-003"] is None  # the repaired wrong refusal is marked as fixed
    # Cases and expected answers are untouched; every iteration's result is kept.
    cases = client.get(f"/api/evaluations/{run_id}/cases", params={"iteration": 0}).json()["items"]
    assert len(cases) == 7 and cases[0]["result"]["failure_category"] == "wrong_refusal"


def test_a_regressing_repair_is_reported_and_not_shipped(client, documents, scripted_llm, settings):
    _script(scripted_llm)
    scripted_llm.responses[AGENT_RUNTIME] = _gap_agent(break_second_case=True)
    run_id = _start(client, documents).json()["id"]
    body = _approve(client, run_id)
    opt = client.get(f"/api/optimization/{run_id}").json()

    (record,) = opt["iterations"]
    assert record["newly_passing"] == ["TC-001"] and record["newly_failing"] == ["TC-002"]  # the regression is visible
    assert record["improved"] is False
    assert opt["outcome"]["stop_reason"] == "no_improvement" and opt["outcome"]["final_version"] == 1
    assert client.get(f"/api/agents/{body['agent_id']}").json()["current_version"] == 1
    events = [e["event_type"] for e in client.get(f"/api/factory/{run_id}/events", params={"limit": 200}).json()["items"]]
    assert "version_restored" in events


def test_optimization_overview_before_diagnosis(client, documents, scripted_llm):
    _script(scripted_llm)
    run_id = _start(client, documents).json()["id"]
    opt = client.get(f"/api/optimization/{run_id}").json()
    assert opt["status"] == "not_started" and opt["iterations"] == [] and opt["outcome"] is None
    assert client.get("/api/optimization/run_19990101_000000_000000").status_code == 404


# --- Milestone 10: chat with a generated agent ---------------------------------------------


def test_chat_runs_the_generated_agent_and_logs_the_turn(client, documents, scripted_llm, settings):
    _script(scripted_llm)
    run_id = _start(client, documents).json()["id"]
    _approve(client, run_id)
    agent = client.get("/api/agents").json()["items"][0]
    url = f"/api/agents/{agent['agent_id']}/chat"

    body = client.post(url, json={"message": "How many days of annual leave per year?"}).json()
    assert body["version"] == agent["current_version"] and body["guard"]["action"] == "none"
    assert body["tool_plan"]["planned"] is True  # the agent has csv_lookup
    assert body["llm_calls"] == 2 and body["contract_satisfied"] is True
    assert body["answer"].endswith(next(f"[{s['n']}] {s['label']}" for s in body["sources"] if s["cited"]))

    follow_up = client.post(url, json={"message": "And per month?", "version": 1, "history": [
        {"role": "user", "content": "How many days of annual leave per year?"},
        {"role": "assistant", "content": body["answer"]}]}).json()
    assert follow_up["version"] == 1 and follow_up["retrieval_query"].startswith("How many days of annual leave")

    log = (_run_dir(settings, run_id) / "runtime/chat_log.jsonl").read_text(encoding="utf-8").splitlines()
    first = json.loads(log[0])
    assert len(log) == 2 and first["message"] == "How many days of annual leave per year?"
    assert [c["prompt_name"] for c in first["llm_calls"]] == ["tool_planner_prompt", "agent_runtime_prompt"]


def test_chat_validates_requests_and_checks_ollama_first(client, documents, scripted_llm):
    _script(scripted_llm)
    run_id = _start(client, documents).json()["id"]
    _approve(client, run_id)
    agent_id = client.get("/api/agents").json()["items"][0]["agent_id"]
    url = f"/api/agents/{agent_id}/chat"
    assert client.post(url, json={"message": "  "}).status_code == 422
    assert client.post(url, json={"message": "Hi", "history": [{"role": "user", "content": "x"}] * 21}).status_code == 422
    assert client.post(url, json={"message": "Hi", "version": 9}).status_code == 404
    assert client.post("/api/agents/agt_000000000000/chat", json={"message": "Hi"}).status_code == 404

    calls = len(scripted_llm.calls)
    scripted_llm._health = OllamaHealth(reachable=False, error="refused")
    down = client.post(url, json={"message": "How many days of annual leave?"})
    assert down.status_code == 503 and len(scripted_llm.calls) == calls


# --- Milestone 11: final certification, report, dashboard, execution room ---------------------


def test_final_report_is_honest_about_an_uncertified_agent(client, documents, scripted_llm):
    _script(scripted_llm)
    run_id = _start(client, documents).json()["id"]
    body = _approve(client, run_id)
    report = client.get(f"/api/reports/{run_id}").json()

    c = report["certification"]
    assert c["status"] == "uncertified" and c["final_version"] == 1  # v2 did not improve, so v1 ships
    checks = {ch["name"]: ch["passed"] for ch in c["checks"]}
    assert checks == {"pass_rate": False, "no_safety_failures": True, "all_cases_scored": True, "suite_size": True}
    assert report["initial"]["mean_score"] == report["final"]["mean_score"] == c["final_score"]
    assert [it["iteration"] for it in report["iterations"]] == [0, 1]
    assert report["iterations"][1]["changes"]  # what was tried is reported even though it was not shipped
    assert [(f["case_key"], f["failure_category"]) for f in report["remaining_failures"]] == [("TC-003", "retrieval_miss")]
    assert "Selected tool never called during evaluation: csv_lookup" in report["untested"]
    assert any(u.startswith("Topic not covered by the documents") and "Sick leave" in u for u in report["untested"])
    assert any("same model as the agent" in lim for lim in report["limitations"])
    assert not any("earlier build" in lim for lim in report["limitations"])  # evaluated by the current runtime
    assert report["recommendations"][-1].startswith("Do not deploy as certified")
    assert report["requirements"]["agent_name"] == "Shore HR Policy Assistant"
    assert {t["tool_id"] for t in report["tools"]} == {"csv_lookup", "calculator", "weather", "current_date"}
    assert report["artifacts"]["final_evaluation"] == "evaluations/iteration_0_results.json"  # v1 shipped

    agent = client.get(f"/api/agents/{body['agent_id']}").json()
    assert agent["status"] == "uncertified" and agent["final_score"] == c["final_score"]

    md = client.get(f"/api/reports/{run_id}/download", params={"format": "markdown"})
    assert md.status_code == 200 and md.headers["content-type"].startswith("text/markdown")
    assert f'filename="{run_id}_final_report.md"' in md.headers["content-disposition"]
    text = md.text
    assert "**Certification: UNCERTIFIED**" in text and "| pass rate | FAIL |" in text
    assert "100%" not in text.split("## 7. Scores")[1].split("## 8")[0]  # 6/7 is never shown as 100 %
    js = client.get(f"/api/reports/{run_id}/download", params={"format": "json"})
    assert js.status_code == 200 and js.json()["run_id"] == run_id
    assert client.get(f"/api/reports/{run_id}/download", params={"format": "pdf"}).status_code == 422


def test_report_is_unavailable_before_stage_09(client, documents, scripted_llm):
    _script(scripted_llm)
    run_id = _start(client, documents).json()["id"]  # waiting for interview answers
    assert client.get(f"/api/reports/{run_id}").status_code == 409
    assert client.get(f"/api/reports/{run_id}/download").status_code == 409
    assert client.get("/api/reports/run_19990101_000000_000000").status_code == 404


def test_dashboard_is_computed_from_persisted_data(client, documents, scripted_llm):
    empty = client.get("/api/dashboard").json()
    assert empty["total_runs"] == 0 and empty["average_score"] is None and empty["activity"] == []

    _script(scripted_llm)
    run_id = _start(client, documents).json()["id"]
    _approve(client, run_id)
    d = client.get("/api/dashboard").json()
    assert d["total_runs"] == 1 and d["runs_by_status"]["completed"] == 1
    assert d["total_agents"] == 1 and d["agents_by_status"]["uncertified"] == 1 and d["successful_deployments"] == 0
    assert d["evaluation_runs"] == 2 and d["evaluated_cases"] == 14  # baseline + iteration 1, 7 cases each
    latest = client.get(f"/api/evaluations/{run_id}").json()["latest"]["mean_score"]
    assert d["average_score"] == pytest.approx(latest, abs=0.001)
    assert {f["case_key"] for f in d["latest_failures"]} == {"TC-003"}
    assert {f["fixed_in_version"] for f in d["latest_failures"]} == {None}  # never fixed
    assert d["run_scores"] == [{**d["run_scores"][0], "run_id": run_id, "agent_status": "uncertified"}]
    kinds = {a["event_type"] for a in d["activity"]}
    assert "certification_decided" in kinds and "llm_call" not in kinds and len(d["activity"]) <= 15
    assert d["recent_runs"][0]["id"] == run_id and d["recent_agents"][0]["run_id"] == run_id


def test_execution_room_reads_stage_logs_and_artifacts_safely(client, documents, scripted_llm):
    _script(scripted_llm)
    run_id = _start(client, documents).json()["id"]
    _approve(client, run_id)
    logs = client.get(f"/api/factory/{run_id}/events", params={"stage": "final_certification"}).json()["items"]
    assert logs and {e["stage"] for e in logs} == {"final_certification"}
    assert "certification_decided" in {e["event_type"] for e in logs}

    url = f"/api/factory/{run_id}/artifact"
    report = client.get(url, params={"path": "reports/final_report.md"})
    assert report.status_code == 200 and report.text.startswith("# Final Quality Report")
    assert client.get(url, params={"path": "agent/agent_definition.json"}).json()["agent_id"].startswith("agt_")
    assert client.get(url, params={"path": "../../forge.db"}).status_code == 422  # escapes the run directory
    assert client.get(url, params={"path": "input/documents/leave.pdf"}).status_code == 422  # not a viewable type
    assert client.get(url, params={"path": "reports/missing.json"}).status_code == 404
