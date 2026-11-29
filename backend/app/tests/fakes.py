"""Deterministic test doubles. Used ONLY by tests, never by the application.

``HashingEmbedder`` maps each lower-cased word to a fixed dimension via a
stable hash (a classic "feature hashing" bag-of-words). Texts that share
words get high cosine similarity, which is enough to test the indexing and
retrieval *plumbing* exactly and fast. Semantic quality is tested separately
against the real model in test_embedding_model.py.
"""

import hashlib
import re

import numpy as np

_WORD = re.compile(r"[a-z0-9]+")


class HashingEmbedder:
    model_name = "test/hashing-embedder"

    def __init__(self, dimension: int = 256) -> None:
        self._dimension = dimension
        self.calls = 0
        self.texts_embedded = 0

    @property
    def dimension(self) -> int:
        return self._dimension

    def embed(self, texts: list[str]) -> np.ndarray:
        self.calls += 1
        self.texts_embedded += len(texts)
        vectors = np.zeros((len(texts), self._dimension), dtype=np.float32)
        for row, text in enumerate(texts):
            for word in _WORD.findall(text.lower()):
                bucket = int(hashlib.md5(word.encode()).hexdigest(), 16) % self._dimension
                vectors[row, bucket] += 1.0
        norms = np.linalg.norm(vectors, axis=1, keepdims=True)
        return vectors / np.where(norms == 0, 1, norms)


# --- LLM ---------------------------------------------------------------------

import json  # noqa: E402

from app.services.llm.ollama_client import OllamaHealth  # noqa: E402
from app.services.llm.types import ChatMessage, LLMResponse  # noqa: E402


class ScriptedLLM:
    """Replays canned responses, chosen by a marker found in the system prompt.

    ``responses`` maps a marker (e.g. "intake interviewer") to a queue of raw
    response strings (or dicts, serialised to JSON). Every call is recorded so
    tests can assert on what the model was sent.
    """

    def __init__(self, responses: dict[str, list] | None = None, *, health: OllamaHealth | None = None) -> None:
        self.responses = {k: list(v) for k, v in (responses or {}).items()}
        self._health = health or OllamaHealth(reachable=True, available_models=["qwen2.5:3b"])
        self.calls: list[dict] = []

    def health(self) -> OllamaHealth:
        return self._health

    def chat(self, messages: list[ChatMessage], *, model: str, json_schema=None, options=None) -> LLMResponse:
        system = messages[0].content
        self.calls.append({"messages": messages, "model": model, "json_schema": json_schema, "options": options})
        for marker, queue in self.responses.items():
            if marker in system:
                if not queue:
                    raise AssertionError(f"ScriptedLLM ran out of responses for '{marker}'")
                item = queue.pop(0)
                content = item if isinstance(item, str) else json.dumps(item)
                return LLMResponse(content=content, model=model, prompt_tokens=100, completion_tokens=50, duration_ms=5)
        raise AssertionError(f"ScriptedLLM has no response for system prompt: {system[:80]!r}")


INTAKE = "intake interviewer"
REQUIREMENTS = "requirements analyst"

QUESTIONS = {"questions": [
    {"question": "Which employee groups will use the assistant?", "category": "audience",
     "why": "The brief says shore staff but not whether managers are included.", "essential": True},
    {"question": "Should the assistant answer payroll questions?", "category": "scope",
     "why": "Payroll is adjacent to benefits but not mentioned.", "essential": False},
    {"question": "What tone should answers use?", "category": "tone",
     "why": "Tone is not specified.", "essential": False},
]}

REQUIREMENTS_DOC = {
    "agent_name": "Shore HR Policy Assistant",
    "purpose": "Answer HR policy questions for shore staff using the policy documents.",
    "audience": ["Shore staff", "Line managers"],
    "scope": ["Leave policies", "Attendance", "Benefits", "Escalation"],
    "must_answer_topics": ["Annual leave entitlement", "Sick leave", "Escalation procedure"],
    "must_refuse_topics": ["Legal advice", "Individual salary commitments"],
    "tone": "Professional and concise",
    "output_format": "Short answer followed by cited sources",
    "groundability_constraints": ["Answer only from the provided documents"],
}

GROUNDABILITY = "groundability auditor"

AGENT_GENERATION = "persona of a document-grounded"
PERSONA = {
    "role_description": "You are the Shore HR Policy Assistant. You help shore staff and line managers "
                        "understand leave entitlements and escalation steps using the HR policy documents.",
    "answering_guidelines": ["Lead with the direct answer in one sentence.",
                             "Quote the exact number of days when the policy states it.",
                             "Keep a professional, concise tone."],
}
