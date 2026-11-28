import httpx

from app.models.enums import RunStatus, StageKey
from app.services.llm.ollama_client import OllamaClient, OllamaHealth


def _component(body: dict, name: str) -> dict:
    return next(c for c in body["components"] if c["name"] == name)


def test_health_ok_when_runtime_and_model_available(make_client):
    client = make_client(OllamaHealth(reachable=True, available_models=["qwen2.5:3b"]))
    with client:
        response = client.get("/api/health")

    assert response.status_code == 200
    body = response.json()
    assert body["status"] == "ok"
    assert _component(body, "database")["status"] == "ok"
    assert _component(body, "llm_model")["status"] == "ok"
    assert body["configuration"]["llm_model"] == "qwen2.5:3b"


def test_health_degraded_with_actionable_hint_when_ollama_down(make_client):
    client = make_client(OllamaHealth(reachable=False, error="ConnectError: refused"))
    with client:
        body = client.get("/api/health").json()

    assert body["status"] == "degraded"
    runtime = _component(body, "llm_runtime")
    assert runtime["status"] == "degraded"
    assert "ollama serve" in runtime["action"]


def test_health_degraded_when_model_not_pulled(make_client):
    client = make_client(OllamaHealth(reachable=True, available_models=["llama3:latest"]))
    with client:
        body = client.get("/api/health").json()

    model = _component(body, "llm_model")
    assert model["status"] == "degraded"
    assert model["action"] == "Run `ollama pull qwen2.5:3b`."


def test_unknown_route_returns_404(make_client):
    client = make_client(OllamaHealth(reachable=True))
    with client:
        assert client.get("/api/does-not-exist").status_code == 404


# --- OllamaClient against a mocked HTTP transport (no real Ollama needed) ---


def test_ollama_client_parses_model_list():
    transport = httpx.MockTransport(
        lambda request: httpx.Response(200, json={"models": [{"name": "qwen2.5:3b"}]})
    )
    health = OllamaClient("http://ollama.test", transport=transport).health()
    assert health.reachable
    assert health.has_model("qwen2.5:3b")
    assert not health.has_model("mistral")


def test_ollama_client_reports_unreachable_without_raising():
    def refuse(request: httpx.Request) -> httpx.Response:
        raise httpx.ConnectError("connection refused", request=request)

    health = OllamaClient("http://ollama.test", transport=httpx.MockTransport(refuse)).health()
    assert not health.reachable
    assert "ConnectError" in (health.error or "")


def test_bare_model_name_matches_latest_tag():
    health = OllamaHealth(reachable=True, available_models=["llama3:latest"])
    assert health.has_model("llama3")


# --- Factory run read endpoints --------------------------------------------

BRIEF = "Build an assistant that answers HR policy questions."


def test_list_runs_is_empty_initially(make_client):
    with make_client() as client:
        body = client.get("/api/factory/runs").json()
    assert body == {"items": [], "total": 0, "limit": 20, "offset": 0}


def test_list_runs_returns_newest_first_and_filters_by_status(make_client, state_manager):
    first = state_manager.create_run(BRIEF)
    second = state_manager.create_run(BRIEF + " v2")
    state_manager.transition_run(second.id, RunStatus.INTERVIEWING)

    with make_client() as client:
        all_runs = client.get("/api/factory/runs").json()
        interviewing = client.get("/api/factory/runs", params={"status": "interviewing"}).json()

    assert [r["id"] for r in all_runs["items"]] == [second.id, first.id]
    assert all_runs["total"] == 2
    assert [r["id"] for r in interviewing["items"]] == [second.id]


def test_run_status_includes_nine_ordered_stages(make_client, state_manager):
    run = state_manager.create_run(BRIEF)
    state_manager.start_stage(run.id, StageKey.DOCUMENT_INSPECTION)

    with make_client() as client:
        body = client.get(f"/api/factory/{run.id}/status").json()

    assert [s["number"] for s in body["stages"]] == list(range(1, 10))
    assert body["stages"][0]["status"] == "running"
    assert body["stages"][0]["title"] == "Document Inspection"
    assert body["current_stage"] == "document_inspection"
    assert body["usage"] == {"llm_calls": 0, "prompt_tokens": 0, "completion_tokens": 0}
    assert body["created_at"].endswith("Z") or "+00:00" in body["created_at"]


def test_unknown_run_returns_404_with_error_body(make_client):
    with make_client() as client:
        response = client.get("/api/factory/run_20260101_000000_ffffff/status")
    assert response.status_code == 404
    assert response.json()["error"]["code"] == "not_found"


def test_events_support_incremental_polling(make_client, state_manager):
    run = state_manager.create_run(BRIEF)
    with make_client() as client:
        first = client.get(f"/api/factory/{run.id}/events").json()
        state_manager.start_stage(run.id, StageKey.DOCUMENT_INSPECTION)
        second = client.get(f"/api/factory/{run.id}/events", params={"after_id": first["next_after_id"]}).json()

    assert [e["event_type"] for e in first["items"]] == ["run_created"]
    assert [e["event_type"] for e in second["items"]] == ["stage_started"]
    assert second["next_after_id"] > first["next_after_id"]


def test_invalid_query_parameters_return_422(make_client):
    with make_client() as client:
        response = client.get("/api/factory/runs", params={"status": "bogus", "limit": 0})
    assert response.status_code == 422
    assert response.json()["error"]["code"] == "invalid_request"
