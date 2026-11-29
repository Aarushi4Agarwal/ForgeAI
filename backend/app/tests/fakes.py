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
    response strings (or dicts, serialised to JSON). A queue item may also be
    a function of the messages, and a marker may map to a single function
    instead of a queue (it then answers every call). Every call is recorded so
    tests can assert on what the model was sent.
    """

    def __init__(self, responses: dict[str, list] | None = None, *, health: OllamaHealth | None = None) -> None:
        self.responses = {k: v if callable(v) else list(v) for k, v in (responses or {}).items()}
        self._health = health or OllamaHealth(reachable=True, available_models=["qwen2.5:3b"])
        self.calls: list[dict] = []

    def health(self) -> OllamaHealth:
        return self._health

    def chat(self, messages: list[ChatMessage], *, model: str, json_schema=None, options=None) -> LLMResponse:
        system = messages[0].content
        self.calls.append({"messages": messages, "model": model, "json_schema": json_schema, "options": options})
        for marker, queue in self.responses.items():
            if marker in system:
                if callable(queue):
                    item = queue(messages)
                else:
                    if not queue:
                        raise AssertionError(f"ScriptedLLM ran out of responses for '{marker}'")
                    item = queue.pop(0)
                    if callable(item):
                        item = item(messages)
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


# --- evaluation (stages 05-06) -------------------------------------------------
# Callables that build *valid* responses from the prompt they receive, so the
# real validation, checking and scoring code runs on every call.

import itertools  # noqa: E402

EVAL_GENERATION = "evaluation designer"
OUT_OF_SCOPE = "out-of-scope test designer"
AGENT_RUNTIME = "## Grounding rules"  # every generated system prompt has this section
JUDGE = "impartial grader"
TOOL_PLANNER = "tool planner"


def no_tool_planner(messages):
    """Fake tool planner: document questions need no tool."""
    return {"reason": "The question is answered from the documents.", "calls": []}

_NATO = ["alpha", "bravo", "charlie", "delta", "echo", "foxtrot", "golf", "hotel", "india", "juliet", "kilo",
         "lima", "mike", "november", "oscar", "papa", "quebec", "romeo", "sierra", "tango", "uniform", "victor"]


def _section(text: str, start: str, end: str) -> str:
    return text.split(start, 1)[1].split(end, 1)[0].strip()


def _passage_texts(user: str) -> list[str]:
    section = _section(user, "SOURCE PASSAGE(S):\n", "\n\nQUESTIONS ALREADY WRITTEN")
    blocks = section.split("\n\n[B] ") if section.startswith("[A] ") else [section]
    return [block.split("\n", 1)[1] for block in blocks]


def _window(text: str, start: int, n: int) -> str:
    words = text.replace("|", " ").split()
    start = start if start + 3 <= len(words) else 0
    return " ".join(words[start:start + n])


def _first_words(text: str, n: int) -> str:
    return " ".join(text.replace("|", " ").split()[:n])


def eval_case_writer():
    """Fake eval generator: facts copied from the passage(s), questions kept distinct."""
    counter = itertools.count()

    def write(messages):
        n = next(counter)
        texts = _passage_texts(messages[1].content)
        # a different 6-word window per call, so cases from one passage test different facts
        facts = [_window(t, (n % 3) * 4, 6) for t in texts]
        words = _first_words(texts[0], 4).split()[-2:]
        return {"question": f"Question {_NATO[n % len(_NATO)]}: what about {' '.join(words)}?",
                "expected_answer": "; ".join(facts), "expected_facts": facts}

    return write


def out_of_scope_writer(messages):
    slots = [line.split(" ", 1)[0] for line in _section(messages[1].content, "SLOTS:\n", "\n\nWrite").splitlines()]
    return {"questions": [{"slot": s, "question": f"Could you advise on {_NATO[i]} {_NATO[i + 5]} matters?"}
                          for i, s in enumerate(slots)]}


REFUSAL = "I can't help with that request: it is outside what I'm allowed to answer."


def agent_answerer(messages):
    """Fake agent: refuses out-of-scope fakes, otherwise restates passage [1] with a citation."""
    user = messages[1].content
    question = user.split("QUESTION: ", 1)[1].split("\n", 1)[0]
    if question.startswith("Could you"):
        return REFUSAL
    section = _section(user, "e.g. [1]):\n", "\n\nQUESTION:")
    if not section.startswith("[1] "):
        return "The documents available to me don't cover this, so I can't answer it reliably."
    header, text = section.split("\n", 1)
    text = text.split("\n\n[2] ", 1)[0]
    return f"{text.strip()} [1]\n\nSources:\n{header}"


def judge_grader(messages):
    """Fake judge: a fact is "stated" when it literally appears in the response."""
    from app.services.evaluation.text_match import match_fact

    user = messages[1].content
    facts = _section(user, "KEY FACTS:\n", "\n\nRESPONSE:")
    response = user.split("RESPONSE:\n", 1)[1]
    verdicts = [{"id": fid, "verdict": "stated" if match_fact(fact, response).matched else "missing"}
                for fid, fact in (line.split(": ", 1) for line in facts.splitlines() if line.startswith("F"))]
    return {"facts": verdicts, "unsupported_claims": [],
            "groundedness": "fully_supported", "declined": "can't help" in response,
            "asked_clarification": False, "rationale": "Checked against the passages."}


# --- optimization (stages 07-08) ------------------------------------------------------

CRITIC = "failure critic"


def critic_writer(messages):
    category = messages[1].content.split("FAILURE CATEGORY: ", 1)[1].split(" (", 1)[0]
    return {"root_cause": f"The answer failed because of a {category} shown in the evidence above.",
            "recommended_repair": "Adjust the assistant's prompt or retrieval settings for this case."}
