"""Thin HTTP client for the Ollama runtime.

Milestone 01 only needs a health probe. Text generation (with JSON mode,
retries and call accounting for the execution budget) is added in
Milestone 05. We talk to Ollama's REST API directly with httpx instead of an
SDK so every request the factory makes is transparent and easy to test with
``httpx.MockTransport``.
"""

from dataclasses import dataclass, field

import httpx


@dataclass(frozen=True)
class OllamaHealth:
    reachable: bool
    available_models: list[str] = field(default_factory=list)
    error: str | None = None

    def has_model(self, model: str) -> bool:
        """Ollama reports 'qwen2.5:3b'; a bare name like 'llama3' means ':latest'."""
        wanted = model if ":" in model else f"{model}:latest"
        return wanted in self.available_models


class OllamaClient:
    def __init__(
        self,
        base_url: str,
        *,
        timeout_seconds: float = 180.0,
        health_timeout_seconds: float = 3.0,
        transport: httpx.BaseTransport | None = None,
    ) -> None:
        self.base_url = base_url.rstrip("/")
        self.timeout_seconds = timeout_seconds
        self.health_timeout_seconds = health_timeout_seconds
        self._transport = transport

    def _client(self, timeout: float) -> httpx.Client:
        return httpx.Client(base_url=self.base_url, timeout=timeout, transport=self._transport)

    def health(self) -> OllamaHealth:
        """Probe the runtime and list locally pulled models. Never raises."""
        try:
            with self._client(self.health_timeout_seconds) as client:
                response = client.get("/api/tags")
                response.raise_for_status()
                models = [m["name"] for m in response.json().get("models", [])]
                return OllamaHealth(reachable=True, available_models=models)
        except httpx.HTTPError as exc:
            return OllamaHealth(reachable=False, error=f"{type(exc).__name__}: {exc}")
        except (ValueError, KeyError, TypeError) as exc:
            return OllamaHealth(reachable=False, error=f"Unexpected response from Ollama: {exc}")
