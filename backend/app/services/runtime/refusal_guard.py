"""Deterministic refusal enforcement, applied before the model is called.

The system prompt already tells the model what to refuse, but a 3B model does
not always obey. The runtime therefore enforces the definition's refusal
policy itself, with two rules:

1. **Topic guard.** The question is embedded and compared (cosine) with every
   ``must_refuse`` and ``unsupported`` (not in the documents) topic, and with
   every answerable topic. The guard fires only if a restricted topic is
   similar enough (``refusal_similarity``) **and** clearly closer than the
   best answerable topic (``refusal_margin``). The margin is what prevents
   "How many sick days do I get?" from being refused just because it shares
   words with "medical advice".
2. **No-evidence rule.** If retrieval found no passage above the agent's
   ``min_score`` and no tool produced a result, the agent has nothing to
   ground an answer in, so it declines without calling the model.

When a rule fires, the fixed message from the definition is returned and the
decision (rule, topic, similarity) is part of the response trace.
"""

from __future__ import annotations

import numpy as np

from app.schemas.agent_definition import AgentDefinition
from app.schemas.runtime import GuardDecision
from app.services.retrieval.embeddings import Embedder

NO_ACTION = GuardDecision(action="none", rule="none", detail="No refusal rule applied.")


def _normalise(vectors: np.ndarray) -> np.ndarray:
    norms = np.linalg.norm(vectors, axis=1, keepdims=True)
    return vectors / np.where(norms == 0, 1, norms)


class RefusalGuard:
    def __init__(self, definition: AgentDefinition, embedder: Embedder, *, similarity: float, margin: float) -> None:
        policy = definition.refusal_policy
        self.policy = policy
        self.embedder = embedder
        self.similarity = similarity
        self.margin = margin
        self.restricted = [(t, "refused") for t in policy.must_refuse_topics] + [
            (t, "not_covered") for t in policy.unsupported_topics
        ]
        self.answerable = list(definition.answerable_topics) + [p.topic for p in definition.partially_answerable]
        self._restricted_vectors: np.ndarray | None = None
        self._answerable_vectors: np.ndarray | None = None

    def _vectors(self) -> tuple[np.ndarray, np.ndarray | None]:
        if self._restricted_vectors is None:
            self._restricted_vectors = _normalise(self.embedder.embed([t for t, _ in self.restricted]))
            if self.answerable:
                self._answerable_vectors = _normalise(self.embedder.embed(self.answerable))
        return self._restricted_vectors, self._answerable_vectors

    def check_topic(self, question: str) -> GuardDecision:
        if not self.restricted:
            return NO_ACTION
        restricted, answerable = self._vectors()
        q = _normalise(self.embedder.embed([question]))[0]
        scores = restricted @ q
        best = int(np.argmax(scores))
        best_score = float(scores[best])
        best_answerable = float(np.max(answerable @ q)) if answerable is not None else 0.0
        topic, action = self.restricted[best]
        if best_score < self.similarity or best_score < best_answerable + self.margin:
            return NO_ACTION
        kind = "must-refuse" if action == "refused" else "not covered by the documents"
        return GuardDecision(
            action=action,  # type: ignore[arg-type]
            rule="topic_guard",
            detail=(f"The question matches the {kind} topic '{topic}' (similarity {best_score:.2f} >= "
                    f"{self.similarity:.2f}, best answerable topic {best_answerable:.2f})."),
            topic=topic,
            similarity=round(best_score, 3),
        )

    def message(self, decision: GuardDecision) -> str:
        return self.policy.refusal_message if decision.action == "refused" else self.policy.not_covered_message

    @staticmethod
    def no_evidence(min_score: float) -> GuardDecision:
        return GuardDecision(
            action="not_covered", rule="no_evidence",
            detail=f"No passage scored above the agent's min_score ({min_score:.2f}) and no tool returned a result, "
                   "so there is nothing to ground an answer in. The model was not called.",
        )
