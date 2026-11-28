"""Pre-flight check run before any model-dependent operation is started."""

from app.core.exceptions import LLMUnavailableError
from app.services.llm.types import LLMClient


def ensure_llm_ready(client: LLMClient, model: str) -> None:
    """Fail fast with an actionable error instead of starting doomed work."""
    health = client.health()
    if not health.reachable:
        raise LLMUnavailableError(
            "The Ollama runtime is not running, so the factory cannot start.",
            details={"action": "Start Ollama (`ollama serve` or the desktop app) and retry.", "error": health.error},
        )
    if not health.has_model(model):
        raise LLMUnavailableError(
            f"The model '{model}' has not been pulled into Ollama.",
            details={"action": f"Run `ollama pull {model}` and retry.", "available": health.available_models},
        )
