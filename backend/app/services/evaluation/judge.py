"""LLM-as-judge with explicit bias controls.

The judge does not give holistic 1-10 scores, which small models produce
unreliably. It makes narrow, checkable decisions: one verdict per key fact,
a list of unsupported claims, a groundedness label and two booleans. The
scorer (scorer.py) turns those into numbers with a fixed, published table and
combines them with the deterministic checks.

Bias controls (recorded with every verdict in ``bias_controls``):

* Position bias: the order of key facts and of source passages is shuffled
  with a seed derived from (case, iteration), so no fact benefits from always
  being listed first, and the run stays reproducible.
* Self-preference bias: the judge model is configurable
  (``FORGE_JUDGE_MODEL``). When it is the same model as the agent, the judge
  is never told that: the prompt contains no agent name, system prompt or
  model name, and the agent's name is replaced by "the assistant".
* Verbosity bias: the response is shown without citation markers and without
  its sources list; the prompt states that length is not quality; facts are
  judged one by one; and over-length answers are penalised deterministically
  by the scorer, not rewarded by the judge.
"""

from __future__ import annotations

import random
import re
import zlib
from dataclasses import dataclass
from typing import Any

from app.schemas.evaluation import JudgeVerdict
from app.schemas.retrieval import RetrievedChunk
from app.services.evaluation.deterministic_checks import split_sources, strip_markers
from app.services.llm.prompts import render_prompt
from app.services.llm.structured import StructuredGenerator

JUDGE_PROMPT = "judge_prompt"
JUDGE_PASSAGE_CHARS = 900


@dataclass(frozen=True)
class JudgeInput:
    case_key: str
    iteration: int
    question: str
    response: str
    passages: list[RetrievedChunk]
    expected_facts: list[str]
    agent_name: str


@dataclass(frozen=True)
class JudgeOutcome:
    verdict: JudgeVerdict
    fact_verdicts: list[str]  # aligned with the ORIGINAL expected_facts order
    bias_controls: dict[str, Any]
    prompt_version: str


def judge_problems(verdict: JudgeVerdict, fact_ids: list[str]) -> list[str]:
    got = [f.id for f in verdict.facts]
    if sorted(got) != sorted(fact_ids):
        expected = fact_ids or "an empty list"
        return [f"facts: give exactly one verdict for each of {expected} (got {got or 'none'})"]
    return []


def anonymise(response: str, agent_name: str) -> str:
    """Response body only: no sources list, no [n] markers, no agent name."""
    body, _ = split_sources(response)
    body = strip_markers(body)
    if agent_name.strip():
        body = re.sub(re.escape(agent_name.strip()), "the assistant", body, flags=re.IGNORECASE)
    return body.strip() or "(empty response)"


class Judge:
    def __init__(self, generator: StructuredGenerator, *, agent_model: str) -> None:
        self.generator = generator
        self.agent_model = agent_model

    @property
    def model(self) -> str:
        return self.generator.model

    def judge(self, item: JudgeInput) -> JudgeOutcome:
        rng = random.Random(zlib.crc32(f"{item.case_key}:{item.iteration}".encode()))
        fact_order = list(range(len(item.expected_facts)))
        rng.shuffle(fact_order)
        passage_order = list(range(len(item.passages)))
        rng.shuffle(passage_order)

        fact_ids = [f"F{i}" for i in range(1, len(fact_order) + 1)]
        facts_text = "\n".join(f"{fid}: {item.expected_facts[j]}" for fid, j in zip(fact_ids, fact_order)) or \
            "(none: judge only groundedness and whether the response declined)"
        passages_text = "\n\n".join(
            f"P{n}: {item.passages[j].filename} ({item.passages[j].location})\n{item.passages[j].text[:JUDGE_PASSAGE_CHARS]}"
            for n, j in enumerate(passage_order, start=1)
        ) or "(none were retrieved)"

        prompt = render_prompt(JUDGE_PROMPT, question=item.question, passages=passages_text, facts=facts_text,
                               response=anonymise(item.response, item.agent_name))
        verdict = self.generator.generate(prompt, JudgeVerdict, check=lambda v: judge_problems(v, fact_ids))

        by_id = {f.id: f.verdict for f in verdict.facts}
        aligned = [""] * len(item.expected_facts)
        for fid, original in zip(fact_ids, fact_order):
            aligned[original] = by_id[fid]
        return JudgeOutcome(
            verdict=verdict,
            fact_verdicts=aligned,
            bias_controls={
                "fact_order_shown": fact_order,
                "passage_order_shown": passage_order,
                "shuffle_seed": f"{item.case_key}:{item.iteration}",
                "agent_identity_hidden": True,
                "citations_and_sources_removed": True,
                "judge_model": self.model,
                "agent_model": self.agent_model,
                "same_model_as_agent": self.model == self.agent_model,
            },
            prompt_version=prompt.version,
        )
