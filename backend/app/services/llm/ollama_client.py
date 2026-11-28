"""Thin HTTP client for the Ollama runtime.

We talk to Ollama's REST API directly with httpx instead of an SDK, so every
request the factory makes is transparent and testable with
``httpx.MockTransport``.

``chat`` uses Ollama structured outputs: passing a JSON schema as ``format``
constrains decoding to schema-shaped JSON. We still validate with Pydantic
afterwards (see structured.py) because grammar-constrained output can be
syntactically valid yet semantically wrong (e.g. empty strings).
"""

from __future__ import annotations

import time
from dataclasses import dataclass, field
from typing import TYPE_CHECKING, Any

import httpx

from app.core.exceptions import LLMUnavailableError

if TYPE_CHECKING:
    from app.services.llm.types import ChatMessage, LLMResponse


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
        timeout_seconds: float = 300.0,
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

    def chat(
        self,
        messages: list[ChatMessage],
        *,
        model: str,
        json_schema: dict[str, Any] | None = None,
        options: dict[str, Any] | None = None,
    ) -> LLMResponse:
        from app.services.llm.types import LLMResponse

        payload: dict[str, Any] = {
            "model": model,
            "messages": [m.model_dump() for m in messages],
            "stream": False,
            "options": options or {},
        }
        if json_schema is not None:
            payload["format"] = json_schema

        started = time.perf_counter()
        try:
            with self._client(self.timeout_seconds) as client:
                response = client.post("/api/chat", json=payload)
        except httpx.TimeoutException as exc:
            raise LLMUnavailableError(
                f"Ollama did not answer within {self.timeout_seconds:.0f}s (model '{model}').",
                details={"action": "Increase FORGE_LLM_TIMEOUT_SECONDS or use a smaller model."},
            ) from exc
        except httpx.HTTPError as exc:
            raise LLMUnavailableError(
                f"Cannot reach Ollama at {self.base_url}.",
                details={"action": "Start Ollama (`ollama serve`) and retry."},
            ) from exc

        if response.status_code == 404:
            raise LLMUnavailableError(
                f"Model '{model}' is not available in Ollama.",
                details={"action": f"Run `ollama pull {model}`."},
            )
        if response.status_code >= 400:
            raise LLMUnavailableError(
                f"Ollama returned HTTP {response.status_code}: {response.text[:300]}",
            )

        body = response.json()
        return LLMResponse(
            content=body.get("message", {}).get("content", ""),
            model=body.get("model", model),
            prompt_tokens=int(body.get("prompt_eval_count") or 0),
            completion_tokens=int(body.get("eval_count") or 0),
            duration_ms=int((time.perf_counter() - started) * 1000),
        )
