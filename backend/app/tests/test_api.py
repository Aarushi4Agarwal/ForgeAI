import httpx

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
