"""Provider-neutral LLM types. Services depend on ``LLMClient``, not on Ollama."""

from typing import Any, Literal, Protocol

from pydantic import BaseModel

from app.services.llm.ollama_client import OllamaHealth


class ChatMessage(BaseModel):
    role: Literal["system", "user", "assistant"]
    content: str


class LLMResponse(BaseModel):
    content: str
    model: str
    prompt_tokens: int = 0
    completion_tokens: int = 0
    duration_ms: int = 0


class LLMClient(Protocol):
    def health(self) -> OllamaHealth: ...

    def chat(
        self,
        messages: list[ChatMessage],
        *,
        model: str,
        json_schema: dict[str, Any] | None = None,
        options: dict[str, Any] | None = None,
    ) -> LLMResponse: ...
